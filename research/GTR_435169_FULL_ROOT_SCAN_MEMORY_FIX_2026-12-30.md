# GT-R 435169 full-root scanner memory correction — 2026-12-30

## Observed failure

The user's Windows Python 3.11 run reached catalogue serialization and failed with:

`MemoryError` at `json.dumps(catalog, indent=2, ensure_ascii=False)` in
`research/inspect_bndl_import_graph.py`.

This was a scanner memory-lifetime problem, not a bad game path, corrupt BNDL, or missing Python dependency.

## Root cause

The original full-root path retained every parsed ResourceTable row for every BNDL in
`bundle_records[*].resources`, and also built a global `target_index` containing every
resource ID in the installed game. The final `json.dumps` then allocated a second,
serialized copy of the complete result before writing it.

For the GT-R ResourceGraph task, only the exact ResourceGraph target IDs need direct
ResourceTable presence indexing. The scanner can preserve the complete bundle path
inventory and full row count without retaining every resource record in RAM.

## Fix merged to main

Repository: `treizederfer-web/NFS13-addon-maker`

- Scanner change commit: `c11555269ab3ad5a9f7f91aea2ff26ff15ac43bf`
- Test change commit / current main at verification: `eb94c1b744f16ea1f81ead51d0b66fb34d1e161c`
- Scanner blob: `e1cf0e16a4fab7dc7cd50e985d454da23e206f65`
- Regression-test blob: `b77ff11a6dcc8ddfca22d0c05c215a73e317bf96`
- CI run: `52705272554` — `Python tests` completed successfully.

### Implementation

1. In exact-target-only mode (ResourceGraph exact targets, with no low32 identity
   report filter and no source-type filter), the direct-presence index retains only
   IDs in the requested exact target set.
2. The first pass inventories each BNDL and records only path/endian/compression
   metadata. It builds direct ResourceTable matches for the exact target IDs while
   preserving the total number of ResourceTable rows scanned.
3. The second pass reopens one BNDL at a time to inspect import tables. Per-bundle
   ResourceTable dictionaries are no longer retained across the full installed root.
4. Existing broad low32 report and source-type modes retain their historical full
   target index, preserving their previous matching semantics.
5. The JSON writer now uses `json.dump(..., file_handle)` instead of constructing a
   second full-size JSON string with `json.dumps(...)`.

The regression test now places ResourceGraph target resources in a different BNDL
from the importing owner and verifies cross-bundle exact-target resolution. All
ResourceTable rows still contribute to `resource_table_entries_scanned`.

## User resumption steps

The user's local clone is:

`D:\EA\Tools\NFS13-Addon-Maker-v0.2.0a3\nfs13-addon-maker`

After the CI success above, run:

```powershell
$root = "D:\EA\Tools\NFS13-Addon-Maker-v0.2.0a3\nfs13-addon-maker"
git -C "$root" pull origin main

.scan_gtr_435169_installed_bndl_root.ps1 `
  -AddonMakerRoot "$root" `
  -GameRoot "D:\EA\Need for Speed(TM) Most Wanted"
```

The script itself remains in the extracted scan-kit directory. Its two JSON outputs
remain under the default `gtr-435169-installed-scan` directory beside that script.
If the run stops only because the source HI/LO basenames are duplicated, use the
`discovered_bundle_paths` inventory and rerun with exact `-SourceHiPath` and
`-SourceLoPath` relative to the game root.

## Validation boundary

The GitHub CI confirms the Python unit tests, including the new cross-BNDL regression.
The new scanner has **not yet** been executed against the user's complete installed
PC game root after this correction. No ownership classification for the 94 GT-R
unresolved ResourceIDs is available until the two full-root JSON outputs are produced
and checked. The scanner remains read-only and does not modify BNDL files.
