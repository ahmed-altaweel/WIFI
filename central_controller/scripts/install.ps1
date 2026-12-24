# Install Central Controller Python & Frontend dependencies independently
$ControllerRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ControllerRoot

if (-not (Test-Path ".venv")) {
    python -m venv .venv
}

& "$ControllerRoot\.venv\Scripts\python.exe" -m pip install --upgrade pip
& "$ControllerRoot\.venv\Scripts\python.exe" -m pip install -r "$ControllerRoot\backend\requirements.txt"

Set-Location "$ControllerRoot\frontend"
& npm.cmd install

Write-Host "Central Controller installation complete."
