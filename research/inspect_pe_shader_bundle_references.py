"""Inspect PE32 strings and static references for BNDL/shader bundle names.

The input executable is read-only. This is a lightweight triage pass, not a
full disassembler: it reports exact file offsets, virtual addresses, direct
absolute-VA code references, and one-hop pointer-cell references.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Section:
    name: str
    virtual_size: int
    virtual_address: int
    raw_size: int
    raw_pointer: int
    characteristics: int

    @property
    def executable(self) -> bool:
        return bool(self.characteristics & 0x20000000)

    @property
    def readable(self) -> bool:
        return bool(self.characteristics & 0x40000000)


@dataclass(frozen=True)
class PE32:
    image_base: int
    machine: int
    sections: tuple[Section, ...]

    def file_offset_to_va(self, section: Section, offset: int) -> int:
        return self.image_base + section.virtual_address + (offset - section.raw_pointer)


KEYWORDS = re.compile(rb"(?:SHADERS?|\.BNDL\b|BNDL)", re.IGNORECASE)
ASCII_RUN = re.compile(rb"[\x20-\x7e]{4,}")
UTF16_RUN = re.compile(rb"(?:[\x20-\x7e]\x00){4,}")


def parse_pe32(data: bytes) -> PE32:
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise ValueError("input is not a DOS/PE executable (missing MZ)")
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_offset + 24 > len(data) or data[pe_offset:pe_offset + 4] != b"PE\0\0":
        raise ValueError("invalid PE signature or truncated header")

    coff = pe_offset + 4
    machine, section_count, _timestamp, _symbols, _symbol_count, optional_size, _flags = (
        struct.unpack_from("<HHIIIHH", data, coff)
    )
    if machine != 0x014C:
        raise ValueError(f"expected PE32/i386 machine 0x014C, found 0x{machine:04X}")

    optional = coff + 20
    if optional + optional_size > len(data) or optional_size < 32:
        raise ValueError("truncated PE optional header")
    magic = struct.unpack_from("<H", data, optional)[0]
    if magic != 0x010B:
        raise ValueError(f"expected PE32 optional header 0x010B, found 0x{magic:04X}")
    image_base = struct.unpack_from("<I", data, optional + 28)[0]

    section_table = optional + optional_size
    if section_table + section_count * 40 > len(data):
        raise ValueError("truncated PE section table")

    sections = []
    for index in range(section_count):
        base = section_table + index * 40
        raw_name = data[base:base + 8].split(b"\0", 1)[0]
        name = raw_name.decode("ascii", errors="replace")
        virtual_size, virtual_address, raw_size, raw_pointer = struct.unpack_from(
            "<IIII", data, base + 8
        )
        characteristics = struct.unpack_from("<I", data, base + 36)[0]
        if raw_size and raw_pointer + raw_size > len(data):
            raise ValueError(f"section {name!r} raw range exceeds file size")
        sections.append(Section(
            name=name,
            virtual_size=virtual_size,
            virtual_address=virtual_address,
            raw_size=raw_size,
            raw_pointer=raw_pointer,
            characteristics=characteristics,
        ))

    return PE32(
        image_base=image_base,
        machine=machine,
        sections=tuple(sections),
    )


def _string_ranges(section: Section, data: bytes):
    raw = data[section.raw_pointer:section.raw_pointer + section.raw_size]
    for match in ASCII_RUN.finditer(raw):
        value = match.group().decode("ascii", errors="replace")
        if KEYWORDS.search(match.group()):
            yield {
                "encoding": "ascii",
                "value": value,
                "file_offset": section.raw_pointer + match.start(),
                "va": None,
                "section": section.name,
                "_offset": section.raw_pointer + match.start(),
            }
    for match in UTF16_RUN.finditer(raw):
        encoded = match.group()
        value = encoded.decode("utf-16le", errors="replace")
        if KEYWORDS.search(value.encode("ascii", errors="ignore")):
            yield {
                "encoding": "utf-16le",
                "value": value,
                "file_offset": section.raw_pointer + match.start(),
                "va": None,
                "section": section.name,
                "_offset": section.raw_pointer + match.start(),
            }


def _find_all(haystack: bytes, needle: bytes):
    if not needle:
        return
    offset = 0
    while True:
        index = haystack.find(needle, offset)
        if index < 0:
            return
        yield index
        offset = index + 1


def _context_hex(data: bytes, offset: int, radius: int = 12) -> str:
    start = max(0, offset - radius)
    end = min(len(data), offset + 4 + radius)
    return data[start:end].hex(" ")


def _code_references(data: bytes, pe: PE32, target_va: int) -> list[dict[str, Any]]:
    if target_va < 0 or target_va > 0xFFFFFFFF:
        return []
    needle = struct.pack("<I", target_va)
    refs = []
    for section in pe.sections:
        if not section.executable or not section.raw_size:
            continue
        raw = data[section.raw_pointer:section.raw_pointer + section.raw_size]
        for local_offset in _find_all(raw, needle):
            file_offset = section.raw_pointer + local_offset
            va = pe.file_offset_to_va(section, file_offset)
            refs.append({
                "section": section.name,
                "file_offset": file_offset,
                "site_va": f"0x{va:08X}",
                "context_hex": _context_hex(data, file_offset),
                "reference_kind": "direct_absolute_va_candidate",
            })
    return refs


def _pointer_cells(data: bytes, pe: PE32, target_va: int) -> list[dict[str, Any]]:
    if target_va < 0 or target_va > 0xFFFFFFFF:
        return []
    needle = struct.pack("<I", target_va)
    cells = []
    for section in pe.sections:
        if section.executable or not section.readable or not section.raw_size:
            continue
        raw = data[section.raw_pointer:section.raw_pointer + section.raw_size]
        for local_offset in _find_all(raw, needle):
            file_offset = section.raw_pointer + local_offset
            va = pe.file_offset_to_va(section, file_offset)
            cells.append({
                "section": section.name,
                "file_offset": file_offset,
                "cell_va": f"0x{va:08X}",
            })
    return cells


def inspect_pe_shader_strings(input_path: Path, output_path: Path, *, max_refs: int = 100) -> dict[str, Any]:
    if not input_path.is_file():
        raise ValueError(f"input file does not exist: {input_path}")
    data = input_path.read_bytes()
    pe = parse_pe32(data)

    strings = []
    seen = set()
    for section in pe.sections:
        for item in _string_ranges(section, data):
            va = pe.file_offset_to_va(section, item.pop("_offset"))
            item["va"] = f"0x{va:08X}"
            key = (item["section"], item["file_offset"], item["encoding"], item["value"])
            if key not in seen:
                strings.append(item)
                seen.add(key)

    findings = []
    for item in strings:
        target_va = int(item["va"], 16)
        direct = _code_references(data, pe, target_va)
        pointer_cells = _pointer_cells(data, pe, target_va)
        indirect_refs = []
        for cell in pointer_cells:
            cell_va = int(cell["cell_va"], 16)
            indirect_refs.extend(_code_references(data, pe, cell_va))

        # Keep all counts, but cap the verbose code snippets to avoid an
        # unexpectedly large report when a common literal is referenced widely.
        findings.append({
            **item,
            "direct_code_reference_count": len(direct),
            "direct_code_references": direct[:max_refs],
            "data_pointer_cell_count": len(pointer_cells),
            "data_pointer_cells": pointer_cells[:max_refs],
            "pointer_cell_code_reference_count": len(indirect_refs),
            "pointer_cell_code_references": indirect_refs[:max_refs],
        })

    result = {
        "profile": "pc-retail-pe32-bndl-shader-string-reference-triage-v1",
        "read_only": True,
        "input_modified": False,
        "input_file": input_path.name,
        "input_size": len(data),
        "input_sha256": hashlib.sha256(data).hexdigest(),
        "machine": f"0x{pe.machine:04X}",
        "image_base": f"0x{pe.image_base:08X}",
        "sections": [
            {
                "name": s.name,
                "virtual_size": s.virtual_size,
                "virtual_address": f"0x{s.virtual_address:08X}",
                "raw_size": s.raw_size,
                "raw_pointer": f"0x{s.raw_pointer:08X}",
                "executable": s.executable,
                "readable": s.readable,
            }
            for s in pe.sections
        ],
        "matched_string_count": len(strings),
        "findings": findings,
        "limitations": [
            "This is static byte-pattern triage, not instruction decoding.",
            "A direct 32-bit VA byte match is a candidate xref and may occur inside an immediate or unrelated data field.",
            "Pointer-cell matches indicate one-hop data references only; callers and runtime archive-selection priority are not established.",
            "Absence of a matching literal does not prove that the game does not load a bundle by hashed name, generated path, config table, or directory enumeration.",
        ],
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return {
        "output_path": str(output_path.resolve()),
        "bytes": output_path.stat().st_size,
        "input_size": len(data),
        "input_sha256": result["input_sha256"],
        "section_count": len(pe.sections),
        "matched_string_count": len(strings),
        "direct_code_reference_count": sum(x["direct_code_reference_count"] for x in findings),
        "pointer_cell_reference_count": sum(x["pointer_cell_code_reference_count"] for x in findings),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Find SHADERS/BNDL strings and candidate static xrefs in a PE32 dump."
    )
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--max-refs", type=int, default=100)
    args = parser.parse_args()
    try:
        result = inspect_pe_shader_strings(args.input, args.output, max_refs=args.max_refs)
    except (OSError, ValueError, struct.error) as exc:
        print(f"ERROR: {exc}")
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
