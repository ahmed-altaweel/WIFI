# Start Central Controller FastAPI Backend
$ControllerRoot = Split-Path -Parent $PSScriptRoot
Set-Location "$ControllerRoot\backend"

$PythonExe = if (Test-Path "$ControllerRoot\.venv\Scripts\python.exe") {
    "$ControllerRoot\.venv\Scripts\python.exe"
} else {
    "python"
}

$env:VTW_DATA_DIR = Join-Path $ControllerRoot "data"
$env:VTW_STORAGE_ROOT = Join-Path $ControllerRoot "data\recordings"
$env:VTW_ALLOWED_STORAGE_ROOTS = Join-Path $ControllerRoot "data\recordings"
$env:VTW_UPLOAD_STAGING_DIR = Join-Path $ControllerRoot "data\staging"
$env:VTW_MQTT_CREDENTIALS_FILE = Join-Path $ControllerRoot "data\mqtt_credentials.json"
$env:VTW_LOG_FILE = Join-Path $ControllerRoot "logs\controller.log"

& $PythonExe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
