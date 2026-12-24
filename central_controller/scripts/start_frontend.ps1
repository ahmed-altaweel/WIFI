# Start Central Controller Web Frontend accessible across the LAN
$ControllerRoot = Split-Path -Parent $PSScriptRoot
Set-Location "$ControllerRoot\frontend"
& npm.cmd run dev -- --host 0.0.0.0 --port 5173
