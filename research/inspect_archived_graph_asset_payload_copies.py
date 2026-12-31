"""Compare archived payload copies of GT-R package-owned 3D/physics candidate nodes.

Reads four exact, versioned BNDL paths only. It never writes to the source BNDLs.
Hashes stored and uncompressed chunks and compares outgoing import signatures.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import re
import sys
import tempfile
import zlib
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.inspect_bndl_import_graph import _read_bundle_header_and_table, _read_imports
from research.inspect_resource_graph_target_payloads import _hash_chunk, _import_signature

ASSET_TYPES = {0x005, 0x051, 0x303, 0x0B2, 0x0B0, 0x060}
DEFAULT_BUNDLE_PATHS = [
    "GTR_EGOIST/VEH_435169_HI.BNDL",
    "GTR_EGOIST/VEH_435169_LO.BNDL",
    "Nissan Skyline 2027/Vehicle files/VEH_435169_HI.BNDL",
    "Nissan Skyline 2027/Vehicle files/VEH_435169_LO.BNDL",
]
REPORT_PROFILE = "pc-retail-gtr-435169-asset-payload-copy-comparison-v1"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_relative(value: str) -> str:
    raw = value.replace("\\", "/")
    path = PurePosixPath(raw)
    if path.is_absolute() or raw.startswith("/") or (len(raw) > 1 and raw[1] == ":"):
        raise ValueError(f"bundle path must be relative: {value!r}")
    if any(part in {"", ".", ".."} for part in raw.split("/")):
        raise ValueError(f"bundle path contains unsafe component: {value!r}")
    return raw


def _load_asset_targets(source_audit: dict[str, Any]) -> dict[int, dict[str, Any]]:
    if source_audit.get("profile") != "pc-retail-resource-graph-incoming-ownership-audit-v1":
        raise ValueError("unexpected source incoming-ownership audit profile")
    targets = source_audit.get("target_audits")
    summary = source_audit.get("summary")
    if not isinstance(targets, list) or not isinstance(summary, dict):
        raise ValueError("source audit lacks target_audits or summary")
    if len(targets) != summary.get("graph_node_targets_audited"):
        raise ValueError("source audit node count does not reconcile")
    selected: dict[int, dict[str, Any]] = {}
    for target in targets:
        rid_raw = target.get("resource_id")
        if not isinstance(rid_raw, str):
            raise ValueError("source audit target lacks ResourceID")
        rid = int(rid_raw, 16)
        matches = target.get("target_matches_in_scanned_bundles")
        if not isinstance(matches, list):
            raise ValueError(f"{rid_raw} lacks ResourceTable matches")
        types = {int(str(row["type_id"]), 16) for row in matches if isinstance(row, dict)}
        if not types:
            continue
        if len(types) != 1:
            raise ValueError(f"{rid_raw} has multiple ResourceTable target type IDs")
        target_type = next(iter(types))
        if target_type in ASSET_TYPES:
            selected[rid] = {
                "resource_id": f"0x{rid:016X}",
                "type_id": f"0x{target_type:03X}",
                "reference_class": target.get("base_game_reference_class"),
                "all_catalogue_reference_class": target.get("incoming_reference_class"),
                "graph_node_uses": target.get("graph_node_uses", []),
            }
    if len(selected) != 71:
        raise ValueError(f"expected 71 vehicle asset type candidates, got {len(selected)}")
    return selected


def _payload_signature(chunks: list[dict[str, Any]]) -> tuple[tuple[Any, ...], ...]:
    return tuple(
        (chunk["index"], chunk["uncompressed_sha256"], chunk["uncompressed_size"])
        for chunk in chunks
    )


def _signature_status(signatures: list[tuple[Any, ...]]) -> str:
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


def _pair_status(copies: list[dict[str, Any]], prefix: str, field: str = "payload_signature") -> str:
    signatures = [
        _copy_signature(copy, field)
        for copy in copies
        if copy["bundle_family"] == prefix
    ]
    return _signature_status(signatures)


def _cross_family_status(
    copies: list[dict[str, Any]],
    field: str,
    *,
    variant: str | None = None,
) -> str:
    source_signatures = []
    skyline_signatures = []
    for copy in copies:
        if variant is not None and copy.get("bundle_variant") != variant:
            continue
        signature = _copy_signature(copy, field)
        if copy["bundle_family"] == "GT-R source pair":
            source_signatures.append(signature)
        elif copy["bundle_family"] == "Skyline archived pair":
            skyline_signatures.append(signature)
    if not source_signatures or not skyline_signatures:
        return "not_comparable"
    return "identical" if len(set(source_signatures + skyline_signatures)) == 1 else "divergent"


def inspect_asset_payload_copies(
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
    normalized_paths = [_normalize_relative(value) for value in (bundle_paths or DEFAULT_BUNDLE_PATHS)]
    if len(normalized_paths) != len(set(normalized_paths)):
        raise ValueError("bundle path list contains duplicates")
    families = {}
    for path in normalized_paths:
        if path.startswith("GTR_EGOIST/"):
            family = "GT-R source pair"
        elif path.startswith("Nissan Skyline 2027/"):
            family = "Skyline archived pair"
        else:
            raise ValueError(f"unrecognized bundle family for explicit path: {path}")
        families[path] = family

    with source_audit_path.open("r", encoding="utf-8") as handle:
        source_audit = json.load(handle)
    targets = _load_asset_targets(source_audit)
    bundles: dict[str, Any] = {}
    copies_by_id: dict[int, list[dict[str, Any]]] = {rid: [] for rid in targets}
    total_chunks = total_stored = total_uncompressed = total_imports = 0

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
            if type_hex != targets[rid]["type_id"]:
                raise ValueError(
                    f"{relative}[{index}] {rid:016X}: type mismatch "
                    f"{type_hex} != {targets[rid]['type_id']}"
                )
            chunk_summaries = [
                _hash_chunk(path, chunk, compressed=compressed)
                for chunk in resource["chunks"]
            ]
            imports = _read_imports(path, endian, compressed, resource)
            signature = _payload_signature(chunk_summaries)
            copy = {
                "bundle": relative,
                "bundle_family": families[relative],
                "bundle_variant": (re.search(r"_(HI|LO)\.BNDL$", relative, re.IGNORECASE) or [None, None])[1].upper(),
                "resource_table_index": index,
                "resource_id": f"0x{rid:016X}",
                "resource_type_id": type_hex,
                "resource_flags": resource["resource_flags"],
                "stream": resource["stream"],
                "bundle_compressed": compressed,
                "import_offset": resource["import_offset"],
                "import_count": resource["import_count"],
                "chunks": chunk_summaries,
                "payload_signature": [list(x) for x in signature],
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
                "outgoing_import_signature": [list(x) for x in _import_signature(imports)],
            }
            copies_by_id[rid].append(copy)
            matches += 1
            total_imports += len(imports)
            for chunk in chunk_summaries:
                if chunk["stored_size"]:
                    total_chunks += 1
                    total_stored += chunk["stored_size"]
                    total_uncompressed += chunk["uncompressed_size"]
        bundles[relative] = {
            "sha256": _sha256(path),
            "bytes": path.stat().st_size,
            "bundle_compressed": compressed,
            "resource_table_entry_count": len(resources),
            "asset_candidate_rows_found": matches,
        }

    target_reports = []
    summary = {
        "asset_candidate_target_count": len(targets),
        "targets_found_in_gtr_source_pair": 0,
        "targets_found_in_skyline_pair": 0,
        "targets_found_in_both_pairs": 0,
        "targets_found_in_neither_pair": 0,
        "targets_with_multiple_observed_copies": 0,
        "targets_with_identical_payloads_across_observed_copies": 0,
        "targets_with_divergent_payloads_across_observed_copies": 0,
        "targets_with_identical_import_tables_across_observed_copies": 0,
        "targets_with_divergent_import_tables_across_observed_copies": 0,
        "targets_with_identical_payloads_between_source_and_skyline_pairs": 0,
        "targets_with_divergent_payloads_between_source_and_skyline_pairs": 0,
        "targets_with_identical_import_tables_between_source_and_skyline_pairs": 0,
        "targets_with_divergent_import_tables_between_source_and_skyline_pairs": 0,
    }
    for rid, target in sorted(targets.items()):
        copies = copies_by_id[rid]
        payload_signatures = [_payload_signature(copy["chunks"]) for copy in copies]
        import_signatures = [tuple(tuple(x) for x in copy["outgoing_import_signature"]) for copy in copies]
        payload_status = _signature_status(payload_signatures)
        import_status = _signature_status(import_signatures)
        source_status = _pair_status(copies, "GT-R source pair")
        skyline_status = _pair_status(copies, "Skyline archived pair")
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
        source_present = source_status != "absent"
        skyline_present = skyline_status != "absent"
        summary["targets_found_in_gtr_source_pair"] += int(source_present)
        summary["targets_found_in_skyline_pair"] += int(skyline_present)
        summary["targets_found_in_both_pairs"] += int(source_present and skyline_present)
        summary["targets_found_in_neither_pair"] += int(not source_present and not skyline_present)
        summary["targets_with_identical_payloads_between_source_and_skyline_pairs"] += int(cross_payload_status == "identical")
        summary["targets_with_divergent_payloads_between_source_and_skyline_pairs"] += int(cross_payload_status == "divergent")
        summary["targets_with_identical_import_tables_between_source_and_skyline_pairs"] += int(cross_import_status == "identical")
        summary["targets_with_divergent_import_tables_between_source_and_skyline_pairs"] += int(cross_import_status == "divergent")
        if len(copies) > 1:
            summary["targets_with_multiple_observed_copies"] += 1
        if payload_status == "identical":
            summary["targets_with_identical_payloads_across_observed_copies"] += 1
        elif payload_status == "divergent":
            summary["targets_with_divergent_payloads_across_observed_copies"] += 1
        if import_status == "identical":
            summary["targets_with_identical_import_tables_across_observed_copies"] += 1
        elif import_status == "divergent":
            summary["targets_with_divergent_import_tables_across_observed_copies"] += 1
        target_reports.append({
            **target,
            "observed_copy_count": len(copies),
            "payload_status_across_observed_copies": payload_status,
            "outgoing_import_table_status_across_observed_copies": import_status,
            "gt_r_source_pair_payload_status": source_status,
            "skyline_archived_pair_payload_status": skyline_status,
            "cross_family_payload_status": cross_payload_status,
            "cross_family_import_table_status": cross_import_status,
            "cross_family_payload_status_by_variant": payload_by_variant,
            "cross_family_import_table_status_by_variant": imports_by_variant,
            "payload_same_between_pairs": (
                cross_payload_status == "identical"
                if cross_payload_status in {"identical", "divergent"} else None
            ),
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
            "scope": "The 71 ResourceGraph nodes whose target BNDL types are Renderable, Model, ConvexHull, Skeleton, AnimationList or PolygonSoupList.",
            "bundles": "Only the four exact archived paths supplied to this tool are inspected; this is not the full installed-root ResourceTable catalogue.",
            "payload_identity": "Chunk payload equality compares SHA-256 of uncompressed chunk bytes and uncompressed sizes. Empty chunks are represented explicitly by the hash helper.",
            "cross_family_identity": "The GT-R source pair and Skyline archived pair are compared directly whenever both have a copy; HI and LO comparisons are reported separately.",
            "import_identity": "Outgoing import tables are compared by exact target ResourceID, raw/decoded offset, high-bit flag and padding.",
            "limitations": [
                "Archived bundle copies do not establish which copies are mounted or selected by the installed game's ResourceManager.",
                "A matching ResourceID in two bundles does not imply matching payload or import tables.",
                "The Skyline archived pair is a mod package copy and is not representative of all installed mods.",
                "No BNDL is modified; the script only opens and hashes chunks.",
            ],
        },
        "summary": {
            **summary,
            "bundles_inspected": len(bundles),
            "bundle_metadata": bundles,
            "nonempty_chunks_hashed": total_chunks,
            "stored_bytes_hashed": total_stored,
            "uncompressed_bytes_hashed": total_uncompressed,
            "outgoing_import_references": total_imports,
        },
        "target_audits": target_reports,
    }
    if output_path is not None:
        if output_path.exists() and not overwrite:
            raise FileExistsError(f"output exists (pass --overwrite): {output_path}")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=output_path.name + ".", suffix=".tmp", dir=output_path.parent)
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
    parser = argparse.ArgumentParser(description="Compare payload copies of GT-R graph asset candidates in archived BNDLs.")
    parser.add_argument("--bndl-root", required=True, type=Path)
    parser.add_argument("--source-audit", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--bundle-path", action="append", dest="bundle_paths")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    try:
        result = inspect_asset_payload_copies(
            args.bndl_root, args.source_audit, args.bundle_paths,
            overwrite=args.overwrite, output_path=args.output,
        )
    except (OSError, KeyError, TypeError, ValueError, zlib.error, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2
    summary = result["summary"]
    print(f"Asset target IDs: {summary['asset_candidate_target_count']}")
    print(
        "Found in source / Skyline / both / neither: "
        f"{summary['targets_found_in_gtr_source_pair']} / "
        f"{summary['targets_found_in_skyline_pair']} / "
        f"{summary['targets_found_in_both_pairs']} / "
        f"{summary['targets_found_in_neither_pair']}"
    )
    print(
        "Different payloads / identical payloads across observed copies: "
        f"{summary['targets_with_divergent_payloads_across_observed_copies']} / "
        f"{summary['targets_with_identical_payloads_across_observed_copies']}"
    )
    print(f"Chunks hashed: {summary['nonempty_chunks_hashed']}; outgoing imports: {summary['outgoing_import_references']}")
    print(f"Output: {args.output.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
