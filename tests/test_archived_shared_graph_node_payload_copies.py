from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research.inspect_archived_shared_graph_node_payload_copies import (
    DEFAULT_BUNDLE_PATHS,
    EXPECTED_TARGET_COUNT,
    _cross_family_status,
    _signature_status,
    inspect_shared_graph_node_payload_copies,
)


class SharedGraphNodePayloadComparisonTests(unittest.TestCase):
    def _source_audit(self):
        targets = []
        for index in range(EXPECTED_TARGET_COUNT):
            rid = 0x0100000000001000 + index
            type_id = (0x001, 0x002, 0x007, 0x015)[index % 4]
            targets.append({
                "resource_id": f"0x{rid:016X}",
                "base_game_reference_class": "cross_vehicle_reference",
                "incoming_reference_class": "cross_vehicle_reference",
                "graph_node_uses": [
                    {"resource_type_id": f"0x{type_id:03X}", "variant": "HI"},
                    {"resource_type_id": f"0x{type_id:03X}", "variant": "LO"},
                ],
                "target_matches_in_scanned_bundles": [
                    {"bundle": "VEHICLES/VEH_435169_HI.BNDL", "type_id": f"0x{type_id:X}"}
                ],
                "incoming_edge_count": index + 10,
                "distinct_source_resource_count": 3,
                "distinct_source_vehicle_ids": [1, 2, 435169],
                "source_category_edge_counts": {"vehicle": index + 10},
            })
        return {
            "profile": "pc-retail-resource-graph-incoming-ownership-audit-v1",
            "summary": {"targets_with_base_cross_vehicle_reference": EXPECTED_TARGET_COUNT},
            "target_audits": targets,
        }

    def test_signature_and_cross_family_status(self):
        a = ((0, "sha-a", 16),)
        b = ((0, "sha-b", 16),)
        self.assertEqual(_signature_status([]), "absent")
        self.assertEqual(_signature_status([a]), "single_copy")
        self.assertEqual(_signature_status([a, a]), "identical")
        self.assertEqual(_signature_status([a, b]), "divergent")
        copies = [
            {"bundle_family": "GT-R source pair", "bundle_variant": "HI", "payload_signature": [[0, "sha-a", 16]]},
            {"bundle_family": "Skyline archived pair", "bundle_variant": "HI", "payload_signature": [[0, "sha-b", 16]]},
            {"bundle_family": "GT-R source pair", "bundle_variant": "LO", "payload_signature": [[0, "sha-a", 16]]},
        ]
        self.assertEqual(_cross_family_status(copies, "payload_signature"), "divergent")
        self.assertEqual(_cross_family_status(copies, "payload_signature", variant="HI"), "divergent")
        self.assertEqual(_cross_family_status(copies, "payload_signature", variant="LO"), "not_comparable")

    def test_inspects_all_55_nodes_and_keeps_hi_lo_comparisons_separate(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            for relative in DEFAULT_BUNDLE_PATHS:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"mock-bndl:" + relative.encode("utf-8"))
            source_path = root / "source-audit.json"
            source_path.write_text(json.dumps(self._source_audit()), encoding="utf-8")

            def fake_table(bundle_path: Path):
                relative = bundle_path.relative_to(root).as_posix()
                family = "Skyline" if relative.startswith("Nissan Skyline") else "GT-R"
                variant = "HI" if relative.endswith("_HI.BNDL") else "LO"
                resources = []
                for index in range(EXPECTED_TARGET_COUNT):
                    rid = 0x0100000000001000 + index
                    type_id = (0x001, 0x002, 0x007, 0x015)[index % 4]
                    hash_tag = f"{rid:016X}:{variant}"
                    if index == 0 and family == "Skyline" and variant == "HI":
                        hash_tag += ":changed"
                    resources.append({
                        "resource_id": rid,
                        "resource_type_id": type_id,
                        "resource_flags": 0,
                        "stream": 0,
                        "import_offset": 0,
                        "import_count": 0,
                        "chunks": [{
                            "index": 0,
                            "stored_size": 4,
                            "uncompressed_size": 4,
                            "file_offset": 0,
                            "test_hash": hash_tag,
                        }],
                    })
                return "<", False, resources

            def fake_hash(_path: Path, chunk: dict, *, compressed: bool):
                return {
                    "index": chunk["index"],
                    "stored_size": chunk["stored_size"],
                    "uncompressed_size": chunk["uncompressed_size"],
                    "stored_sha256": "stored",
                    "uncompressed_sha256": chunk["test_hash"],
                    "compression": "none",
                }

            with patch("research.inspect_archived_shared_graph_node_payload_copies._read_bundle_header_and_table", side_effect=fake_table), \
                 patch("research.inspect_archived_shared_graph_node_payload_copies._hash_chunk", side_effect=fake_hash), \
                 patch("research.inspect_archived_shared_graph_node_payload_copies._read_imports", return_value=[]):
                result = inspect_shared_graph_node_payload_copies(root, source_path)

            summary = result["summary"]
            self.assertTrue(result["read_only"])
            self.assertFalse(result["write_performed"])
            self.assertEqual(summary["base_cross_graph_target_count"], 55)
            self.assertEqual(summary["targets_found_in_gtr_source_pair"], 55)
            self.assertEqual(summary["targets_found_in_skyline_archived_pair"], 55)
            self.assertEqual(summary["targets_found_in_both_pairs"], 55)
            self.assertEqual(summary["nonempty_chunks_hashed"], 220)
            first = result["target_audits"][0]
            self.assertEqual(first["cross_family_payload_status_by_variant"]["HI"], "divergent")
            self.assertEqual(first["cross_family_payload_status_by_variant"]["LO"], "identical")
            self.assertEqual(summary["targets_by_type_id"]["0x001"]["target_count"], 14)

    def test_rejects_non_reconciling_source_audit(self):
        source = self._source_audit()
        source["summary"]["targets_with_base_cross_vehicle_reference"] = 54
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source_path = root / "source.json"
            source_path.write_text(json.dumps(source), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "exactly 55"):
                inspect_shared_graph_node_payload_copies(root, source_path)


if __name__ == "__main__":
    unittest.main()
