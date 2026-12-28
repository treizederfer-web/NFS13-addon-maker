import struct
import tempfile
import unittest
from pathlib import Path

from nfs13_addon_maker.bndl import Bundle, Resource, PLATFORM_PC
from nfs13_addon_maker.game_data import (
    _parse_localised_text,
    _parse_vehicle_list,
    custom_manufacturer_id,
    load_manufacturers,
)


def make_localised_text(entries: list[tuple[int, str]]) -> bytes:
    ids_offset = 0x10
    entries_offset = ids_offset + 4 * len(entries)
    string_offset = entries_offset + 8 * len(entries)
    out = bytearray(struct.pack("<4I", 1, len(entries), ids_offset, entries_offset))
    out += struct.pack(f"<{len(entries)}I", *[sid for sid, _ in entries])
    strings = bytearray()
    for _sid, value in entries:
        raw = (value + "\0").encode("utf-16-le")
        out += struct.pack("<II", string_offset + len(strings), len(raw) // 2)
        strings += raw
    out += strings
    return bytes(out)


def make_vehicle_list(makers: list[tuple[int, int]]) -> bytes:
    vehicle_count = 0
    maker_count = len(makers)
    vehicles_offset = 0x20
    makers_offset = vehicles_offset + vehicle_count * 0x70
    out = bytearray(struct.pack("<5I", 1017, vehicle_count, maker_count, vehicles_offset, makers_offset))
    out += bytes(0x20 - len(out))
    for manufacturer_id, name_string_id in makers:
        out += struct.pack("<5I", manufacturer_id, name_string_id, 0, 0, 0)
    return bytes(out)


def make_resource_bundle(type_id: int, payload: bytes) -> bytes:
    resource = Resource(
        resource_id=0x0100000000001234,
        type_id=type_id,
        stream=0,
        flags=0,
        padding=0,
        import_offset=0,
        import_count=0,
        uncompressed_alignment=[4, 0, 0, 0],
        stored_alignment=[0, 0, 0, 0],
        chunks=[payload, b"", b"", b""],
        stored_chunks=[None, None, None, None],
    )
    bundle = Bundle(
        version=5,
        platform=PLATFORM_PC,
        debug_offset=0,
        entry_offset=0x70,
        chunk_offsets=[0, 0, 0, 0],
        flags=1,
        root_id=0,
        header_extra=b"\0" * 0x40,
        resources=[resource],
        chunk_alignments=[16, 0, 0, 0],
        chunk_gaps=[None, None, None, None],
    )
    return bundle.to_bytes()


class GameDataTests(unittest.TestCase):
    def test_reads_localised_text(self):
        data = make_localised_text([(0x1234, "Nissan"), (0x1235, "Toyota")])
        self.assertEqual(_parse_localised_text(data), {0x1234: "Nissan", 0x1235: "Toyota"})

    def test_reads_vehicle_manufacturers_with_native_ids(self):
        strings = {0x1234: "Nissan", 0x1235: "Toyota"}
        data = make_vehicle_list([(126418, 0x1234), (222222, 0x1235)])
        makers = _parse_vehicle_list(data, strings)
        self.assertEqual([(m.manufacturer_id, m.name) for m in makers], [(126418, "Nissan"), (222222, "Toyota")])
        self.assertIn("Nissan — 126418", [m.label for m in makers])

    def test_loads_manufacturers_from_game_directory_bundles(self):
        strings = make_localised_text([(0x1234, "Nissan")])
        vehicles = make_vehicle_list([(126418, 0x1234)])
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "VEHICLES").mkdir()
            (root / "UI" / "LANGUAGE").mkdir(parents=True)
            (root / "VEHICLES" / "VEHICLELIST.BNDL").write_bytes(make_resource_bundle(0x105, vehicles))
            (root / "UI" / "LANGUAGE" / "0001.BNDL").write_bytes(make_resource_bundle(0x201, strings))
            makers = load_manufacturers(root)
        self.assertEqual([(maker.manufacturer_id, maker.name) for maker in makers], [(126418, "Nissan")])

    def test_custom_id_is_stable_and_avoids_native_collisions(self):
        first = custom_manufacturer_id("New Brand")
        self.assertEqual(first, custom_manufacturer_id(" new brand "))
        self.assertEqual(first + 1, custom_manufacturer_id("New Brand", {first}))
        self.assertGreaterEqual(first, 0x70000000)
        self.assertLess(first, 0x80000000)

    def test_empty_custom_name_is_rejected(self):
        with self.assertRaises(ValueError):
            custom_manufacturer_id("  ")


if __name__ == "__main__":
    unittest.main()
