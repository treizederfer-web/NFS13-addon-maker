"""Read vanilla PC manufacturer IDs and display names from the installed game.

The source of truth is VEHICLES/VEHICLELIST.BNDL (type 0x105) with names
resolved through UI/LANGUAGE/0001.BNDL (type 0x201). No IDs are guessed or
hard-coded into the user interface.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct
import unicodedata
import zlib

from .bndl import Bundle, BundleError

TYPE_VEHICLE_LIST = 0x105
TYPE_LOCALISED_TEXT = 0x201
VEHICLE_LIST_ROW_SIZE = 0x70


@dataclass(frozen=True, slots=True)
class Manufacturer:
    manufacturer_id: int
    name: str

    @property
    def label(self) -> str:
        return f"{self.name} — {self.manufacturer_id}"


def _resource_payload(bundle_path: Path, type_id: int) -> bytes:
    bundle = Bundle.open(bundle_path)
    matches = [resource for resource in bundle.resources if resource.type_id == type_id]
    if not matches:
        raise BundleError(f"{bundle_path}: no resource of type 0x{type_id:X} was found")
    # Retail root bundles normally contain one relevant table. If there are
    # duplicates, prefer the resource with the largest chunk-0 payload.
    resource = max(matches, key=lambda item: len(item.chunks[0]))
    return resource.chunks[0]


def _parse_localised_text(data: bytes) -> dict[int, str]:
    if len(data) < 0x10:
        raise BundleError("UI/LANGUAGE/0001.BNDL: LocalisedText header is truncated")
    version, count, ids_offset, entries_offset = struct.unpack_from("<4I", data, 0)
    if version != 1:
        raise BundleError(f"unsupported LocalisedText version {version}; expected 1")
    if count > 2_000_000:
        raise BundleError(f"unreasonable LocalisedText entry count: {count}")
    if ids_offset < 0x10 or ids_offset + count * 4 > len(data):
        raise BundleError("LocalisedText ID array is outside the resource")
    if entries_offset < ids_offset + count * 4 or entries_offset + count * 8 > len(data):
        raise BundleError("LocalisedText entry table is outside the resource")

    ids = struct.unpack_from(f"<{count}I", data, ids_offset) if count else ()
    strings: dict[int, str] = {}
    for index, string_id in enumerate(ids):
        offset, char_count = struct.unpack_from("<II", data, entries_offset + index * 8)
        byte_count = char_count * 2
        if offset > len(data) or byte_count > len(data) - offset:
            continue
        raw = data[offset:offset + byte_count]
        try:
            value = raw.decode("utf-16-le", errors="replace")
        except UnicodeDecodeError:
            continue
        if value.endswith("\0"):
            value = value[:-1]
        # Duplicate IDs can appear in the shipping tables; preserve the first
        # meaningful value rather than allowing a later empty entry to win.
        if string_id not in strings or (not strings[string_id] and value):
            strings[string_id] = value
    return strings


def _parse_vehicle_list(data: bytes, strings: dict[int, str]) -> list[Manufacturer]:
    if len(data) < 0x20:
        raise BundleError("VEHICLELIST.BNDL: VehicleList header is truncated")
    version, vehicle_count, maker_count, vehicles_offset, makers_offset = struct.unpack_from("<5I", data, 0)
    if version != 1017:
        raise BundleError(f"unsupported PC VehicleList version {version}; expected 1017")
    if vehicle_count > 100_000 or maker_count > 10_000:
        raise BundleError("VehicleList contains unreasonable record counts")
    if vehicles_offset < 0x14 or vehicles_offset + vehicle_count * VEHICLE_LIST_ROW_SIZE > len(data):
        raise BundleError("VehicleList vehicle records are outside the resource")
    maker_size = 20  # PC retail 1017 manufacturer record
    if makers_offset < vehicles_offset + vehicle_count * VEHICLE_LIST_ROW_SIZE:
        raise BundleError("VehicleList manufacturer table overlaps vehicle records")
    if makers_offset + maker_count * maker_size > len(data):
        raise BundleError("VehicleList manufacturer records are outside the resource")

    manufacturers: dict[int, Manufacturer] = {}
    for index in range(maker_count):
        record = makers_offset + index * maker_size
        manufacturer_id, name_string_id = struct.unpack_from("<II", data, record)
        name = strings.get(name_string_id, "").strip()
        if not manufacturer_id:
            continue
        if not name:
            name = f"Unknown manufacturer ({manufacturer_id})"
        current = manufacturers.get(manufacturer_id)
        if current and current.name != name:
            raise BundleError(
                f"manufacturer ID {manufacturer_id} resolves to conflicting names "
                f"({current.name!r}, {name!r})"
            )
        manufacturers[manufacturer_id] = Manufacturer(manufacturer_id, name)
    if not manufacturers:
        raise BundleError("VehicleList contains no manufacturer records")
    return sorted(manufacturers.values(), key=lambda item: (item.name.casefold(), item.manufacturer_id))


def load_manufacturers(game_dir: str | Path) -> list[Manufacturer]:
    """Load native manufacturers from a retail PC game directory."""
    root = Path(game_dir).expanduser()
    vehicle_list_path = root / "VEHICLES" / "VEHICLELIST.BNDL"
    language_path = root / "UI" / "LANGUAGE" / "0001.BNDL"
    missing = [str(path) for path in (vehicle_list_path, language_path) if not path.is_file()]
    if missing:
        raise FileNotFoundError(
            "Impossible de charger les constructeurs. Fichier(s) introuvable(s): " + "; ".join(missing)
        )
    vehicle_data = _resource_payload(vehicle_list_path, TYPE_VEHICLE_LIST)
    language_data = _resource_payload(language_path, TYPE_LOCALISED_TEXT)
    strings = _parse_localised_text(language_data)
    return _parse_vehicle_list(vehicle_data, strings)


def custom_manufacturer_id(name: str, occupied_ids: set[int] | None = None) -> int:
    """Return a stable private-range uint32 ID (signed-safe range) for a custom manufacturer name.

    The same normalized brand name produces the same ID across addon vehicles.
    A collision with a known native ID is resolved by linear probing.
    """
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Le nom de la marque personnalisée est obligatoire.")
    normalized = unicodedata.normalize("NFKC", name).strip().casefold()
    digest = zlib.crc32(normalized.encode("utf-8")) & 0x0FFFFFFF
    candidate = 0x70000000 | digest
    occupied = occupied_ids or set()
    for _ in range(0x10000000):
        if candidate not in occupied and candidate != 0xFFFFFFFF:
            return candidate
        low = (candidate + 1) & 0x0FFFFFFF
        candidate = 0x70000000 | low
    raise ValueError("Impossible d'allouer un ID de constructeur personnalisé.")
