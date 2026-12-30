from __future__ import annotations

import json
from pathlib import Path
import struct
import tempfile
import unittest

from research.inspect_pe_shader_bundle_references import (
    inspect_pe_shader_strings,
    parse_pe32,
)


def _synthetic_pe32() -> bytes:
    data = bytearray(0x600)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"

    coff = 0x84
    struct.pack_into("<HHIIIHH", data, coff, 0x014C, 2, 0, 0, 0, 0xE0, 0x010F)
    optional = coff + 20
    struct.pack_into("<H", data, optional, 0x010B)
    struct.pack_into("<I", data, optional + 28, 0x00400000)

    section_table = optional + 0xE0

    # .text: RVA 0x1000, raw file offset 0x200, executable/readable.
    data[section_table:section_table + 8] = b".text\0\0\0"
    struct.pack_into("<IIII", data, section_table + 8, 0x180, 0x1000, 0x200, 0x200)
    struct.pack_into("<I", data, section_table + 36, 0x60000020)

    # .rdata: RVA 0x2000, raw file offset 0x400, readable initialized data.
    second = section_table + 40
    data[second:second + 8] = b".rdata\0\0"
    struct.pack_into("<IIII", data, second + 8, 0x180, 0x2000, 0x200, 0x400)
    struct.pack_into("<I", data, second + 36, 0x40000040)

    string_va = 0x00402020
    pointer_cell_va = 0x00402060
    data[0x420:0x420 + len(b"SHADERS0.BNDL\0")] = b"SHADERS0.BNDL\0"
    struct.pack_into("<I", data, 0x460, string_va)

    # Direct code reference to the string and one-hop reference to its pointer cell.
    struct.pack_into("<I", data, 0x220, string_va)
    struct.pack_into("<I", data, 0x228, pointer_cell_va)
    return bytes(data)


class PE32ShaderStringReferenceTests(unittest.TestCase):
    def test_extracts_shader_bundle_string_and_direct_code_reference(self) -> None:
        data = _synthetic_pe32()
        pe = parse_pe32(data)
        self.assertEqual(pe.image_base, 0x00400000)
        self.assertEqual(pe.machine, 0x014C)
        self.assertEqual([x.name for x in pe.sections], [".text", ".rdata"])

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            input_path = root / "synthetic.exe"
            output_path = root / "shader-strings.json"
            input_path.write_bytes(data)

            result = inspect_pe_shader_strings(input_path, output_path)
            report = json.loads(output_path.read_text(encoding="utf-8"))

        self.assertEqual(result["input_sha256"], report["input_sha256"])
        self.assertTrue(report["read_only"])
        self.assertFalse(report["input_modified"])
        self.assertEqual(report["matched_string_count"], 1)

        finding = report["findings"][0]
        self.assertEqual(finding["value"], "SHADERS0.BNDL")
        self.assertEqual(finding["va"], "0x00402020")
        self.assertEqual(finding["direct_code_reference_count"], 1)
        self.assertEqual(finding["direct_code_references"][0]["site_va"], "0x00401020")
        self.assertEqual(finding["data_pointer_cell_count"], 1)
        self.assertEqual(finding["data_pointer_cells"][0]["cell_va"], "0x00402060")
        self.assertEqual(finding["pointer_cell_code_reference_count"], 1)
        self.assertEqual(
            finding["pointer_cell_code_references"][0]["site_va"],
            "0x00401028",
        )

    def test_rejects_non_pe_input(self) -> None:
        with self.assertRaisesRegex(ValueError, "missing MZ"):
            parse_pe32(b"not-a-pe")


if __name__ == "__main__":
    unittest.main()
