"""Finalize a full-root ResourceGraph scan without PowerShell parsing the large JSON.

The raw scanner catalogue is kept unchanged. This utility writes a compact second
catalogue containing only edges whose exact full ResourceID is one of the
ResourceGraph unresolved import targets, then classifies those targets.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path, PurePosixPath
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.classify_resource_graph_unresolved_imports import (
    _graph_unresolved_targets,
    classify_resource_graph_unresolved_imports,
)


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: JSON root must be an object")
    return value


def _rid(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{label}: boolean is not a ResourceID")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = int(value, 16)
        except ValueError as exc:
            raise ValueError(f"{label}: invalid ResourceID {value!r}") from exc
    else:
        raise ValueError(f"{label}: missing or invalid ResourceID")
    if not 0 < parsed <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError(f"{label}: ResourceID outside nonzero uint64 range")
    return parsed




class _StreamingJSONReader:
    """Small stdlib-only incremental JSON reader for a top-level object.

    It decodes one top-level value at a time and, specially, one edge object at a
    time from the large edges array. It never holds the full raw JSON document.
    """

    def __init__(self, path: Path, *, chunk_size: int = 1024 * 1024):
        self._handle = path.open("r", encoding="utf-8")
        self._chunk_size = chunk_size
        self._buffer = ""
        self._position = 0
        self._eof = False
        self._decoder = json.JSONDecoder()

    def close(self) -> None:
        self._handle.close()

    def _fill(self) -> None:
        if self._position:
            self._buffer = self._buffer[self._position:]
            self._position = 0
        chunk = self._handle.read(self._chunk_size)
        if chunk == "":
            self._eof = True
        else:
            self._buffer += chunk

    def _skip_whitespace(self) -> None:
        while True:
            while (
                self._position < len(self._buffer)
                and self._buffer[self._position] in " \t\r\n"
            ):
                self._position += 1
            if self._position < len(self._buffer) or self._eof:
                return
            self._fill()

    def peek(self) -> str:
        self._skip_whitespace()
        if self._position >= len(self._buffer):
            return ""
        return self._buffer[self._position]

    def expect(self, expected: str) -> None:
        actual = self.peek()
        if actual != expected:
            raise ValueError(
                f"large JSON catalogue: expected {expected!r}, found {actual!r}"
            )
        self._position += 1

    def read_value(self) -> Any:
        self._skip_whitespace()
        while True:
            try:
                value, end = self._decoder.raw_decode(self._buffer, self._position)
            except json.JSONDecodeError:
                if self._eof:
                    raise
                self._fill()
                continue

            # A decoded object, array, string, or literal is already complete
            # at its closing token. Do not discard it merely because that token
            # lands exactly at the end of the current read chunk. The previous
            # implementation advanced to the next chunk and attempted to decode
            # again from its first byte, which is commonly a comma or closing
            # bracket and caused "Expecting value" on minified large catalogues.
            #
            # A JSON number is the one exception: its lexical token can continue
            # into the next chunk (for example, "12" + "345" -> 12345). Preserve
            # the number fragment and join the next chunk only when the next
            # non-whitespace character is not a legal value delimiter.
            if end == len(self._buffer) and not self._eof:
                token_fragment = self._buffer[self._position:end]
                is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
                self._position = end
                self._fill()

                if is_number:
                    self._skip_whitespace()
                    if (
                        self._position < len(self._buffer)
                        and self._buffer[self._position] not in ",]}:"
                    ):
                        self._buffer = token_fragment + self._buffer[self._position:]
                        self._position = 0
                        continue

                return value

            self._position = end
            return value

    def finish(self) -> None:
        self._skip_whitespace()
        if self._position < len(self._buffer):
            raise ValueError("large JSON catalogue contains trailing data")
        if not self._eof:
            self._fill()
            self.finish()


def _project_edge_for_classifier(edge: dict[str, Any], target_ids: set[int]) -> dict[str, Any] | None:
    target_id = _rid(edge.get("target_resource_id"), "import edge target")
    if target_id not in target_ids:
        return None

    source_bundle = edge.get("source_bundle")
    source_type_id = edge.get("source_type_id")
    if not isinstance(source_bundle, str) or not isinstance(source_type_id, str):
        raise ValueError(
            f"edge targeting 0x{target_id:016X} lacks source_bundle/source_type_id"
        )
    # The classifier only consumes these fields. Verbose edge-level provenance
    # remains fully preserved in the raw scan catalogue.
    return {
        "target_resource_id": f"0x{target_id:016X}",
        "source_bundle": source_bundle,
        "source_type_id": source_type_id,
    }


def _read_compacted_catalog_streaming(
    path: Path,
    target_ids: set[int],
) -> tuple[dict[str, Any], int]:
    """Read a large raw catalogue while retaining only minimal unresolved-target edges."""
    reader = _StreamingJSONReader(path)
    compact: dict[str, Any] = {}
    original_edge_count = 0
    saw_edges = False
    try:
        reader.expect("{")
        while reader.peek() != "}":
            key = reader.read_value()
            if not isinstance(key, str):
                raise ValueError("large JSON catalogue contains a non-string object key")
            reader.expect(":")
            if key in compact or (key == "edges" and saw_edges):
                raise ValueError(f"large JSON catalogue contains duplicate key {key!r}")

            if key == "edges":
                saw_edges = True
                reader.expect("[")
                selected: list[dict[str, Any]] = []
                while reader.peek() != "]":
                    edge = reader.read_value()
                    if not isinstance(edge, dict):
                        raise ValueError("global import catalogue edges must contain objects")
                    original_edge_count += 1
                    projected = _project_edge_for_classifier(edge, target_ids)
                    if projected is not None:
                        selected.append(projected)
                    separator = reader.peek()
                    if separator == ",":
                        reader.expect(",")
                    elif separator != "]":
                        raise ValueError("malformed edges array in global import catalogue")
                reader.expect("]")
                compact["edges"] = selected
            else:
                compact[key] = reader.read_value()

            separator = reader.peek()
            if separator == ",":
                reader.expect(",")
            elif separator != "}":
                raise ValueError("malformed top-level object in global import catalogue")

        reader.expect("}")
        reader.finish()
    finally:
        reader.close()

    if not saw_edges:
        raise ValueError("global import catalogue lacks edges array")
    return compact, original_edge_count


def _validate_catalog_target_coverage(
    graph: dict[str, Any],
    compact: dict[str, Any],
) -> list[str]:
    targets, _metadata = _graph_unresolved_targets(graph)
    expected_ids = [f"0x{value:016X}" for value in sorted(targets)]

    filters = compact.get("filters")
    if not isinstance(filters, dict):
        raise ValueError("global import catalogue lacks filters")
    if filters.get("resource_graph_unresolved_import_target_ids") != len(expected_ids):
        raise ValueError(
            "global import catalogue unresolved target count does not match ResourceGraph "
            f"({filters.get('resource_graph_unresolved_import_target_ids')} != {len(expected_ids)})"
        )
    reported = filters.get("resource_graph_unresolved_import_target_resource_ids")
    if not isinstance(reported, list):
        raise ValueError("global import catalogue lacks exact unresolved ResourceGraph target IDs")
    normalized_reported = sorted({
        f"0x{_rid(value, 'catalogue unresolved target'):016X}"
        for value in reported
    })
    if normalized_reported != expected_ids:
        raise ValueError(
            "global import catalogue exact unresolved target-ID coverage does not match ResourceGraph"
        )
    filters["exact_target_resource_ids"] = expected_ids
    return expected_ids


def _finalize_compact_catalog(
    graph: dict[str, Any],
    compact: dict[str, Any],
    *,
    edges_before: int,
    source_bundle_paths: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    expected_ids = _validate_catalog_target_coverage(graph, compact)
    edges = compact.get("edges")
    if not isinstance(edges, list):
        raise ValueError("compact catalogue edges must be an array")

    summary = compact.get("summary")
    if not isinstance(summary, dict):
        raise ValueError("global import catalogue lacks summary")

    # Preserve full-root totals under explicit names, then make the common
    # filtered_import_edges fields describe the compact edges array in this file.
    summary["full_scan_filtered_import_edges"] = summary.get("filtered_import_edges")
    summary["full_scan_edges_resolved_in_scanned_root"] = summary.get(
        "edges_resolved_in_scanned_root"
    )
    summary["full_scan_edges_unresolved_in_scanned_root"] = summary.get(
        "edges_unresolved_in_scanned_root"
    )
    summary["filtered_import_edges_before_unresolved_compaction"] = edges_before
    summary["filtered_import_edges"] = len(edges)

    match_records = compact.get("resource_graph_unresolved_import_target_matches")
    if not isinstance(match_records, list):
        raise ValueError("catalogue lacks direct ResourceTable target-match records")
    matches_by_id: dict[str, list[dict[str, Any]]] = {}
    for record in match_records:
        if not isinstance(record, dict):
            raise ValueError("direct ResourceTable target-match record must be an object")
        rid = f"0x{_rid(record.get('resource_id'), 'direct ResourceTable target match'):016X}"
        matches = record.get("matches")
        if not isinstance(matches, list):
            raise ValueError(f"{rid}: direct ResourceTable matches must be an array")
        matches_by_id[rid] = matches

    resolved_edges = sum(
        1 for edge in edges
        if bool(matches_by_id.get(edge["target_resource_id"]))
    )
    unresolved_target_ids_with_edges = {
        edge["target_resource_id"] for edge in edges
    }
    summary["edges_resolved_in_scanned_root"] = resolved_edges
    summary["edges_unresolved_in_scanned_root"] = len(edges) - resolved_edges
    summary["edges_with_multiple_target_candidates"] = sum(
        1 for edge in edges
        if len(matches_by_id.get(edge["target_resource_id"], [])) > 1
    )
    summary["resource_graph_unresolved_targets_with_import_edges"] = len(
        unresolved_target_ids_with_edges
    )
    summary["resource_graph_unresolved_target_edges_before_compaction"] = edges_before
    summary["resource_graph_unresolved_target_edges_after_compaction"] = len(edges)

    compact["compaction"] = {
        "profile": "pc-retail-resource-graph-unresolved-edges-only-v1",
        "target_resource_id_count": len(expected_ids),
        "edges_before": edges_before,
        "edges_after": len(edges),
        "raw_catalogue_preserved": True,
        "edge_projection": [
            "target_resource_id",
            "source_bundle",
            "source_type_id",
        ],
    }

    selected_paths = _choose_source_paths(
        graph,
        compact,
        source_bundle_paths,
    )
    classification = classify_resource_graph_unresolved_imports(
        graph,
        compact,
        source_bundle_paths=selected_paths,
    )
    return compact, classification, selected_paths


def finalize_from_catalogue_path(
    graph: dict[str, Any],
    catalogue_path: Path,
    *,
    source_bundle_paths: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    targets, _metadata = _graph_unresolved_targets(graph)
    compact, edges_before = _read_compacted_catalog_streaming(
        catalogue_path,
        set(targets),
    )
    return _finalize_compact_catalog(
        graph,
        compact,
        edges_before=edges_before,
        source_bundle_paths=source_bundle_paths,
    )



def compact_catalog_to_unresolved_targets(
    graph: dict[str, Any],
    catalog: dict[str, Any],
) -> dict[str, Any]:
    """Return a shallow catalog copy whose edge array contains only 94-target edges."""
    targets, _metadata = _graph_unresolved_targets(graph)
    target_ids = set(targets)
    expected_ids = _validate_catalog_target_coverage(graph, catalog)

    original_edges = catalog.get("edges")
    if not isinstance(original_edges, list):
        raise ValueError("global import catalogue edges must be an array")

    kept_edges = []
    for edge in original_edges:
        projected = _project_edge_for_classifier(edge, target_ids)
        if projected is not None:
            kept_edges.append(projected)

    compact = dict(catalog)
    compact["filters"] = dict(catalog["filters"])
    compact["filters"]["exact_target_resource_ids"] = expected_ids
    compact["edges"] = kept_edges
    compact["summary"] = dict(catalog.get("summary", {}))
    summary = compact["summary"]
    summary["resource_graph_unresolved_target_edges_before_compaction"] = len(original_edges)
    summary["resource_graph_unresolved_target_edges_after_compaction"] = len(kept_edges)
    compact["compaction"] = {
        "profile": "pc-retail-resource-graph-unresolved-edges-only-v1",
        "target_resource_id_count": len(expected_ids),
        "edges_before": len(original_edges),
        "edges_after": len(kept_edges),
        "raw_catalogue_preserved": True,
        "edge_projection": ["target_resource_id", "source_bundle", "source_type_id"],
    }
    return compact


def _choose_source_paths(
    graph: dict[str, Any],
    catalog: dict[str, Any],
    overrides: list[str] | None,
) -> list[str]:
    if overrides:
        if len(overrides) != 2:
            raise ValueError("provide exactly two --source-bundle-path values: HI and LO")
        return overrides

    source_id = graph.get("source_vehicle_id")
    if not isinstance(source_id, int):
        raise ValueError("ResourceGraph report lacks integer source_vehicle_id")
    paths = catalog.get("discovered_bundle_paths")
    if not isinstance(paths, list):
        raise ValueError("global import catalogue lacks discovered_bundle_paths")

    selected: list[str] = []
    diagnostics: list[str] = []
    for suffix in ("HI", "LO"):
        expected = f"VEH_{source_id}_{suffix}.BNDL".casefold()
        all_matches = [
            value for value in paths
            if isinstance(value, str) and PurePosixPath(value.replace("\\", "/")).name.casefold() == expected
        ]
        native_matches = [
            value for value in all_matches
            if "mods" not in {part.casefold() for part in PurePosixPath(value.replace("\\", "/")).parts}
        ]
        if len(native_matches) != 1:
            diagnostics.append(
                f"{suffix} candidates (excluding mods): {native_matches}; all basename matches: {all_matches}"
            )
        else:
            selected.append(native_matches[0])
    if diagnostics:
        raise ValueError(
            "native source pair is not unique. Inspect discovered_bundle_paths and rerun "
            "with two explicit --source-bundle-path arguments. " + " | ".join(diagnostics)
        )
    return selected


def finalize(
    graph: dict[str, Any],
    full_catalog: dict[str, Any],
    *,
    source_bundle_paths: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    compact = compact_catalog_to_unresolved_targets(graph, full_catalog)
    return _finalize_compact_catalog(
        graph,
        compact,
        edges_before=len(full_catalog.get("edges", [])),
        source_bundle_paths=source_bundle_paths,
    )


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as output:
        json.dump(value, output, indent=2, ensure_ascii=False)
        output.write("\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compact and classify exact unresolved ResourceGraph targets from a completed full-root BNDL scan."
    )
    parser.add_argument("--resource-graph-report", required=True, type=Path)
    parser.add_argument("--global-import-report", required=True, type=Path)
    parser.add_argument("--output-catalog", required=True, type=Path)
    parser.add_argument("--output-classification", required=True, type=Path)
    parser.add_argument(
        "--source-bundle-path",
        action="append",
        default=[],
        help="Exact source HI/LO paths relative to the scanned root; repeat exactly twice.",
    )
    args = parser.parse_args()

    try:
        graph = _load_json(args.resource_graph_report)
        compact, classification, source_paths = finalize_from_catalogue_path(
            graph,
            args.global_import_report,
            source_bundle_paths=args.source_bundle_path or None,
        )
        _write_json(args.output_catalog, compact)
        _write_json(args.output_classification, classification)
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2

    scan = compact["summary"]
    result = classification["summary"]
    print(f"Native HI source: {source_paths[0]}")
    print(f"Native LO source: {source_paths[1]}")
    print(
        f"Bundles: {scan['bundle_files_scanned']}/{scan['bundle_files_found']}; "
        f"ResourceTable rows: {scan['resource_table_entries_scanned']}"
    )
    print(
        f"Unresolved target edges retained: "
        f"{compact['compaction']['edges_after']}/"
        f"{compact['compaction']['edges_before']}"
    )
    print(
        f"Exact unresolved ResourceIDs classified: "
        f"{result['unique_unresolved_target_resource_ids']}"
    )
    print(f"Classification counts: {result['classification_counts']}")
    print(f"Compact catalogue: {args.output_catalog.resolve()}")
    print(f"Classification: {args.output_classification.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
