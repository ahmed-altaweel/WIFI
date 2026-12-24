# Start Central Controller built-in authenticated MQTT Broker
$ControllerRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ControllerRoot

$PythonExe = if (Test-Path "$ControllerRoot\.venv\Scripts\python.exe") {
    "$ControllerRoot\.venv\Scripts\python.exe"
} else {
    "python"
}

$env:VTW_MQTT_HOST = if ($env:VTW_MQTT_HOST) { $env:VTW_MQTT_HOST } else { "0.0.0.0" }
$env:VTW_MQTT_PORT = if ($env:VTW_MQTT_PORT) { $env:VTW_MQTT_PORT } else { "1883" }
$env:VTW_MQTT_CREDENTIALS_FILE = if ($env:VTW_MQTT_CREDENTIALS_FILE) {
    $env:VTW_MQTT_CREDENTIALS_FILE
} else {
    Join-Path $ControllerRoot "data\mqtt_credentials.json"
}

& $PythonExe "$ControllerRoot\mqtt_broker\broker.py"
