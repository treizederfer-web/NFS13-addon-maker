# GT-R 435169 — installed PC BNDL root scan result (2026-12-30)

## Scan execution

The user executed the installed-root scanner on Windows after updating the local
Addon Maker clone to commit `5afa19a`.

Game root:
`D:\EA\Need for Speed(TM) Most Wanted`

Scanner input ResourceGraph:
`gtr-435169-resource-graph-v3.json`

The scanner completed the full root scan and wrote:
`gtr-435169-global-unresolved-import-catalog-v1.json`

Observed console metrics:

- BNDL files scanned: **2,068 / 2,068**
- ResourceTable rows: **374,185**
- Import-bearing resources inspected: **268,153**
- Filtered import edges: **167,892**
- Those filtered edges resolved in the scanned BNDL root: **167,892**
- Unresolved among those filtered edges: **0**
- Exact ResourceGraph ResourceIDs (the wider graph node + unresolved-target set): **335**

Important distinction: 335 is the complete ResourceGraph ID set printed by the scanner. The
specific unresolved import target set to classify remains **94 distinct full ResourceIDs**.
The 167,892 edges include imports to all 335 graph IDs, not just the 94 unresolved targets.

The scanner emitted no bundle/resource error message and reported 2,068/2,068 scanned. The
full catalogue is therefore present and the scan itself completed; no BNDL was modified.

## PowerShell post-scan failure

The bundled PowerShell driver then failed at line 75:

`Get-Content -Raw | ConvertFrom-Json`

with `OutOfMemoryException`. This was a post-scan parsing failure in Windows PowerShell,
not a BNDL scanner failure. Do **not** rescan the 2,068 BNDLs to recover this result.

## Finalization fix

A Python finalizer was added:

`research/finalize_resource_graph_unresolved_imports.py`

It loads the existing full catalogue in Python, selects only edges whose exact full
ResourceID belongs to the 94 unresolved ResourceGraph target IDs, validates the exact
target set and full path inventory, selects the exact native HI/LO source pair (excluding
paths containing `mods`), then runs the existing classifier.

The large raw catalogue is kept unchanged. The finalizer writes a separate compact
catalogue and the classification JSON.

Repository state at verification:
- Addon Maker `main`: `31c29dffe39002ae7960fb815c3ecf1b8dd75615`
- Finalizer file blob: `f5e5760c19d4e4f18806b5bd37561198a17257d8`
- Updated PowerShell driver blob: `d7f221088630210a3e092a35dd76c0bf780d59e0`
- Finalizer/compaction regression test blob: `129c04bb2b5849c4f69cf985b3565a6da04df30e`
- Python tests CI run `52710018131`: **success**
- Updated PowerShell driver CI run `52709986218`: **success**

## Resume without rescanning

The user's local Addon Maker clone is:
`D:\EA\Tools\NFS13-Addon-Maker-v0.2.0a3\nfs13-addon-maker`

First update it to latest main:

```powershell
$root = "D:\EA\Tools\NFS13-Addon-Maker-v0.2.0a3\nfs13-addon-maker"
git -C "$root" pull origin main
```

Then run the finalizer directly against the already-written raw catalogue. Substitute no
other paths; these paths reflect the user's extraction/output location:

```powershell
$kit = "D:\EA\mw2012-research\addon_cars\GTR-435169-Full-PC-BNDL-Scan-Kit\gtr_435169_full_root_scan_kit"
$out = Join-Path $kit "gtr-435169-installed-scan"

py -3.11 "$root\research\finalize_resource_graph_unresolved_imports.py" `
  --resource-graph-report (Join-Path $kit "gtr-435169-resource-graph-v3.json") `
  --global-import-report (Join-Path $out "gtr-435169-global-unresolved-import-catalog-v1.json") `
  --output-catalog (Join-Path $out "gtr-435169-global-unresolved-import-catalog-unresolved-only-v1.json") `
  --output-classification (Join-Path $out "gtr-435169-unresolved-import-classification-v1.json")
```

The finalizer auto-selects unique native HI/LO paths outside `mods`. If it reports duplicate
candidates, rerun with two `--source-bundle-path` arguments using the exact paths it reports.

Expected output:
- Raw full catalogue remains unchanged:
  `gtr-435169-global-unresolved-import-catalog-v1.json`
- Compact 94-target-edge catalogue:
  `gtr-435169-global-unresolved-import-catalog-unresolved-only-v1.json`
- Final classification:
  `gtr-435169-unresolved-import-classification-v1.json`

## Current evidence boundary

The full 2,068-BNDL scan is complete. However, the 94-target final classification has not
yet been generated or reviewed. Do not assign game-shared/package-owned/mods-only/missing
ownership classes until the finalizer produces both compact catalogue and classification
outputs and their contents are checked.


## Follow-up — 9 GB raw catalogue and streaming finalizer (2026-12-30)

The user reports the raw file is approximately 9 GB. This is the full verbose scanner
catalogue and contains 167,892 filtered edge objects, with repeated graph / identity /
match provenance data on each edge. It is expected to be large for this un-compacted
scan output. Keep it; do not delete, move, or regenerate it before classification.

A normal full-file json.loads/json.load is not viable for the user's memory limits.
The finalizer now reads the top-level JSON incrementally and decodes one edge object at
a time. For each of the 94 exact unresolved full ResourceIDs, it retains only the three
fields used by the classifier:
- target_resource_id
- source_bundle
- source_type_id

All verbose edge provenance remains intact in the original 9 GB file. The compact
catalogue and final classification are much smaller. Direct ResourceTable target-match
records and complete discovered_bundle_paths remain preserved for ownership and source
path checks.

Finalizer streaming implementation:
- latest main commit: e2de6f23d23feb976e2c96a8ec3ec642019c2eff
- finalizer blob: a1923ec0c83212e2534b35ba297fa80745acc0ea
- streaming compaction test blob: 76b289561f5de29a48dc429f024feaf26728e5da
- CI run 52710461109: success (140 tests including streaming fixture).

Resume after updating local clone to latest main. Do not rerun the BNDL scanner:
```powershell
$root = "D:\EA\Tools\NFS13-Addon-Maker-v0.2.0a3\nfs13-addon-maker"
git -C "$root" pull origin main
$kit = "D:\EA\mw2012-research\addon_cars\GTR-435169-Full-PC-BNDL-Scan-Kit\gtr_435169_full_root_scan_kit"
$out = Join-Path $kit "gtr-435169-installed-scan"

py -3.11 "$root\research\finalize_resource_graph_unresolved_imports.py" `
  --resource-graph-report (Join-Path $kit "gtr-435169-resource-graph-v3.json") `
  --global-import-report (Join-Path $out "gtr-435169-global-unresolved-import-catalog-v1.json") `
  --output-catalog (Join-Path $out "gtr-435169-global-unresolved-import-catalog-unresolved-only-v1.json") `
  --output-classification (Join-Path $out "gtr-435169-unresolved-import-classification-v1.json")
```

The finalizer streams the raw catalogue and does not create another copy of the full
file. It auto-selects unique native HI/LO source paths outside mods. If it reports
ambiguous native candidates, pass two explicit --source-bundle-path arguments using
the exact relative paths printed in the error.

The full PC root scan is complete; the 94-target ownership classification remains
pending until the two compact outputs above are generated and reviewed.


## GT-R 435169 target payload results — 2026-12-30

The published first-level target inspection is documented in
`dumps-and-other-files/contexte/GTR_435169_TARGET_PAYLOAD_RESULTS_2026-12-30.md`.
It inspected 94 target IDs / 239 ResourceTable copies / 18 BNDLs, hashing 326
nonempty chunks (30,432,354 stored bytes; 48,147,440 uncompressed bytes) and reading
1,528 outgoing imports.

Among 70 duplicated targets, 44 have identical payload/import copies and 26 differ:
13 Shader IDs differ between the three global SHADERS bundles, 7 BearEffect IDs differ
between base GLOBALEFFECTS and e3 graphics mod, 4 Wave IDs differ between global
stream 0 and vehicle-mod stream 2 copies, and 2 Texture IDs differ between base
VEHICLETEX and Skyline V38 mod copies. This makes ResourceManager mount/precedence
analysis essential before selecting a canonical copy.

Those 1,528 outgoing imports introduce **286 new exact ResourceIDs**, with no overlap
with the first 94, and 454 unique source-ID -> destination-ID pairs after deduplicating
copies. The next tool is `research/inspect_resource_id_closure_layer.py`, which
locates the 286 IDs in installed BNDL ResourceTables and inspects only matched resource
copies; it carries a visited-ID set to avoid cycles. Latest Addon Maker main:
`bc640b2971e1c213bf2528697439015a02fc1836`; CI runs 52715394051,
52715461241, 52715617258, 52715650294 all succeeded. The user's first closure-layer
run has not yet been performed.
