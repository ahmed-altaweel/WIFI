# Build standalone Windows executable (ReceiverAgent.exe) using PyInstaller
$ErrorActionPreference = "Stop"

$AgentRoot = Split-Path -Parent $PSScriptRoot
$RepoRoot = Split-Path -Parent $AgentRoot
Set-Location $AgentRoot

$PythonExe = if (Test-Path "$AgentRoot\.venv\Scripts\python.exe") {
    "$AgentRoot\.venv\Scripts\python.exe"
} elseif (Test-Path "$RepoRoot\.venv\Scripts\python.exe") {
    "$RepoRoot\.venv\Scripts\python.exe"
} else {
    "python"
}

Write-Host "Using Python: $PythonExe"
& $PythonExe -m pip show pyinstaller *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing PyInstaller..."
    & $PythonExe -m pip install pyinstaller
}

& $PythonExe -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name ReceiverAgent `
    --paths "$AgentRoot" `
    --hidden-import pywifi `
    --hidden-import pywifi._wifiutil_win `
    --hidden-import comtypes `
    --hidden-import comtypes.stream `
    --hidden-import paho.mqtt.client `
    --hidden-import ntplib `
    --hidden-import psutil `
    --hidden-import httpx `
    --hidden-import dotenv `
    --distpath "$AgentRoot\dist" `
    --workpath "$AgentRoot\build" `
    --specpath "$AgentRoot\build" `
    "$AgentRoot\main.py"

$ExePath = Join-Path "$AgentRoot\dist" "ReceiverAgent.exe"
if (-not (Test-Path $ExePath)) {
    throw "Build failed: $ExePath was not created."
}

Write-Host ""
Write-Host "Build succeeded!"
Write-Host "Executable ready at: $ExePath"
Write-Host "Copy ReceiverAgent.exe to the receiver computer and double-click it to enter settings and run."
