"""Inventory helper for the decompiled VEH_<id>_HI/LO directory layout."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import struct

from .bndl import BundleError, ENTRY_SIZE


def read_ids_index(path: str | Path) -> dict:
    data = Path(path).read_bytes()
    if len(data) < 0x70 or data[:4] != b"bnd2":
        raise BundleError(f"{path}: not a BND2 IDs index")
    version, platform = struct.unpack_from("<HH", data, 4)
    count = struct.unpack_from("<I", data, 0x0C)[0]
    entry_offset = struct.unpack_from("<I", data, 0x10)[0]
    end = entry_offset + count * ENTRY_SIZE
    if version != 5 or platform != 1 or end > len(data):
        raise BundleError(f"{path}: unsupported or truncated PC IDs index")
    types: Counter[int] = Counter()
    streams: Counter[int] = Counter()
    imports_total = 0
    ids = []
    for index in range(count):
        offset = entry_offset + index * ENTRY_SIZE
        resource_id = struct.unpack_from("<Q", data, offset)[0]
        type_id = struct.unpack_from("<I", data, offset + 0x3C)[0]
        import_count = struct.unpack_from("<H", data, offset + 0x40)[0]
        stream = data[offset + 0x43]
        types[type_id] += 1
        streams[stream] += 1
        imports_total += import_count
        ids.append({"resource_id": f"0x{resource_id:016X}", "type_id": f"0x{type_id:03X}", "stream": stream, "imports": import_count})
    return {
        "path": str(path),
        "file_size": len(data),
        "version": version,
        "platform": "PC",
        "resource_count": count,
        "entry_offset": entry_offset,
        "types": {f"0x{k:03X}": v for k, v in sorted(types.items())},
        "streams": {str(k): v for k, v in sorted(streams.items())},
        "imports_total": imports_total,
        "resources": ids,
    }


def inspect_decompiled_vehicle(folder: str | Path) -> dict:
    root = Path(folder)
    if not root.is_dir():
        raise BundleError(f"decompiled vehicle folder does not exist: {root}")
    variants = {}
    for variant in ("HI", "LO"):
        variant_dirs = list(root.glob(f"VEH_*_{variant}"))
        if len(variant_dirs) != 1:
            raise BundleError(f"expected exactly one VEH_*_{variant} directory in {root}; found {len(variant_dirs)}")
        directory = variant_dirs[0]
        ids_files = list(directory.glob("IDs_VEH_*_" + variant + ".BIN"))
        if len(ids_files) != 1:
            raise BundleError(f"expected one IDs_VEH_*_{variant}.BIN in {directory}")
        index = read_ids_index(ids_files[0])
        category_counts = {}
        total_bytes = 0
        for child in directory.iterdir():
            if child.is_dir():
                files = [p for p in child.rglob("*") if p.is_file()]
                category_counts[child.name] = {"files": len(files), "bytes": sum(p.stat().st_size for p in files)}
                total_bytes += category_counts[child.name]["bytes"]
        index["variant_folder"] = str(directory)
        index["category_counts"] = category_counts
        index["decompiled_files"] = sum(v["files"] for v in category_counts.values()) + 1
        index["decompiled_bytes"] = total_bytes + ids_files[0].stat().st_size
        variants[variant] = index
    return {"folder": str(root), "variants": variants}
