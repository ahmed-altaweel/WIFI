# Install Receiver Agent dependencies independently on Windows
$AgentRoot = Split-Path -Parent $PSScriptRoot
Set-Location $AgentRoot

if (-not (Test-Path ".venv")) {
    python -m venv .venv
}

& "$AgentRoot\.venv\Scripts\python.exe" -m pip install --upgrade pip
& "$AgentRoot\.venv\Scripts\python.exe" -m pip install -r "$AgentRoot\requirements.txt"

Write-Host "Receiver Agent installation complete. Copy agent_config.example.json to agent_config.json and configure credentials."
