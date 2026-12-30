"""Find direct rel32 CALL/JMP references to selected PE32 virtual addresses.

This is static byte-pattern analysis. It reports x86 E8/E9 candidates in
executable sections; every result must still be verified as an instruction
boundary in a disassembler.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.inspect_pe_shader_bundle_references import parse_pe32


def inspect_relative_transfer_xrefs(
    input_path: Path,
    targets: list[int],
    output_path: Path,
) -> dict[str, Any]:
    if not input_path.is_file():
        raise ValueError(f"input file does not exist: {input_path}")
    if not targets or any(value < 0 or value > 0xFFFFFFFF for value in targets):
        raise ValueError("at least one valid 32-bit target VA is required")

    data = input_path.read_bytes()
    pe = parse_pe32(data)
    target_set = set(targets)
    hits: dict[int, list[dict[str, Any]]] = {target: [] for target in targets}

    for section in pe.sections:
        if not section.executable or section.raw_size < 5:
            continue
        raw_start = section.raw_pointer
        raw_end = raw_start + section.raw_size
        raw = data[raw_start:raw_end]
        for offset in range(0, len(raw) - 4):
            opcode = raw[offset]
            if opcode not in (0xE8, 0xE9):
                continue
            displacement = struct.unpack_from("<i", raw, offset + 1)[0]
            site_va = pe.image_base + section.virtual_address + offset
            target_va = (site_va + 5 + displacement) & 0xFFFFFFFF
            if target_va not in target_set:
                continue
            file_offset = raw_start + offset
            hits[target_va].append({
                "kind": "CALL rel32" if opcode == 0xE8 else "JMP rel32",
                "site_va": f"0x{site_va:08X}",
                "file_offset": file_offset,
                "displacement": f"0x{displacement & 0xFFFFFFFF:08X}",
                "instruction_bytes": data[file_offset:file_offset + 5].hex(" "),
                "section": section.name,
                "context_hex": data[max(raw_start, file_offset - 12):min(raw_end, file_offset + 17)].hex(" "),
            })

    result = {
        "profile": "pc-retail-pe32-relative-call-xref-v1",
        "read_only": True,
        "input_modified": False,
        "input_file": input_path.name,
        "input_size": len(data),
        "input_sha256": hashlib.sha256(data).hexdigest(),
        "image_base": f"0x{pe.image_base:08X}",
        "targets": {
            f"0x{target:08X}": {
                "relative_transfer_count": len(hits[target]),
                "references": hits[target],
            }
            for target in targets
        },
        "limitations": [
            "The byte scan does not decode instruction boundaries and may report opcode-like bytes embedded in data/immediates.",
            "Only direct E8 CALL and E9 JMP rel32 instructions are matched; indirect calls, tail dispatch tables and data references are not included.",
            "The report is xref triage, not proof of semantic caller/callee behaviour.",
        ],
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return {
        "output_path": str(output_path.resolve()),
        "bytes": output_path.stat().st_size,
        "input_size": len(data),
        "input_sha256": result["input_sha256"],
        "targets": {
            key: value["relative_transfer_count"]
            for key, value in result["targets"].items()
        },
    }


def _parse_target(value: str) -> int:
    try:
        result = int(value, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid 32-bit target VA: {value!r}") from exc
    if not 0 <= result <= 0xFFFFFFFF:
        raise argparse.ArgumentTypeError(f"target VA outside 32-bit range: {value!r}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Find direct x86 rel32 call/jump xrefs to selected PE32 VAs."
    )
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--target", required=True, action="append", type=_parse_target)
    args = parser.parse_args()
    try:
        result = inspect_relative_transfer_xrefs(args.input, args.target, args.output)
    except (OSError, ValueError, struct.error) as exc:
        print(f"ERROR: {exc}")
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
