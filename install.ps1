$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venv = Join-Path $root ".venv"
$python = Join-Path $venv "Scripts\python.exe"

if (Test-Path $python) {
    & $python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
    if ($LASTEXITCODE -ne 0) { throw "The local virtual environment is older than Python 3.10. Remove .venv and rerun install.ps1." }
    Write-Host "Existing Addon Maker virtual environment is ready." -ForegroundColor Green
    return
}

$created = $false
$pyLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($pyLauncher) {
    & py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
    if ($LASTEXITCODE -eq 0) {
        & py -3 -m venv $venv
        $created = ($LASTEXITCODE -eq 0)
    }
}

if (!$created) {
    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if (!$pythonCommand) {
        throw "Python 3.10+ was not found. Install Python from https://www.python.org/downloads/windows/."
    }
    & python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
    if ($LASTEXITCODE -ne 0) { throw "Python 3.10+ is required." }
    & python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create the virtual environment." }
}

if (!(Test-Path $python)) { throw "Virtual environment creation did not produce $python" }
Write-Host "NFS13 Addon Maker environment created." -ForegroundColor Green
Write-Host "No external Python packages are required."
Write-Host "Try: .\run.ps1 --help or .\run-gui.ps1"
