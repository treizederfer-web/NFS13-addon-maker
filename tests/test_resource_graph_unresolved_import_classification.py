import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from research.inspect_bndl_import_graph import build_import_catalog
from research.classify_resource_graph_unresolved_imports import (
    classify_resource_graph_unresolved_imports,
)
from research.finalize_resource_graph_unresolved_imports import (
    compact_catalog_to_unresolved_targets,
    finalize,
    finalize_from_catalogue_path,
)
from research.inspect_resource_graph_target_payloads import (
    _hash_chunk,
    _write_json,
    inspect_resource_graph_target_payloads,
)
from research.inspect_resource_id_closure_layer import (
    inspect_next_resource_id_closure_layer,
)


def make_bndl(resources, *, entry_offset=0x70, compressed=False):
    table_end = entry_offset + len(resources) * 0x48
    chunk0_parts = []
    relative_offset = 0
    rows = []
    for resource in resources:
        chunk0 = bytes(resource.get("chunk0", b""))
        stored_chunk0 = zlib.compress(chunk0) if compressed and chunk0 else chunk0
        data_offset = relative_offset if stored_chunk0 else 0
        if stored_chunk0:
            chunk0_parts.append(stored_chunk0)
            relative_offset += len(stored_chunk0)
        rows.append({
            **resource,
            "chunk0": chunk0,
            "stored_chunk0": stored_chunk0,
            "data_offset": data_offset,
        })

    chunk0_blob = b"".join(chunk0_parts)
    total_size = table_end + len(chunk0_blob)
    header = bytearray(entry_offset)
    header[:4] = b"bnd2"
    struct.pack_into(
        "<HHIII", header, 4, 5, 1, total_size, len(resources), entry_offset
    )
    struct.pack_into("<4I", header, 0x14, table_end, 0, 0, 0)
    struct.pack_into("<IQ", header, 0x24, 1 if compressed else 0, 0)

    table = bytearray(len(resources) * 0x48)
    for index, row in enumerate(rows):
        offset = index * 0x48
        struct.pack_into("<Q", table, offset, row["resource_id"])
        struct.pack_into("<4I", table, offset + 0x08, len(row["chunk0"]), 0, 0, 0)
        struct.pack_into("<4I", table, offset + 0x18, len(row["stored_chunk0"]), 0, 0, 0)
        struct.pack_into(
            "<4I", table, offset + 0x28, row["data_offset"], 0, 0, 0
        )
        struct.pack_into(
            "<2I", table, offset + 0x38,
            row.get("import_offset", 0), row["type_id"],
        )
        struct.pack_into(
            "<HBBI", table, offset + 0x40,
            row.get("import_count", 0), 0, row.get("stream", 0), 0,
        )
    return bytes(header) + bytes(table) + chunk0_blob


def owner_resource(resource_id, type_id, targets, *, stream=1, import_offset=0x10):
    data = bytearray(import_offset + len(targets) * 16)
    for index, target in enumerate(targets):
        struct.pack_into(
            "<QII", data, import_offset + index * 16,
            target, 0x80000010 + index * 8, 0,
        )
    return {
        "resource_id": resource_id,
        "type_id": type_id,
        "stream": stream,
        "import_offset": import_offset,
        "import_count": len(targets),
        "chunk0": bytes(data),
    }


def plain_resource(resource_id, type_id, *, stream=0):
    return {
        "resource_id": resource_id,
        "type_id": type_id,
        "stream": stream,
        "import_offset": 0,
        "import_count": 0,
        "chunk0": b"",
    }


def make_graph(targets):
    def uses(variant, owner_type):
        return [
            {
                "resource_id": f"0x{target:016X}",
                "owner_resource_id": f"0x{(0x010000020000A000 + index):016X}",
                "owner_type_id": owner_type,
                "owner_stream": 0,
                "owner_schema": None,
                "offset": f"0x{0x70 + index * 4:X}",
                "present_in_other_variant": False,
                "other_variant_types": [],
                "other_variant_type_names": [],
            }
            for index, target in enumerate(targets)
        ]

    return {
        "profile": "pc-retail-typed-resource-graph-inspection-v3",
        "source_vehicle_id": 435169,
        "read_only": True,
        "write_performed": False,
        "variants": {
            "HI": {
                "nodes": [],
                "unresolved_imports": (
                    uses("HI", "0x106")[:2]
                    + uses("HI", "0x015")[2:3]
                    + uses("HI", "0x002")[3:]
                ),
            },
            "LO": {
                "nodes": [],
                "unresolved_imports": (
                    uses("LO", "0x106")[:2]
                    + uses("LO", "0x015")[2:3]
                    + uses("LO", "0x002")[3:]
                ),
            },
        },
    }


class ResourceGraphUnresolvedImportClassificationTests(unittest.TestCase):
    def test_exact_source_paths_do_not_capture_same_basename_archived_mod_copies(self):
        target = 0x01000000000426D6
        graph = make_graph([target])

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source_dir = root / "GTR_EGOIST"
            source_dir.mkdir()
            (source_dir / "VEH_435169_HI.BNDL").write_bytes(make_bndl([
                owner_resource(0x010000020000A100, 0x106, [target]),
            ]))
            (source_dir / "VEH_435169_LO.BNDL").write_bytes(make_bndl([]))

            archived_copy = root / "Nissan Skyline 2027" / "Vehicle files"
            archived_copy.mkdir(parents=True)
            (archived_copy / "VEH_435169_HI.BNDL").write_bytes(make_bndl([
                plain_resource(target, 0x001, stream=0),
            ]))
            (archived_copy / "VEH_435169_LO.BNDL").write_bytes(make_bndl([
                plain_resource(target, 0x001, stream=0),
            ]))

            graph_path = root / "resource-graph-v3.json"
            graph_path.write_text(json.dumps(graph), encoding="utf-8")
            catalog = build_import_catalog(
                root,
                resource_graph_report_paths=[graph_path],
            )

        result = classify_resource_graph_unresolved_imports(
            graph,
            catalog,
            source_bundle_paths=[
                "GTR_EGOIST/VEH_435169_HI.BNDL",
                "GTR_EGOIST/VEH_435169_LO.BNDL",
            ],
        )
        resource = result["resources"][0]
        self.assertEqual(resource["ownership_classification"], "package_owned_candidate")
        categories = {
            location["bundle"]: location["category"]
            for location in resource["target_locations"]
        }
        self.assertEqual(
            categories["Nissan Skyline 2027/Vehicle files/VEH_435169_HI.BNDL"],
            "other_vehicle",
        )
        self.assertEqual(
            categories["Nissan Skyline 2027/Vehicle files/VEH_435169_LO.BNDL"],
            "other_vehicle",
        )
        self.assertNotIn(
            "source_pair",
            categories.values(),
        )
        self.assertEqual(
            result["source_bundle_paths"],
            [
                "gtr_egoist/veh_435169_hi.bndl",
                "gtr_egoist/veh_435169_lo.bndl",
            ],
        )


    def test_legacy_basename_mode_rejects_duplicate_source_paths(self):
        target = 0x01000000000426D6
        graph = make_graph([target])

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source_dir = root / "GTR_EGOIST"
            source_dir.mkdir()
            (source_dir / "VEH_435169_HI.BNDL").write_bytes(make_bndl([
                owner_resource(0x010000020000A100, 0x106, [target]),
            ]))
            (source_dir / "VEH_435169_LO.BNDL").write_bytes(make_bndl([]))

            archived_copy = root / "Nissan Skyline 2027" / "Vehicle files"
            archived_copy.mkdir(parents=True)
            (archived_copy / "VEH_435169_HI.BNDL").write_bytes(make_bndl([
                plain_resource(target, 0x001, stream=0),
            ]))
            (archived_copy / "VEH_435169_LO.BNDL").write_bytes(make_bndl([
                plain_resource(target, 0x001, stream=0),
            ]))

            graph_path = root / "resource-graph-v3.json"
            graph_path.write_text(json.dumps(graph), encoding="utf-8")
            catalog = build_import_catalog(
                root,
                resource_graph_report_paths=[graph_path],
            )

        self.assertEqual(len(catalog["discovered_bundle_paths"]), 4)
        with self.assertRaisesRegex(
            ValueError,
            "matches 2 scanned paths.*source-bundle-path",
        ):
            classify_resource_graph_unresolved_imports(graph, catalog)

    def test_classifier_rejects_catalog_without_discovered_bundle_paths(self):
        target = 0x01000000000426D9
        graph = make_graph([target])
        catalog = {
            "profile": "pc-retail-bndl-import-reference-catalog-v1",
            "read_only": True,
            "write_performed": False,
            "filters": {
                "resource_graph_unresolved_import_target_ids": 1,
                "resource_graph_unresolved_import_target_resource_ids": [
                    f"0x{target:016X}"
                ],
            },
            "summary": {
                "bundle_files_found": 1,
                "bundle_files_scanned": 1,
                "bundle_files_skipped_non_pc": 0,
                "bundle_or_resource_errors": 0,
            },
            "edges": [],
            "resource_graph_unresolved_import_target_matches": [
                {"resource_id": f"0x{target:016X}", "matches": []}
            ],
        }
        with self.assertRaisesRegex(
            ValueError,
            "lacks discovered_bundle_paths",
        ):
            classify_resource_graph_unresolved_imports(graph, catalog)

    def test_exact_source_paths_must_exist_in_scanned_path_inventory(self):
        target = 0x01000000000426DA
        graph = make_graph([target])

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source_dir = root / "GTR_EGOIST"
            source_dir.mkdir()
            (source_dir / "VEH_435169_HI.BNDL").write_bytes(make_bndl([
                owner_resource(0x010000020000A100, 0x106, [target]),
            ]))
            (source_dir / "VEH_435169_LO.BNDL").write_bytes(make_bndl([]))
            graph_path = root / "resource-graph-v3.json"
            graph_path.write_text(json.dumps(graph), encoding="utf-8")
            catalog = build_import_catalog(
                root,
                resource_graph_report_paths=[graph_path],
            )

        with self.assertRaisesRegex(
            ValueError,
            "explicit source bundle paths were not found",
        ):
            classify_resource_graph_unresolved_imports(
                graph,
                catalog,
                source_bundle_paths=[
                    "GTR_EGOIST/VEH_435169_HI.BNDL",
                    "ARCHIVE_COPY/VEH_435169_LO.BNDL",
                ],
            )

    def test_exact_source_path_match_still_detects_source_pair_presence_conflict(self):
        target = 0x01000000000426D7
        graph = make_graph([target])

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source_dir = root / "GTR_EGOIST"
            source_dir.mkdir()
            (source_dir / "VEH_435169_HI.BNDL").write_bytes(make_bndl([
                owner_resource(0x010000020000A100, 0x106, [target]),
                plain_resource(target, 0x001, stream=0),
            ]))
            (source_dir / "VEH_435169_LO.BNDL").write_bytes(make_bndl([]))
            graph_path = root / "resource-graph-v3.json"
            graph_path.write_text(json.dumps(graph), encoding="utf-8")
            catalog = build_import_catalog(
                root,
                resource_graph_report_paths=[graph_path],
            )

        result = classify_resource_graph_unresolved_imports(
            graph,
            catalog,
            source_bundle_paths=[
                "GTR_EGOIST/VEH_435169_HI.BNDL",
                "GTR_EGOIST/VEH_435169_LO.BNDL",
            ],
        )
        resource = result["resources"][0]
        self.assertEqual(
            resource["ownership_classification"],
            "source_pair_presence_conflict",
        )
        self.assertEqual(
            resource["target_locations"][0]["category"],
            "source_pair",
        )

    def test_source_bundle_paths_reject_parent_traversal(self):
        target = 0x01000000000426D8
        graph = make_graph([target])
        catalog = {
            "profile": "pc-retail-bndl-import-reference-catalog-v1",
            "read_only": True,
            "write_performed": False,
            "filters": {
                "resource_graph_unresolved_import_target_ids": 1,
                "resource_graph_unresolved_import_target_resource_ids": [
                    f"0x{target:016X}"
                ],
            },
            "summary": {
                "bundle_files_found": 1,
                "bundle_files_scanned": 1,
                "bundle_files_skipped_non_pc": 0,
                "bundle_or_resource_errors": 0,
            },
            "edges": [],
            "resource_graph_unresolved_import_target_matches": [
                {"resource_id": f"0x{target:016X}", "matches": []}
            ],
        }
        for invalid_path in (
            "../GTR_EGOIST/VEH_435169_HI.BNDL",
            "/GTR_EGOIST/VEH_435169_HI.BNDL",
            "C:/Game/GTR_EGOIST/VEH_435169_HI.BNDL",
        ):
            with self.subTest(path=invalid_path):
                with self.assertRaisesRegex(ValueError, "normalized relative BNDL paths"):
                    classify_resource_graph_unresolved_imports(
                        graph,
                        catalog,
                        source_bundle_paths=[invalid_path],
                    )

    def test_exact_unresolved_targets_are_filtered_and_classified_by_location(self):
        target_global = 0x0100000000001001
        target_other_vehicle = 0x0100000000001002
        target_mod_only = 0x0100000000001003
        target_missing = 0x0100000000001004
        targets = [
            target_global,
            target_other_vehicle,
            target_mod_only,
            target_missing,
        ]
        graph = make_graph(targets)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source_pair = root / "VEHICLES"
            source_pair.mkdir()
            (source_pair / "VEH_435169_HI.BNDL").write_bytes(make_bndl([
                owner_resource(0x010000020000A100, 0x106, targets),
            ]))
            (source_pair / "VEH_435169_LO.BNDL").write_bytes(make_bndl([]))
            (root / "SOUND").mkdir()
            (root / "SOUND" / "GLOBAL.BNDL").write_bytes(make_bndl([
                plain_resource(target_global, 0x15, stream=0),
            ]))
            (source_pair / "VEH_122682_HI.BNDL").write_bytes(make_bndl([
                plain_resource(target_other_vehicle, 0x051, stream=1),
            ]))
            (root / "mods" / "Fixture").mkdir(parents=True)
            (root / "mods" / "Fixture" / "CUSTOM.BNDL").write_bytes(make_bndl([
                plain_resource(target_mod_only, 0x015, stream=1),
            ]))
            graph_path = root / "resource-graph-v3.json"
            graph_path.write_text(json.dumps(graph), encoding="utf-8")

            catalog = build_import_catalog(
                root,
                resource_graph_report_paths=[graph_path],
            )

        self.assertEqual(catalog["summary"]["filtered_import_edges"], 4)
        self.assertEqual(
            catalog["filters"]["resource_graph_unresolved_import_target_ids"], 4
        )
        self.assertEqual(
            catalog["filters"]["resource_graph_unresolved_import_target_resource_ids"],
            [f"0x{target:016X}" for target in sorted(targets)],
        )
        self.assertTrue(
            all(
                edge["matched_unresolved_resource_graph_imports"]
                for edge in catalog["edges"]
            )
        )
        self.assertEqual(
            len(catalog["resource_graph_unresolved_import_target_matches"]),
            len(targets),
        )
        result = classify_resource_graph_unresolved_imports(graph, catalog)
        resources = {item["resource_id"]: item for item in result["resources"]}

        self.assertEqual(
            resources[f"0x{target_global:016X}"]["ownership_classification"],
            "game_shared_candidate",
        )
        self.assertEqual(
            resources[f"0x{target_other_vehicle:016X}"]["ownership_classification"],
            "package_owned_candidate",
        )
        self.assertEqual(
            resources[f"0x{target_mod_only:016X}"]["ownership_classification"],
            "mods_only_dependency",
        )
        self.assertEqual(
            resources[f"0x{target_missing:016X}"]["ownership_classification"],
            "missing_from_scanned_bndl_catalog",
        )
        self.assertEqual(
            result["resource_graph_summary"]["unresolved_import_references_by_variant"],
            {"HI": 4, "LO": 4},
        )
        self.assertEqual(
            result["summary"]["classification_counts"],
            {
                "game_shared_candidate": 1,
                "missing_from_scanned_bndl_catalog": 1,
                "mods_only_dependency": 1,
                "package_owned_candidate": 1,
            },
        )

    def test_classifies_global_resource_with_no_reverse_import_edges(self):
        target = 0x0100000000004001
        graph = make_graph([target])

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "VEHICLES").mkdir()
            (root / "VEHICLES" / "VEH_435169_HI.BNDL").write_bytes(
                make_bndl([plain_resource(0x0100000000004AAA, 0x106)])
            )
            (root / "VEHICLES" / "VEH_435169_LO.BNDL").write_bytes(make_bndl([]))
            (root / "SOUND").mkdir()
            (root / "SOUND" / "GLOBAL.BNDL").write_bytes(
                make_bndl([plain_resource(target, 0x15, stream=0)])
            )
            graph_path = root / "resource-graph-v3.json"
            graph_path.write_text(json.dumps(graph), encoding="utf-8")
            catalog = build_import_catalog(
                root,
                resource_graph_report_paths=[graph_path],
            )

        self.assertEqual(catalog["summary"]["filtered_import_edges"], 0)
        direct = catalog["resource_graph_unresolved_import_target_matches"]
        self.assertEqual(len(direct), 1)
        self.assertEqual(direct[0]["resource_id"], f"0x{target:016X}")
        self.assertEqual(direct[0]["matches"][0]["bundle"], "SOUND/GLOBAL.BNDL")

        result = classify_resource_graph_unresolved_imports(graph, catalog)
        resource = result["resources"][0]
        self.assertEqual(resource["incoming_import_edge_count"], 0)
        self.assertEqual(resource["ownership_classification"], "game_shared_candidate")

    def test_compactor_removes_graph_node_edges_but_preserves_unresolved_target_analysis(self):
        target = 0x0100000000005001
        graph_node = 0x0100000000005002
        graph = make_graph([target])
        graph["variants"]["HI"]["nodes"] = [{
            "resource_id": f"0x{graph_node:016X}",
            "type_id": "0x106",
            "stream": 0,
            "schema": None,
            "depth_from_root": 1,
        }]

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            vehicle = root / "VEHICLES"
            vehicle.mkdir()
            (vehicle / "VEH_435169_HI.BNDL").write_bytes(make_bndl([
                owner_resource(0x010000020000A100, 0x106, [graph_node, target]),
            ]))
            (vehicle / "VEH_435169_LO.BNDL").write_bytes(make_bndl([]))
            sound = root / "SOUND"
            sound.mkdir()
            (sound / "GLOBAL.BNDL").write_bytes(make_bndl([
                plain_resource(target, 0x015, stream=0),
            ]))
            graph_path = root / "resource-graph-v3.json"
            graph_path.write_text(json.dumps(graph), encoding="utf-8")
            full_catalog = build_import_catalog(
                root,
                resource_graph_report_paths=[graph_path],
            )

        self.assertEqual(full_catalog["summary"]["filtered_import_edges"], 2)
        compact, classification, source_paths = finalize(
            graph,
            full_catalog,
            source_bundle_paths=[
                "VEHICLES/VEH_435169_HI.BNDL",
                "VEHICLES/VEH_435169_LO.BNDL",
            ],
        )

        self.assertEqual(len(full_catalog["edges"]), 2)
        self.assertEqual(len(compact["edges"]), 1)
        self.assertEqual(
            compact["edges"][0]["target_resource_id"],
            f"0x{target:016X}",
        )
        self.assertEqual(
            compact["filters"]["exact_target_resource_ids"],
            [f"0x{target:016X}"],
        )
        self.assertEqual(
            compact["summary"]["resource_graph_unresolved_target_edges_before_compaction"],
            2,
        )
        self.assertEqual(
            compact["summary"]["resource_graph_unresolved_target_edges_after_compaction"],
            1,
        )
        self.assertEqual(compact["summary"]["filtered_import_edges"], 1)
        self.assertEqual(
            compact["summary"]["filtered_import_edges_before_unresolved_compaction"],
            2,
        )
        self.assertEqual(compact["summary"]["full_scan_filtered_import_edges"], 2)
        self.assertEqual(compact["summary"]["edges_resolved_in_scanned_root"], 1)
        self.assertEqual(compact["summary"]["edges_unresolved_in_scanned_root"], 0)
        self.assertEqual(compact["compaction"]["edge_projection"], [
            "target_resource_id", "source_bundle", "source_type_id"
        ])
        self.assertEqual(
            classification["summary"]["classification_counts"],
            {"game_shared_candidate": 1},
        )
        self.assertEqual(source_paths[0], "VEHICLES/VEH_435169_HI.BNDL")

        # The CLI path must stream the same raw JSON instead of loading the
        # complete full-root catalogue into memory.
        with tempfile.TemporaryDirectory() as temp:
            catalogue_path = Path(temp) / "large-catalogue.json"
            full_catalog["edges"][0]["synthetic_verbose_payload"] = {
                "debug_provenance": ["x" * 1000 for _ in range(20)]
            }
            catalogue_path.write_text(json.dumps(full_catalog), encoding="utf-8")
            streamed_compact, streamed_classification, streamed_sources = (
                finalize_from_catalogue_path(
                    graph,
                    catalogue_path,
                    source_bundle_paths=[
                        "VEHICLES/VEH_435169_HI.BNDL",
                        "VEHICLES/VEH_435169_LO.BNDL",
                    ],
                )
            )
        self.assertEqual(len(streamed_compact["edges"]), 1)
        self.assertEqual(
            set(streamed_compact["edges"][0]),
            {"target_resource_id", "source_bundle", "source_type_id"},
        )
        self.assertEqual(
            streamed_classification["summary"]["classification_counts"],
            {"game_shared_candidate": 1},
        )
        self.assertEqual(streamed_sources, source_paths)

    def test_target_payload_inspection_hashes_copies_and_reads_outgoing_imports(self):
        target = 0x0100000000006101
        nested = 0x0100000000006102
        owner = owner_resource(0x010000020000A601, 0x015, [target], stream=1)
        target_payload = owner_resource(
            target,
            0x301,
            [nested],
            stream=0,
        )
        graph = make_graph([target])

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "OWNER.BNDL").write_bytes(make_bndl([owner]))

            shared = root / "GLOBAL"
            shared.mkdir()
            (shared / "GLOBALMATERIALDICTIONARY.BNDL").write_bytes(
                make_bndl([target_payload], compressed=True)
            )

            mod = root / "mods" / "Copy"
            mod.mkdir(parents=True)
            (mod / "GLOBALMATERIALDICTIONARY.BNDL").write_bytes(
                make_bndl([target_payload], compressed=False)
            )

            graph_path = root / "resource-graph-v3.json"
            graph_path.write_text(json.dumps(graph), encoding="utf-8")
            catalog = build_import_catalog(
                root,
                resource_graph_report_paths=[graph_path],
            )

            result = inspect_resource_graph_target_payloads(
                root,
                graph,
                catalog,
            )

        self.assertEqual(result["summary"]["unique_target_resource_ids"], 1)
        self.assertEqual(result["summary"]["resource_table_copy_rows_inspected"], 2)
        self.assertEqual(result["summary"]["bundle_files_inspected"], 2)
        self.assertEqual(result["summary"]["outgoing_import_references"], 2)
        self.assertEqual(result["summary"]["unique_outgoing_import_target_ids"], 1)
        self.assertEqual(
            result["summary"]["targets_with_identical_payloads_across_copies"],
            1,
        )
        self.assertEqual(
            result["summary"]["targets_with_different_payloads_across_copies"],
            0,
        )

        target_summary = result["targets"][0]
        self.assertEqual(target_summary["resource_id"], f"0x{target:016X}")
        self.assertTrue(target_summary["payload_chunks_identical_across_copies"])
        self.assertTrue(target_summary["outgoing_import_tables_identical_across_copies"])
        self.assertEqual(
            target_summary["outgoing_import_target_resource_ids"],
            [f"0x{nested:016X}"],
        )

        copies = result["resource_copies"]
        self.assertEqual(len(copies), 2)
        chunk0 = [copy["chunks"][0] for copy in copies]
        self.assertEqual(chunk0[0]["compression"], "zlib")
        self.assertEqual(chunk0[1]["compression"], "none")
        self.assertNotEqual(chunk0[0]["stored_sha256"], chunk0[1]["stored_sha256"])
        self.assertEqual(chunk0[0]["uncompressed_sha256"], chunk0[1]["uncompressed_sha256"])
        self.assertEqual(
            copies[0]["outgoing_imports"][0]["target_resource_id"],
            f"0x{nested:016X}",
        )

    def test_chunk_hashing_streams_large_zlib_output_and_counts_trailing_bytes(self):
        raw = (b"payload-block-" * 300_000)[:4_500_000]
        stored = zlib.compress(raw) + b"TAIL"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "chunk.bin"
            path.write_bytes(stored)
            result = _hash_chunk(
                path,
                {
                    "index": 2,
                    "stored_size": len(stored),
                    "uncompressed_size": len(raw),
                    "file_offset": 0,
                },
                compressed=True,
            )

        self.assertEqual(result["stored_sha256"], __import__("hashlib").sha256(stored).hexdigest())
        self.assertEqual(result["uncompressed_sha256"], __import__("hashlib").sha256(raw).hexdigest())
        self.assertEqual(result["compression"], "zlib")
        self.assertEqual(result["trailing_stored_bytes_after_zlib_eof"], 4)

    def test_target_payload_json_writer_uses_valid_newline(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "inspection.json"
            _write_json(path, {"ok": True, "count": 94})
            raw = path.read_bytes()
            self.assertTrue(raw.endswith(bytes([10])))
            self.assertEqual(json.loads(raw), {"ok": True, "count": 94})

    def test_resource_id_closure_walks_next_layer_and_stops_cycles(self):
        seed_id = 0x0100000000007101
        layer_one_id = 0x0100000000007102
        layer_two_id = 0x0100000000007103

        layer_one_global = owner_resource(
            layer_one_id,
            0x301,
            [seed_id, layer_two_id],
            stream=0,
        )
        layer_one_mod = plain_resource(layer_one_id, 0x301, stream=0)
        layer_two = plain_resource(layer_two_id, 0x001, stream=0)

        seed_manifest = {
            "profile": "pc-retail-resource-graph-target-payload-inspection-v1",
            "read_only": True,
            "write_performed": False,
            "source_vehicle_id": 435169,
            "targets": [{"resource_id": f"0x{seed_id:016X}"}],
            "closure_visited_resource_ids": [f"0x{seed_id:016X}"],
            "resource_copies": [{
                "resource_id": f"0x{seed_id:016X}",
                "resource_type_id": "0x2",
                "bundle": "SEED.BNDL",
                "outgoing_imports": [{
                    "import_index": 0,
                    "target_resource_id": f"0x{layer_one_id:016X}",
                    "raw_offset": "0x00000010",
                    "offset": "0x00000010",
                }],
            }],
        }

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            global_dir = root / "GLOBAL"
            global_dir.mkdir()
            (global_dir / "GLOBAL.BNDL").write_bytes(
                make_bndl([layer_one_global], compressed=True)
            )
            mods_dir = root / "mods" / "Example"
            mods_dir.mkdir(parents=True)
            (mods_dir / "COPY.BNDL").write_bytes(
                make_bndl([layer_one_mod])
            )
            sound_dir = root / "SOUND"
            sound_dir.mkdir()
            (sound_dir / "NEXT.BNDL").write_bytes(
                make_bndl([layer_two])
            )

            first_layer = inspect_next_resource_id_closure_layer(
                root,
                seed_manifest,
            )

            self.assertEqual(first_layer["summary"]["next_layer_target_resource_ids"], 1)
            self.assertEqual(first_layer["summary"]["targets_found_in_resource_tables"], 1)
            self.assertEqual(first_layer["summary"]["resource_table_copy_rows_inspected"], 2)
            self.assertEqual(first_layer["summary"]["outgoing_import_references"], 2)
            self.assertEqual(
                first_layer["closure_visited_resource_ids"],
                [
                    f"0x{seed_id:016X}",
                    f"0x{layer_one_id:016X}",
                ],
            )
            target_row = first_layer["targets"][0]
            self.assertFalse(target_row["payload_chunks_identical_across_copies"])
            self.assertEqual(
                target_row["outgoing_import_target_resource_ids"],
                [f"0x{seed_id:016X}", f"0x{layer_two_id:016X}"],
            )

            second_layer = inspect_next_resource_id_closure_layer(
                root,
                first_layer,
            )

        self.assertEqual(second_layer["seed_metadata"]["seed_unique_outgoing_target_ids"], 2)
        self.assertEqual(second_layer["seed_metadata"]["seed_targets_already_visited"], 1)
        self.assertEqual(second_layer["summary"]["next_layer_target_resource_ids"], 1)
        self.assertEqual(second_layer["summary"]["targets_found_in_resource_tables"], 1)
        self.assertEqual(
            second_layer["targets"][0]["resource_id"],
            f"0x{layer_two_id:016X}",
        )
        self.assertEqual(
            second_layer["closure_visited_resource_ids"],
            [
                f"0x{seed_id:016X}",
                f"0x{layer_one_id:016X}",
                f"0x{layer_two_id:016X}",
            ],
        )

    def test_classifier_rejects_missing_exact_filter_coverage(self):
        target = 0x0100000000002001
        graph = make_graph([target])
        catalog = {
            "profile": "pc-retail-bndl-import-reference-catalog-v1",
            "read_only": True,
            "write_performed": False,
            "filters": {
                "resource_graph_unresolved_import_target_ids": 0,
                "resource_graph_unresolved_import_target_resource_ids": [],
            },
            "summary": {
                "bundle_files_found": 1,
                "bundle_files_scanned": 1,
                "bundle_files_skipped_non_pc": 0,
                "bundle_or_resource_errors": 0,
            },
            "edges": [],
        }
        with self.assertRaisesRegex(ValueError, "exact full-ID coverage"):
            classify_resource_graph_unresolved_imports(graph, catalog)

    def test_classifier_rejects_scan_errors(self):
        target = 0x0100000000002001
        graph = make_graph([target])
        catalog = {
            "profile": "pc-retail-bndl-import-reference-catalog-v1",
            "read_only": True,
            "write_performed": False,
            "filters": {
                "resource_graph_unresolved_import_target_ids": 1,
                "resource_graph_unresolved_import_target_resource_ids": [
                    f"0x{target:016X}"
                ],
            },
            "summary": {
                "bundle_files_found": 1,
                "bundle_files_scanned": 1,
                "bundle_files_skipped_non_pc": 0,
                "bundle_or_resource_errors": 1,
            },
            "edges": [],
        }
        with self.assertRaisesRegex(ValueError, "scan errors"):
            classify_resource_graph_unresolved_imports(graph, catalog)

    def test_preserves_distinct_hi_lo_target_sets(self):
        hi_target = 0x0100000000003001
        lo_target = 0x0100000000003002
        graph = make_graph([hi_target])
        graph["variants"]["LO"]["unresolved_imports"] = [
            {
                "resource_id": f"0x{lo_target:016X}",
                "owner_resource_id": "0x010200010006A3E1",
                "owner_type_id": "0x002",
                "owner_stream": 0,
                "offset": "0x14",
            }
        ]
        # This test exercises graph parsing before the catalog coverage gate.
        from research.classify_resource_graph_unresolved_imports import _graph_unresolved_targets
        targets, metadata = _graph_unresolved_targets(graph)
        self.assertEqual(set(targets), {hi_target, lo_target})
        self.assertEqual(metadata["hi_only_target_ids"], [f"0x{hi_target:016X}"])
        self.assertEqual(metadata["lo_only_target_ids"], [f"0x{lo_target:016X}"])


if __name__ == "__main__":
    unittest.main()
