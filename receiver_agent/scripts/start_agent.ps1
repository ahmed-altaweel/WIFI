# Start standalone Receiver Agent on Windows
param(
    [string]$ConfigPath = "$PSScriptRoot\..\agent_config.json"
)
$AgentRoot = Split-Path -Parent $PSScriptRoot
Set-Location $AgentRoot

$PythonExe = if (Test-Path "$AgentRoot\.venv\Scripts\python.exe") {
    "$AgentRoot\.venv\Scripts\python.exe"
} else {
    "python"
}

& $PythonExe "$AgentRoot\main.py" --config $ConfigPath
