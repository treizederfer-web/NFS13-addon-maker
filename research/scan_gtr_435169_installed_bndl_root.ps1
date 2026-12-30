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
$finalizer = Join-Path $AddonMakerRoot 'research\finalize_resource_graph_unresolved_imports.py'
$pythonSource = Join-Path $AddonMakerRoot 'src'
if (-not (Test-Path -LiteralPath $scanner -PathType Leaf)) {
    throw "BNDL scanner was not found: $scanner"
}
if (-not (Test-Path -LiteralPath $finalizer -PathType Leaf)) {
    throw "ResourceGraph finalizer was not found: $finalizer"
}
if (-not (Test-Path -LiteralPath $pythonSource -PathType Container)) {
    throw "Addon Maker Python source directory was not found: $pythonSource"
}

New-Item -ItemType Directory -Force -Path $OutputDirectory | Out-Null
$catalogPath = Join-Path $OutputDirectory 'gtr-435169-global-unresolved-import-catalog-v1.json'
$compactCatalogPath = Join-Path $OutputDirectory 'gtr-435169-global-unresolved-import-catalog-unresolved-only-v1.json'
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

# Finalize in Python. PowerShell's ConvertFrom-Json expands the full 100k-edge
# catalogue into high-overhead .NET objects and can exhaust memory on Windows.
# Keep the raw catalogue intact and write a compact 94-target catalogue beside it.
$finalizerArguments = @(
    '--resource-graph-report', $GraphReport,
    '--global-import-report', $catalogPath,
    '--output-catalog', $compactCatalogPath,
    '--output-classification', $classificationPath
)
if (-not [string]::IsNullOrWhiteSpace($SourceHiPath)) {
    $finalizerArguments += @('--source-bundle-path', $SourceHiPath)
}
if (-not [string]::IsNullOrWhiteSpace($SourceLoPath)) {
    $finalizerArguments += @('--source-bundle-path', $SourceLoPath)
}
Invoke-PythonTool -ScriptPath $finalizer -Arguments $finalizerArguments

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
$catalogHash = (Get-FileHash -LiteralPath $catalogPath -Algorithm SHA256).Hash.ToLowerInvariant()
$compactCatalogHash = (Get-FileHash -LiteralPath $compactCatalogPath -Algorithm SHA256).Hash.ToLowerInvariant()
$classHash = (Get-FileHash -LiteralPath $classificationPath -Algorithm SHA256).Hash.ToLowerInvariant()
Write-Host ''
Write-Host '=== Scan complete ==='
Write-Host "Full catalogue: $catalogPath"
Write-Host "Full catalogue SHA-256: $catalogHash"
Write-Host "Compact catalogue: $compactCatalogPath"
Write-Host "Compact catalogue SHA-256: $compactCatalogHash"
Write-Host "Classification: $classificationPath"
Write-Host "Classification SHA-256: $classHash"
Write-Host 'Read-only scan only: no BNDL files were modified.'
