"""Read-only collision scan for candidate ADDON ResourceID low32 pools.

The caller supplies a low32 interval and the 32-bit namespace prefixes observed
in the source vehicle graph. Every full candidate ResourceID is checked against
all BNDL resource tables under the supplied root. Chunks are not decompressed.
This does not allocate IDs or write any BNDL.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


GRAPH_PROFILE = "pc-retail-typed-resource-graph-inspection-v1"

try:
    from .inspect_bndl_import_graph import _read_bundle_header_and_table
except ImportError:  # Running the research script directly from its folder.
    from inspect_bndl_import_graph import _read_bundle_header_and_table


def parse_uint32(value: str, label: str) -> int:
    try:
        parsed = int(value, 0)
    except ValueError as exc:
        raise ValueError(f"{label}: invalid integer {value!r}") from exc
    if not 0 <= parsed <= 0xFFFFFFFF:
        raise ValueError(f"{label}: value must fit uint32")
    return parsed


def namespace_prefixes_from_graph(graph: dict[str, Any]) -> set[int]:
    if graph.get("profile") != GRAPH_PROFILE:
        raise ValueError(f"resource graph must use profile {GRAPH_PROFILE!r}")
    if graph.get("read_only") is not True or graph.get("write_performed") is not False:
        raise ValueError("resource graph must declare read_only=true and write_performed=false")

    prefixes: set[int] = set()
    for variant in ("HI", "LO"):
        nodes = graph.get("variants", {}).get(variant, {}).get("nodes")
        if not isinstance(nodes, list):
            raise ValueError(f"resource graph is missing {variant}.nodes")
        for node in nodes:
            value = node.get("resource_id")
            try:
                rid = int(value, 16) if isinstance(value, str) else int(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{variant} graph node has invalid ResourceID {value!r}") from exc
            if not 0 <= rid <= 0xFFFFFFFFFFFFFFFF:
                raise ValueError(f"{variant} graph node ResourceID outside uint64 range")
            prefixes.add(rid >> 32)
    if not prefixes:
        raise ValueError("resource graph contains no ResourceID namespaces")
    return prefixes


def scan_resource_id_pool(
    bndl_root: Path,
    *,
    start_id: int,
    count: int,
    namespace_prefixes: set[int],
) -> dict[str, Any]:
    if not bndl_root.is_dir():
        raise ValueError(f"BNDL root is not a directory: {bndl_root}")
    if not 0 < start_id <= 0xFFFFFFFF:
        raise ValueError("start_id must be a positive uint32")
    if count <= 0:
        raise ValueError("count must be positive")
    end_id = start_id + count - 1
    if end_id > 0xFFFFFFFF:
        raise ValueError("candidate low32 ID range would overflow uint32")
    if not namespace_prefixes:
        raise ValueError("at least one 32-bit namespace prefix is required")
    if any(not 0 <= prefix <= 0xFFFFFFFF for prefix in namespace_prefixes):
        raise ValueError("namespace prefixes must fit uint32")

    paths = sorted(
        path for path in bndl_root.rglob("*")
        if path.is_file() and path.suffix.upper() == ".BNDL"
    )
    if not paths:
        raise ValueError(f"no .BNDL files found under {bndl_root}")

    requested = {
        (prefix << 32) | low_id
        for prefix in namespace_prefixes
        for low_id in range(start_id, end_id + 1)
    }
    collisions: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    scanned_bundles = 0
    resource_entries_scanned = 0
    skipped_non_pc = 0

    for path in paths:
        relative = path.relative_to(bndl_root).as_posix()
        try:
            endian, _compressed, resources = _read_bundle_header_and_table(path)
        except ValueError as exc:
            if str(exc).startswith("platform ") and "is not PC" in str(exc):
                skipped_non_pc += 1
                continue
            errors.append({"bundle": relative, "error": str(exc)})
            continue
        scanned_bundles += 1
        resource_entries_scanned += len(resources)

        for resource in resources:
            resource_id = int(resource["resource_id"])
            if resource_id not in requested:
                continue
            collisions.append({
                "resource_id": f"0x{resource_id:016X}",
                "namespace_prefix": f"0x{resource_id >> 32:08X}",
                "low32": f"0x{resource_id & 0xFFFFFFFF:08X}",
                "bundle": relative,
                "type_id": f"0x{int(resource['resource_type_id']):03X}",
                "stream": int(resource["stream"]),
            })

    unique_collision_ids = sorted({
        item["resource_id"] for item in collisions
    })
    all_expected = len(requested)
    return {
        "profile": "pc-retail-candidate-resource-id-pool-scan-v1",
        "read_only": True,
        "write_performed": False,
        "scan_method": "BND2 headers and resource tables only; resource chunks are not read or decompressed",
        "bndl_root": str(bndl_root),
        "candidate_range": {
            "start_low32": f"0x{start_id:08X}",
            "end_low32": f"0x{end_id:08X}",
            "count": count,
            "namespace_prefixes": [
                f"0x{prefix:08X}" for prefix in sorted(namespace_prefixes)
            ],
            "full_resource_ids_checked": all_expected,
        },
        "summary": {
            "bundle_files_found": len(paths),
            "bundle_files_scanned": scanned_bundles,
            "bundle_files_skipped_non_pc": skipped_non_pc,
            "resource_entries_scanned": resource_entries_scanned,
            "bundle_or_resource_errors": len(errors),
            "colliding_resource_entries": len(collisions),
            "distinct_colliding_full_resource_ids": len(unique_collision_ids),
            "candidate_pool_has_no_exact_collisions": not unique_collision_ids,
            "scan_complete_without_errors": scanned_bundles + skipped_non_pc == len(paths) and not errors,
            "candidate_pool_clear_within_scanned_bndls": (
                not unique_collision_ids
                and scanned_bundles + skipped_non_pc == len(paths)
                and not errors
            ),
        },
        "collisions": sorted(
            collisions,
            key=lambda item: (
                int(item["resource_id"], 16),
                item["bundle"],
                item["stream"],
                item["type_id"],
            ),
        ),
        "errors": errors,
        "warning": (
            "A clear result means only that no exact full ResourceID collision was "
            "found in the BNDL files successfully scanned under this root. It does "
            "not prove the numeric range is accepted by the game, does not inspect "
            "non-BNDL resource domains or runtime lookups, and does not authorize "
            "allocating IDs to resources whose ownership is unknown."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check a candidate low32 ResourceID range across selected namespaces."
    )
    parser.add_argument("--bndl-root", required=True, type=Path)
    parser.add_argument("--resource-graph-report", required=True, type=Path)
    parser.add_argument("--start-id", required=True, type=lambda value: parse_uint32(value, "start-id"))
    parser.add_argument("--count", required=True, type=int)
    parser.add_argument(
        "--namespace-prefix",
        action="append",
        default=[],
        type=lambda value: parse_uint32(value, "namespace-prefix"),
        help="Additional 32-bit upper ResourceID namespace to scan; source namespaces are derived from the graph.",
    )
    parser.add_argument("--output", type=Path, default=Path("candidate-resource-id-pool-v1.json"))
    args = parser.parse_args()

    try:
        graph = json.loads(args.resource_graph_report.read_text(encoding="utf-8"))
        prefixes = namespace_prefixes_from_graph(graph) | set(args.namespace_prefix)
        result = scan_resource_id_pool(
            args.bndl_root,
            start_id=args.start_id,
            count=args.count,
            namespace_prefixes=prefixes,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 2

    summary = result["summary"]
    print(f"Candidate ID pool report written: {args.output.resolve()}")
    print(
        f"BNDL={summary['bundle_files_scanned']}/{summary['bundle_files_found']} "
        f"entries={summary['resource_entries_scanned']} "
        f"collisions={summary['distinct_colliding_full_resource_ids']} "
        f"errors={summary['bundle_or_resource_errors']}"
    )
    return 0 if summary["scan_complete_without_errors"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
