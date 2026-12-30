[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$AddonMakerRoot,

    [string]$GameRoot = 'D:\EA\Need for Speed(TM) Most Wanted',

    [string]$GraphReport = (Join-Path $PSScriptRoot 'gtr-435169-resource-graph-v3.json'),

    [string]$OutputDirectory = (Join-Path $PSScriptRoot 'gtr-435169-installed-scan'),

    [string]$PythonLauncher = 'py',

    [string]$SourceHiPath,

    [string]$SourceLoPath
)

$ErrorActionPreference = 'Stop'

function Invoke-PythonTool {
    param(
        [Parameter(Mandatory = $true)][string]$ScriptPath,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )

    & $PythonLauncher -3.11 $ScriptPath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Python command failed with exit code ${LASTEXITCODE}: $ScriptPath"
    }
}

if (-not (Test-Path -LiteralPath $GameRoot -PathType Container)) {
    throw "Game root does not exist: $GameRoot"
}
if (-not (Test-Path -LiteralPath $GraphReport -PathType Leaf)) {
    throw "ResourceGraph v3 JSON was not found: $GraphReport"
}

$scanner = Join-Path $AddonMakerRoot 'research\inspect_bndl_import_graph.py'
$classifier = Join-Path $AddonMakerRoot 'research\classify_resource_graph_unresolved_imports.py'
$pythonSource = Join-Path $AddonMakerRoot 'src'
if (-not (Test-Path -LiteralPath $scanner -PathType Leaf)) {
    throw "BNDL scanner was not found: $scanner"
}
if (-not (Test-Path -LiteralPath $classifier -PathType Leaf)) {
    throw "ResourceGraph classifier was not found: $classifier"
}
if (-not (Test-Path -LiteralPath $pythonSource -PathType Container)) {
    throw "Addon Maker Python source directory was not found: $pythonSource"
}

New-Item -ItemType Directory -Force -Path $OutputDirectory | Out-Null
$catalogPath = Join-Path $OutputDirectory 'gtr-435169-global-unresolved-import-catalog-v1.json'
$classificationPath = Join-Path $OutputDirectory 'gtr-435169-unresolved-import-classification-v1.json'

$oldPythonPath = $env:PYTHONPATH
if ([string]::IsNullOrWhiteSpace($oldPythonPath)) {
    $env:PYTHONPATH = $pythonSource
}
else {
    $env:PYTHONPATH = "$pythonSource;$oldPythonPath"
}

Write-Host '=== Scan complete installed PC BNDL root ==='
Write-Host "Game root: $GameRoot"
Write-Host "ResourceGraph: $GraphReport"
Invoke-PythonTool -ScriptPath $scanner -Arguments @(
    '--bndl-root', $GameRoot,
    '--resource-graph-report', $GraphReport,
    '--output', $catalogPath
)

$catalog = Get-Content -LiteralPath $catalogPath -Raw | ConvertFrom-Json
$summary = $catalog.summary
if ($summary.bundle_files_found -ne $summary.bundle_files_scanned) {
    throw "Incomplete BNDL scan: scanned $($summary.bundle_files_scanned) / found $($summary.bundle_files_found)."
}
if ($summary.bundle_files_skipped_non_pc -ne 0) {
    throw "The root contains $($summary.bundle_files_skipped_non_pc) non-PC bundles; scan a PC-only BNDL root."
}
if ($summary.bundle_or_resource_errors -ne 0) {
    throw "The BNDL scan contains $($summary.bundle_or_resource_errors) read/parse errors. Inspect the catalog errors array."
}
if ($catalog.filters.resource_graph_unresolved_import_target_ids -ne 94) {
    throw "Expected 94 exact unresolved GT-R target IDs; scanner recorded $($catalog.filters.resource_graph_unresolved_import_target_ids)."
}
if (@($catalog.discovered_bundle_paths).Count -ne $summary.bundle_files_found) {
    throw 'The catalogue does not contain a complete discovered_bundle_paths inventory.'
}

$pathLookup = @{}
foreach ($relativePath in @($catalog.discovered_bundle_paths)) {
    $key = ([string]$relativePath).Replace('\', '/').ToLowerInvariant()
    if ($pathLookup.ContainsKey($key)) {
        throw "Duplicate relative BNDL path after case normalization: $relativePath"
    }
    $pathLookup[$key] = [string]$relativePath
}

$hasSourceHi = -not [string]::IsNullOrWhiteSpace($SourceHiPath)
$hasSourceLo = -not [string]::IsNullOrWhiteSpace($SourceLoPath)
if ($hasSourceHi -ne $hasSourceLo) {
    throw 'Provide both -SourceHiPath and -SourceLoPath, or neither.'
}

if ([string]::IsNullOrWhiteSpace($SourceHiPath)) {
    $hiMatches = @($catalog.discovered_bundle_paths | Where-Object {
        [System.IO.Path]::GetFileName(([string]$_).Replace('/', '\')) -ieq 'VEH_435169_HI.BNDL'
    })
    $loMatches = @($catalog.discovered_bundle_paths | Where-Object {
        [System.IO.Path]::GetFileName(([string]$_).Replace('/', '\')) -ieq 'VEH_435169_LO.BNDL'
    })

    if ($hiMatches.Count -ne 1 -or $loMatches.Count -ne 1) {
        Write-Host 'Candidate HI paths:'
        $hiMatches | ForEach-Object { Write-Host "  $_" }
        Write-Host 'Candidate LO paths:'
        $loMatches | ForEach-Object { Write-Host "  $_" }
        throw 'The native source pair is not unique by basename. Re-run with -SourceHiPath and -SourceLoPath set to the exact native paths from discovered_bundle_paths.'
    }

    $SourceHiPath = [string]$hiMatches[0]
    $SourceLoPath = [string]$loMatches[0]
}

foreach ($sourcePath in @($SourceHiPath, $SourceLoPath)) {
    $normalized = $sourcePath.Replace('\', '/').ToLowerInvariant()
    if (-not $pathLookup.ContainsKey($normalized)) {
        throw "Source BNDL path is not present in the scanned root: $sourcePath"
    }
    if (($sourcePath -split '[/\\]') -contains 'mods') {
        throw "A source pair path must identify the native game bundle, not a mods copy: $sourcePath"
    }
}
$sourceHiLeaf = [System.IO.Path]::GetFileName($SourceHiPath.Replace('/', '\'))
$sourceLoLeaf = [System.IO.Path]::GetFileName($SourceLoPath.Replace('/', '\'))
if ($sourceHiLeaf -ine 'VEH_435169_HI.BNDL' -or $sourceLoLeaf -ine 'VEH_435169_LO.BNDL') {
    throw 'Source paths must point to VEH_435169_HI.BNDL and VEH_435169_LO.BNDL respectively.'
}
if ($SourceHiPath -eq $SourceLoPath) {
    throw 'HI and LO source paths must be different files.'
}

Write-Host "Native HI source: $SourceHiPath"
Write-Host "Native LO source: $SourceLoPath"
Write-Host '=== Classify exact unresolved ResourceGraph targets ==='
Invoke-PythonTool -ScriptPath $classifier -Arguments @(
    '--resource-graph-report', $GraphReport,
    '--global-import-report', $catalogPath,
    '--source-bundle-path', $SourceHiPath,
    '--source-bundle-path', $SourceLoPath,
    '--output', $classificationPath
)

$classification = Get-Content -LiteralPath $classificationPath -Raw | ConvertFrom-Json
if ($classification.summary.unique_unresolved_target_resource_ids -ne 94) {
    throw "Expected 94 classified targets; got $($classification.summary.unique_unresolved_target_resource_ids)."
}

$catalogHash = (Get-FileHash -LiteralPath $catalogPath -Algorithm SHA256).Hash.ToLowerInvariant()
$classHash = (Get-FileHash -LiteralPath $classificationPath -Algorithm SHA256).Hash.ToLowerInvariant()
Write-Host ''
Write-Host '=== Scan complete ==='
Write-Host "Bundles: $($summary.bundle_files_scanned) / $($summary.bundle_files_found)"
Write-Host "ResourceTable rows: $($summary.resource_table_entries_scanned)"
Write-Host "Exact target IDs: $($catalog.filters.resource_graph_unresolved_import_target_ids)"
Write-Host "Target ResourceTable hits: $($summary.resource_graph_unresolved_targets_found_in_resource_tables) / 94"
Write-Host "Classification counts: $($classification.summary.classification_counts | ConvertTo-Json -Compress)"
Write-Host "Catalogue: $catalogPath"
Write-Host "Catalogue SHA-256: $catalogHash"
Write-Host "Classification: $classificationPath"
Write-Host "Classification SHA-256: $classHash"
Write-Host 'Read-only scan only: no BNDL files were modified.'
