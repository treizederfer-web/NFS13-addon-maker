import struct
import unittest
import zlib

from nfs13_addon_maker.bndl import (
    Bundle,
    BundleError,
    Resource,
    ENTRY_SIZE,
    PLATFORM_PC,
    F_COMPRESSED,
)


def sample_bundle(*, compressed: bool) -> Bundle:
    source_id = 0x010000000006A3E1
    referenced_id = 0x010000000006A3E5
    chunk0 = bytearray(b"GENESYS-CHUNK0!!")
    chunk0.extend(struct.pack("<QII", referenced_id, 0x80000024, 0))
    resource = Resource(
        resource_id=source_id,
        type_id=0x15,
        stream=0,
        flags=0,
        padding=0x12345678,
        import_offset=16,
        import_count=1,
        uncompressed_alignment=[4, 4, 0, 0],
        stored_alignment=[0, 0, 0, 0],
        chunks=[bytes(chunk0), b"geometry-chunk", b"extra", b""],
        stored_chunks=[None, None, None, None],
    )
    debug = (
        '<ResourceStringTable>\n'
        f'<Resource id="{source_id:016x}" type="VehicleComponent" name="Test"/>\n'
        '</ResourceStringTable>\n\0'
    ).encode("latin1")
    return Bundle(
        version=5,
        platform=PLATFORM_PC,
        debug_offset=0,
        entry_offset=0x70,
        chunk_offsets=[0, 0, 0, 0],
        flags=F_COMPRESSED if compressed else 0,
        root_id=0,
        header_extra=b"\0" * 0x40,
        resources=[resource],
        chunk_alignments=[16, 16, 4, 0],
        chunk_gaps=[None, None, None, None],
        debug_data=debug,
    )


class BundleRoundTripTests(unittest.TestCase):
    def test_entry_size_and_struct_layout(self):
        self.assertEqual(ENTRY_SIZE, 0x48)
        self.assertEqual(struct.calcsize("<Q4I4I4I2IHBBI"), ENTRY_SIZE)

    def test_compressed_round_trip_and_import_table(self):
        original = sample_bundle(compressed=True).to_bytes()
        parsed = Bundle.from_bytes(original)
        self.assertEqual(parsed.platform, PLATFORM_PC)
        self.assertEqual(len(parsed.resources), 1)
        res = parsed.resources[0]
        self.assertEqual(res.type_id, 0x15)
        self.assertEqual(res.padding, 0x12345678)
        self.assertEqual(res.imports()[0].resource_id, 0x010000000006A3E5)
        self.assertEqual(res.imports()[0].raw_offset, 0x80000024)
        self.assertEqual(parsed.to_bytes(), original)

    def test_uncompressed_round_trip(self):
        original = sample_bundle(compressed=False).to_bytes()
        parsed = Bundle.from_bytes(original)
        self.assertFalse(parsed.compressed)
        self.assertEqual(parsed.resources[0].chunks[1], b"geometry-chunk")
        reparsed = Bundle.from_bytes(parsed.to_bytes())
        self.assertEqual(reparsed.resources[0].chunks, parsed.resources[0].chunks)
        self.assertEqual(reparsed.resources[0].imports(), parsed.resources[0].imports())

    def test_resource_and_import_id_remap_preserves_high_word(self):
        bundle = Bundle.from_bytes(sample_bundle(compressed=True).to_bytes())
        old_root = 0x010000000006A3E1
        new_root = 0x0100000077359402
        old_child = 0x010000000006A3E5
        new_child = 0x0100000077359406
        changed, imports = bundle.remap_resource_ids({old_root: new_root, old_child: new_child})
        self.assertEqual(changed, 1)
        self.assertEqual(imports, 1)
        self.assertEqual(bundle.resources[0].resource_id, new_root)
        self.assertEqual(bundle.resources[0].imports()[0].resource_id, new_child)
        readback = Bundle.from_bytes(bundle.to_bytes())
        self.assertEqual(readback.resources[0].resource_id, new_root)
        self.assertEqual(readback.resources[0].imports()[0].resource_id, new_child)

    def test_rejects_non_bndl_and_truncated_table(self):
        with self.assertRaises(BundleError):
            Bundle.from_bytes(b"not a bundle")
        raw = bytearray(sample_bundle(compressed=True).to_bytes())
        raw[12:16] = struct.pack("<I", 1000)
        with self.assertRaises(BundleError):
            Bundle.from_bytes(bytes(raw))


if __name__ == "__main__":
    unittest.main()
