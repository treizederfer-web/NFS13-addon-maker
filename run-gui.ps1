$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $root ".venv\Scripts\python.exe"
if (!(Test-Path $python)) {
    throw "Addon Maker is not initialized yet. Run .\install.ps1 first."
}
$oldPythonPath = $env:PYTHONPATH
try {
    if ([string]::IsNullOrWhiteSpace($oldPythonPath)) {
        $env:PYTHONPATH = Join-Path $root "src"
    }
    else {
        $env:PYTHONPATH = (Join-Path $root "src") + [IO.Path]::PathSeparator + $oldPythonPath
    }
    & $python -m nfs13_addon_maker.gui @args
    exit $LASTEXITCODE
}
finally {
    $env:PYTHONPATH = $oldPythonPath
}
