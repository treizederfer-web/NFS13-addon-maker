from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

# The isolated local harness may not include the existing BNDL parser modules.
# In the real Addon Maker repository they are present and these stubs are skipped.
if importlib.util.find_spec("research") is not None:
    if importlib.util.find_spec("research.inspect_bndl_import_graph") is None:
        parser_stub = types.ModuleType("research.inspect_bndl_import_graph")
        parser_stub._read_bundle_header_and_table = None
        parser_stub._read_imports = None
        sys.modules[parser_stub.__name__] = parser_stub
    if importlib.util.find_spec("research.inspect_resource_graph_target_payloads") is None:
        payload_stub = types.ModuleType("research.inspect_resource_graph_target_payloads")
        payload_stub._hash_chunk = None
        payload_stub._import_signature = lambda imports: [
            (item["target_resource_id"], item["raw_offset"], item["offset"],
             item["raw_offset_high_bit"], item["padding"])
            for item in imports
        ]
        sys.modules[payload_stub.__name__] = payload_stub

from research.inspect_archived_sampler_state_payload_copies import (
    SAMPLER_STATE_IDS,
    _cross_family_status,
    _signature_status,
    inspect_sampler_state_payload_copies,
)


class ArchivedSamplerStatePayloadComparisonTests(unittest.TestCase):
    def test_signature_status_and_cross_family_status(self):
        a = ((0, "sha-a", 32),)
        b = ((0, "sha-b", 32),)
        self.assertEqual(_signature_status([]), "absent")
        self.assertEqual(_signature_status([a]), "single_copy")
        self.assertEqual(_signature_status([a, a]), "identical")
        self.assertEqual(_signature_status([a, b]), "divergent")
        copies = [
            {"bundle_family": "GT-R source pair", "bundle_variant": "HI", "payload_signature": [[0, "sha-a", 32]]},
            {"bundle_family": "Skyline archived pair", "bundle_variant": "HI", "payload_signature": [[0, "sha-b", 32]]},
            {"bundle_family": "GT-R source pair", "bundle_variant": "LO", "payload_signature": [[0, "sha-a", 32]]},
        ]
        self.assertEqual(_cross_family_status(copies, "payload_signature"), "divergent")
        self.assertEqual(_cross_family_status(copies, "payload_signature", variant="HI"), "divergent")
        self.assertEqual(_cross_family_status(copies, "payload_signature", variant="LO"), "not_comparable")

    def test_inspects_exact_five_sampler_targets_and_compares_four_archives(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            paths = [
                "GTR_EGOIST/VEH_435169_HI.BNDL",
                "GTR_EGOIST/VEH_435169_LO.BNDL",
                "Nissan Skyline 2027/Vehicle files/VEH_435169_HI.BNDL",
                "Nissan Skyline 2027/Vehicle files/VEH_435169_LO.BNDL",
            ]
            for relative in paths:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"mock-bndl:" + relative.encode("utf-8"))

            targets = []
            for rid in SAMPLER_STATE_IDS:
                targets.append({
                    "resource_id": f"0x{rid:016X}",
                    "graph_node_uses": [{"resource_type_id": "0x007", "variant": "HI"}, {"resource_type_id": "0x007", "variant": "LO"}],
                    "target_matches_in_scanned_bundles": [{"bundle": "VEHICLES/VEH_435169_HI.BNDL"}],
                    "incoming_edge_count": 10,
                    "distinct_source_resource_count": 4,
                    "distinct_source_vehicle_ids": [1, 2, 3],
                    "source_category_edge_counts": {"vehicle": 8, "other:HAWAII": 2},
                    "incoming_reference_class": "cross_vehicle_reference",
                    "base_game_reference_class": "cross_vehicle_reference",
                })
            source_audit = {
                "profile": "pc-retail-resource-graph-incoming-ownership-audit-v1",
                "target_audits": targets,
            }
            audit_path = root / "ownership.json"
            audit_path.write_text(json.dumps(source_audit), encoding="utf-8")

            def fake_table(bundle_path: Path):
                relative = bundle_path.relative_to(root).as_posix()
                family = "Skyline" if relative.startswith("Nissan Skyline") else "GT-R"
                variant = "HI" if relative.endswith("_HI.BNDL") else "LO"
                resources = []
                for rid in SAMPLER_STATE_IDS:
                    # Diverge only the first target's archived Skyline HI payload.
                    hash_tag = f"{rid:016X}:{variant}"
                    if rid == SAMPLER_STATE_IDS[0] and family == "Skyline" and variant == "HI":
                        hash_tag += ":changed"
                    resources.append({
                        "resource_id": rid,
                        "resource_type_id": 0x007,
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

            with patch("research.inspect_archived_sampler_state_payload_copies._read_bundle_header_and_table", side_effect=fake_table), \
                 patch("research.inspect_archived_sampler_state_payload_copies._hash_chunk", side_effect=fake_hash), \
                 patch("research.inspect_archived_sampler_state_payload_copies._read_imports", return_value=[]):
                report = inspect_sampler_state_payload_copies(root, audit_path, paths)

            self.assertTrue(report["read_only"])
            self.assertFalse(report["write_performed"])
            self.assertEqual(report["summary"]["sampler_state_target_count"], 5)
            self.assertEqual(report["summary"]["targets_found_in_both_pairs"], 5)
            self.assertEqual(report["summary"]["nonempty_chunks_hashed"], 20)
            first = report["target_audits"][0]
            self.assertEqual(first["resource_id"], f"0x{SAMPLER_STATE_IDS[0]:016X}")
            self.assertEqual(first["cross_family_payload_status_by_variant"]["HI"], "divergent")
            self.assertEqual(first["cross_family_payload_status_by_variant"]["LO"], "identical")
            self.assertEqual(first["cross_family_import_table_status"], "identical")
            for target in report["target_audits"][1:]:
                self.assertEqual(target["cross_family_payload_status"], "identical")

    def test_rejects_missing_sampler_target(self):
        with self.assertRaisesRegex(ValueError, "does not contain all five"):
            from research.inspect_archived_sampler_state_payload_copies import _load_sampler_targets
            _load_sampler_targets({
                "profile": "pc-retail-resource-graph-incoming-ownership-audit-v1",
                "target_audits": [],
            })


if __name__ == "__main__":
    unittest.main()
