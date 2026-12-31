"""Compare archived copies of all 55 GT-R base-game cross-vehicle graph nodes.

The audit is read-only and inspects four exact archived HI/LO BNDLs:
the GT-R source pair and one archived Skyline package pair. It compares all
uncompressed chunks and outgoing imports, while keeping HI and LO comparisons
separate. It does not infer runtime mount state or resolver precedence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.inspect_bndl_import_graph import _read_bundle_header_and_table, _read_imports
from research.inspect_resource_graph_target_payloads import _hash_chunk, _import_signature

SOURCE_PROFILE = "pc-retail-resource-graph-incoming-ownership-audit-v1"
REPORT_PROFILE = "pc-retail-gtr-435169-base-cross-node-payload-copy-comparison-v1"
EXPECTED_TARGET_COUNT = 55
DEFAULT_BUNDLE_PATHS = [
    "GTR_EGOIST/VEH_435169_HI.BNDL",
    "GTR_EGOIST/VEH_435169_LO.BNDL",
    "Nissan Skyline 2027/Vehicle files/VEH_435169_HI.BNDL",
    "Nissan Skyline 2027/Vehicle files/VEH_435169_LO.BNDL",
]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _normalize_relative(value: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("bundle path must be a non-empty relative path")
    raw = value.replace("\\", "/")
    path = PurePosixPath(raw)
    if (
        path.is_absolute()
        or raw.startswith("/")
        or (len(raw) > 1 and raw[1] == ":")
        or any(part in {"", ".", ".."} for part in raw.split("/"))
        or path.suffix.casefold() != ".bndl"
    ):
        raise ValueError(f"invalid relative BNDL path: {value!r}")
    return path.as_posix()


def _parse_type_id(value: Any, label: str) -> int:
    try:
        parsed = int(str(value), 16) if isinstance(value, str) else int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}: invalid BNDL type_id {value!r}") from exc
    if isinstance(value, bool) or not 0 <= parsed <= 0xFFFFFFFF:
        raise ValueError(f"{label}: BNDL type_id is outside uint32")
    return parsed


def _load_shared_targets(source_audit: dict[str, Any]) -> dict[int, dict[str, Any]]:
    if source_audit.get("profile") != SOURCE_PROFILE:
        raise ValueError("unexpected source incoming-ownership audit profile")
    summary = source_audit.get("summary")
    targets = source_audit.get("target_audits")
    if not isinstance(summary, dict) or not isinstance(targets, list):
        raise ValueError("source audit lacks summary or target_audits")
    if summary.get("targets_with_base_cross_vehicle_reference") != EXPECTED_TARGET_COUNT:
        raise ValueError("source audit does not declare exactly 55 base cross-vehicle targets")

    selected: dict[int, dict[str, Any]] = {}
    for target in targets:
        if target.get("base_game_reference_class") != "cross_vehicle_reference":
            continue
        raw_id = target.get("resource_id")
        if not isinstance(raw_id, str):
            raise ValueError("cross-vehicle target lacks a full ResourceID string")
        try:
            rid = int(raw_id, 16)
        except ValueError as exc:
            raise ValueError(f"invalid ResourceID {raw_id!r}") from exc
        if not 0 < rid <= 0xFFFFFFFFFFFFFFFF or rid in selected:
            raise ValueError(f"invalid or duplicate cross-vehicle ResourceID: {raw_id}")

        uses = target.get("graph_node_uses")
        if not isinstance(uses, list) or not uses:
            raise ValueError(f"{raw_id}: missing graph_node_uses")
        graph_types = {
            _parse_type_id(item.get("resource_type_id"), f"{raw_id} graph use")
            for item in uses
        }
        matches = target.get("target_matches_in_scanned_bundles")
        if not isinstance(matches, list):
            raise ValueError(f"{raw_id}: missing ResourceTable match list")
        match_types = {
            _parse_type_id(item.get("type_id"), f"{raw_id} ResourceTable match")
            for item in matches
            if isinstance(item, dict) and item.get("type_id") is not None
        }
        if len(graph_types) != 1 or (match_types and len(match_types) != 1):
            raise ValueError(f"{raw_id}: inconsistent type_id evidence")
        if match_types and match_types != graph_types:
            raise ValueError(f"{raw_id}: ResourceTable and ResourceGraph types disagree")
        type_id = next(iter(graph_types))
        selected[rid] = {
            "resource_id": f"0x{rid:016X}",
            "resource_type_id": f"0x{type_id:03X}",
            "graph_node_uses": uses,
            "incoming_edge_count": target.get("incoming_edge_count"),
            "distinct_source_resource_count": target.get("distinct_source_resource_count"),
            "distinct_source_vehicle_count": len(target.get("distinct_source_vehicle_ids", [])),
            "source_category_edge_counts": target.get("source_category_edge_counts", {}),
            "incoming_reference_class": target.get("incoming_reference_class"),
            "base_game_reference_class": target.get("base_game_reference_class"),
            "catalogue_resource_table_match_rows": len(matches),
            "catalogue_match_bundle_counts": _count_match_categories(matches),
            "catalogue_match_mod_rows": sum(
                1 for row in matches if str(row.get("bundle", "")).startswith("mods/")
            ),
        }
    if len(selected) != EXPECTED_TARGET_COUNT:
        raise ValueError(f"expected 55 base cross-vehicle targets, got {len(selected)}")
    return selected


def _count_match_categories(matches: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in matches:
        bundle = str(row.get("bundle", ""))
        if bundle.startswith("mods/"):
            category = "mods"
        elif bundle.startswith("HAWAII/"):
            category = "HAWAII"
        elif bundle.startswith("VEHICLES/"):
            category = "VEHICLES"
        else:
            category = bundle.split("/", 1)[0] if bundle else "unknown"
        counts[category] = counts.get(category, 0) + 1
    return dict(sorted(counts.items()))


def _payload_signature(chunks: list[dict[str, Any]]) -> tuple[tuple[Any, ...], ...]:
    return tuple(
        (chunk["index"], chunk["uncompressed_sha256"], chunk["uncompressed_size"])
        for chunk in chunks
    )


def _signature_status(signatures: list[tuple[tuple[Any, ...], ...]]) -> str:
    if not signatures:
        return "absent"
    if len(signatures) == 1:
        return "single_copy"
    return "identical" if len(set(signatures)) == 1 else "divergent"


def _copy_signature(copy: dict[str, Any], field: str) -> tuple[tuple[Any, ...], ...]:
    value = copy.get(field)
    if not isinstance(value, list):
        raise ValueError(f"copy lacks list signature field {field!r}")
    return tuple(tuple(item) for item in value)


def _family_status(copies: list[dict[str, Any]], family: str, field: str) -> str:
    signatures = [
        _copy_signature(copy, field)
        for copy in copies
        if copy.get("bundle_family") == family
    ]
    return _signature_status(signatures)


def _cross_family_status(
    copies: list[dict[str, Any]],
    field: str,
    *,
    variant: str | None = None,
) -> str:
    if variant is None:
        per_variant = [
            _cross_family_status(copies, field, variant=item)
            for item in ("HI", "LO")
        ]
        comparable = [item for item in per_variant if item != "not_comparable"]
        if not comparable:
            return "not_comparable"
        return "divergent" if "divergent" in comparable else "identical"

    source_present = False
    skyline_present = False
    signatures: list[tuple[tuple[Any, ...], ...]] = []
    for copy in copies:
        if copy.get("bundle_variant") != variant:
            continue
        signature = _copy_signature(copy, field)
        if copy.get("bundle_family") == "GT-R source pair":
            source_present = True
            signatures.append(signature)
        elif copy.get("bundle_family") == "Skyline archived pair":
            skyline_present = True
            signatures.append(signature)
    if not source_present or not skyline_present:
        return "not_comparable"
    return "identical" if len(set(signatures)) == 1 else "divergent"


def inspect_shared_graph_node_payload_copies(
    bndl_root: Path,
    source_audit_path: Path,
    bundle_paths: list[str] | None = None,
    *,
    overwrite: bool = False,
    output_path: Path | None = None,
) -> dict[str, Any]:
    if not bndl_root.is_dir():
        raise ValueError(f"BNDL root is not a directory: {bndl_root}")
    if not source_audit_path.is_file():
        raise ValueError(f"source ownership audit does not exist: {source_audit_path}")

    normalized_paths = [
        _normalize_relative(value) for value in (bundle_paths or DEFAULT_BUNDLE_PATHS)
    ]
    if len(normalized_paths) != len(set(normalized_paths)):
        raise ValueError("bundle path list contains duplicates")

    families: dict[str, str] = {}
    for relative in normalized_paths:
        if relative.startswith("GTR_EGOIST/"):
            family = "GT-R source pair"
        elif relative.startswith("Nissan Skyline 2027/"):
            family = "Skyline archived pair"
        else:
            raise ValueError(f"unrecognized explicit bundle family: {relative}")
        if not re.search(r"_(HI|LO)\.BNDL$", relative, re.IGNORECASE):
            raise ValueError(f"bundle path must identify HI or LO variant: {relative}")
        families[relative] = family

    with source_audit_path.open("r", encoding="utf-8") as handle:
        source_audit = json.load(handle)
    targets = _load_shared_targets(source_audit)
    copies_by_id: dict[int, list[dict[str, Any]]] = {rid: [] for rid in targets}
    bundles: dict[str, Any] = {}
    nonempty_chunks_hashed = 0
    stored_bytes_hashed = 0
    uncompressed_bytes_hashed = 0
    outgoing_import_references = 0

    root = bndl_root.resolve()
    for relative in normalized_paths:
        path = (root / Path(*PurePosixPath(relative).parts)).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"bundle path escapes root: {relative}")
        if not path.is_file():
            raise ValueError(f"required BNDL is missing: {relative}")
        endian, compressed, resources = _read_bundle_header_and_table(path)
        matches = 0
        for index, resource in enumerate(resources):
            rid = resource["resource_id"]
            if rid not in copies_by_id:
                continue
            type_hex = f"0x{resource['resource_type_id']:03X}"
            if type_hex != targets[rid]["resource_type_id"]:
                raise ValueError(
                    f"{relative}[{index}] 0x{rid:016X}: type mismatch "
                    f"{type_hex} != {targets[rid]['resource_type_id']}"
                )
            chunk_summaries = [
                _hash_chunk(path, chunk, compressed=compressed)
                for chunk in resource["chunks"]
            ]
            imports = _read_imports(path, endian, compressed, resource)
            payload_signature = _payload_signature(chunk_summaries)
            import_signature = _import_signature(imports)
            variant_match = re.search(r"_(HI|LO)\.BNDL$", relative, re.IGNORECASE)
            copy = {
                "bundle": relative,
                "bundle_family": families[relative],
                "bundle_variant": variant_match.group(1).upper(),
                "resource_table_index": index,
                "resource_id": f"0x{rid:016X}",
                "resource_type_id": type_hex,
                "resource_flags": resource["resource_flags"],
                "stream": resource["stream"],
                "bundle_compressed": compressed,
                "import_offset": resource["import_offset"],
                "import_count": resource["import_count"],
                "chunks": chunk_summaries,
                "payload_signature": [list(item) for item in payload_signature],
                "outgoing_imports": [
                    {
                        "import_index": item["import_index"],
                        "target_resource_id": f"0x{item['target_resource_id']:016X}",
                        "raw_offset": f"0x{item['raw_offset']:08X}",
                        "offset": f"0x{item['offset']:08X}",
                        "raw_offset_high_bit": item["raw_offset_high_bit"],
                        "padding": f"0x{item['padding']:08X}",
                    }
                    for item in imports
                ],
                "outgoing_import_signature": [list(item) for item in import_signature],
            }
            copies_by_id[rid].append(copy)
            matches += 1
            outgoing_import_references += len(imports)
            for chunk in chunk_summaries:
                if chunk["stored_size"]:
                    nonempty_chunks_hashed += 1
                    stored_bytes_hashed += chunk["stored_size"]
                    uncompressed_bytes_hashed += chunk["uncompressed_size"]

        bundles[relative] = {
            "sha256": _sha256(path),
            "bytes": path.stat().st_size,
            "bundle_compressed": compressed,
            "resource_table_entry_count": len(resources),
            "base_cross_graph_rows_found": matches,
        }

    target_reports: list[dict[str, Any]] = []
    summary = {
        "base_cross_graph_target_count": len(targets),
        "targets_found_in_gtr_source_pair": 0,
        "targets_found_in_skyline_archived_pair": 0,
        "targets_found_in_both_pairs": 0,
        "targets_missing_from_gtr_source_pair": 0,
        "targets_missing_from_skyline_archived_pair": 0,
        "targets_with_identical_payloads_across_observed_copies": 0,
        "targets_with_divergent_payloads_across_observed_copies": 0,
        "targets_with_identical_import_tables_across_observed_copies": 0,
        "targets_with_divergent_import_tables_across_observed_copies": 0,
        "targets_with_identical_payloads_between_pairs": 0,
        "targets_with_divergent_payloads_between_pairs": 0,
        "targets_with_identical_import_tables_between_pairs": 0,
        "targets_with_divergent_import_tables_between_pairs": 0,
        "targets_by_type_id": {},
    }

    for rid, target in sorted(targets.items()):
        copies = copies_by_id[rid]
        payload_signatures = [
            _copy_signature(copy, "payload_signature") for copy in copies
        ]
        import_signatures = [
            _copy_signature(copy, "outgoing_import_signature") for copy in copies
        ]
        payload_status = _signature_status(payload_signatures)
        import_status = _signature_status(import_signatures)
        source_payload_status = _family_status(copies, "GT-R source pair", "payload_signature")
        source_import_status = _family_status(copies, "GT-R source pair", "outgoing_import_signature")
        skyline_payload_status = _family_status(copies, "Skyline archived pair", "payload_signature")
        skyline_import_status = _family_status(copies, "Skyline archived pair", "outgoing_import_signature")
        cross_payload_status = _cross_family_status(copies, "payload_signature")
        cross_import_status = _cross_family_status(copies, "outgoing_import_signature")
        payload_by_variant = {
            variant: _cross_family_status(copies, "payload_signature", variant=variant)
            for variant in ("HI", "LO")
        }
        imports_by_variant = {
            variant: _cross_family_status(copies, "outgoing_import_signature", variant=variant)
            for variant in ("HI", "LO")
        }

        source_present = source_payload_status != "absent"
        skyline_present = skyline_payload_status != "absent"
        summary["targets_found_in_gtr_source_pair"] += int(source_present)
        summary["targets_found_in_skyline_archived_pair"] += int(skyline_present)
        summary["targets_found_in_both_pairs"] += int(source_present and skyline_present)
        summary["targets_missing_from_gtr_source_pair"] += int(not source_present)
        summary["targets_missing_from_skyline_archived_pair"] += int(not skyline_present)
        summary["targets_with_identical_payloads_across_observed_copies"] += int(payload_status == "identical")
        summary["targets_with_divergent_payloads_across_observed_copies"] += int(payload_status == "divergent")
        summary["targets_with_identical_import_tables_across_observed_copies"] += int(import_status == "identical")
        summary["targets_with_divergent_import_tables_across_observed_copies"] += int(import_status == "divergent")
        summary["targets_with_identical_payloads_between_pairs"] += int(cross_payload_status == "identical")
        summary["targets_with_divergent_payloads_between_pairs"] += int(cross_payload_status == "divergent")
        summary["targets_with_identical_import_tables_between_pairs"] += int(cross_import_status == "identical")
        summary["targets_with_divergent_import_tables_between_pairs"] += int(cross_import_status == "divergent")

        type_id = target["resource_type_id"]
        type_summary = summary["targets_by_type_id"].setdefault(type_id, {
            "target_count": 0,
            "source_pair_present": 0,
            "skyline_pair_present": 0,
            "cross_pair_payload_identical": 0,
            "cross_pair_payload_divergent": 0,
            "cross_pair_imports_identical": 0,
            "cross_pair_imports_divergent": 0,
        })
        type_summary["target_count"] += 1
        type_summary["source_pair_present"] += int(source_present)
        type_summary["skyline_pair_present"] += int(skyline_present)
        type_summary["cross_pair_payload_identical"] += int(cross_payload_status == "identical")
        type_summary["cross_pair_payload_divergent"] += int(cross_payload_status == "divergent")
        type_summary["cross_pair_imports_identical"] += int(cross_import_status == "identical")
        type_summary["cross_pair_imports_divergent"] += int(cross_import_status == "divergent")

        target_reports.append({
            **target,
            "observed_copy_count": len(copies),
            "payload_status_across_observed_copies": payload_status,
            "outgoing_import_table_status_across_observed_copies": import_status,
            "gt_r_source_pair_payload_status": source_payload_status,
            "gt_r_source_pair_import_table_status": source_import_status,
            "skyline_archived_pair_payload_status": skyline_payload_status,
            "skyline_archived_pair_import_table_status": skyline_import_status,
            "cross_family_payload_status": cross_payload_status,
            "cross_family_import_table_status": cross_import_status,
            "cross_family_payload_status_by_variant": payload_by_variant,
            "cross_family_import_table_status_by_variant": imports_by_variant,
            "observed_copies": copies,
        })

    result = {
        "profile": REPORT_PROFILE,
        "read_only": True,
        "write_performed": False,
        "source_ownership_audit": {
            "file_name": source_audit_path.name,
            "sha256": _sha256(source_audit_path),
            "profile": source_audit["profile"],
        },
        "methodology": {
            "scope": "The 55 GT-R 435169 HI/LO ResourceGraph nodes classified as base-game cross-vehicle references.",
            "bundles": "Only the four exact archived paths supplied to this tool are inspected; this is not a full installed-root payload scan.",
            "payload_identity": "Chunk payload equality compares SHA-256 of uncompressed chunk bytes and uncompressed sizes. Empty chunks are represented explicitly by the hash helper.",
            "import_identity": "Outgoing import tables are compared by exact target ResourceID, raw/decoded offset, high-bit flag and padding.",
            "variant_comparison": "HI is compared only with HI and LO only with LO; the tool never treats different variants as interchangeable.",
            "provenance": "Incoming-edge counts and ResourceTable match counts are copied from the installed-root ownership audit. They do not prove which bundle is mounted.",
            "limitations": [
                "Archived bundle copies do not establish which copies are mounted or selected by the installed game's ResourceManager.",
                "A matching ResourceID in two bundles does not imply matching payload or import tables.",
                "The Skyline archived pair is one mod package sample and is not representative of all installed mods.",
                "The ownership audit catalogue includes installed mods and is not a clean retail-only snapshot.",
                "No BNDL is modified; this tool only reads bundle tables, hashes chunks and reads outgoing imports.",
            ],
        },
        "summary": {
            **summary,
            "bundles_inspected": len(bundles),
            "bundle_metadata": bundles,
            "nonempty_chunks_hashed": nonempty_chunks_hashed,
            "stored_bytes_hashed": stored_bytes_hashed,
            "uncompressed_bytes_hashed": uncompressed_bytes_hashed,
            "outgoing_import_references": outgoing_import_references,
        },
        "target_audits": target_reports,
    }

    if output_path is not None:
        if output_path.exists() and not overwrite:
            raise FileExistsError(f"output exists (pass --overwrite): {output_path}")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            prefix=output_path.name + ".", suffix=".tmp", dir=output_path.parent
        )
        import os
        os.close(fd)
        temp_path = Path(temp_name)
        try:
            with temp_path.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump(result, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            temp_path.replace(output_path)
        finally:
            temp_path.unlink(missing_ok=True)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compare archived payload copies of 55 GT-R base cross-vehicle graph nodes."
    )
    parser.add_argument("--bndl-root", required=True, type=Path)
    parser.add_argument("--source-audit", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--bundle-path", action="append", dest="bundle_paths")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    try:
        result = inspect_shared_graph_node_payload_copies(
            args.bndl_root,
            args.source_audit,
            args.bundle_paths,
            overwrite=args.overwrite,
            output_path=args.output,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
    print(f"Wrote read-only report: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
