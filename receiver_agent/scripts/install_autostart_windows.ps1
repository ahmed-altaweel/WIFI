# Register Windows Scheduled Task for automatic Receiver Agent startup at system boot
param(
    [string]$TaskName = "VisionThroughWiFi-ReceiverAgent",
    [string]$ConfigPath = "$PSScriptRoot\..\agent_config.json"
)
$AgentRoot = Split-Path -Parent $PSScriptRoot
$PythonExe = if (Test-Path "$AgentRoot\.venv\Scripts\python.exe") {
    "$AgentRoot\.venv\Scripts\python.exe"
} else {
    (Get-Command python).Source
}

$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument "`"$AgentRoot\main.py`" --config `"$ConfigPath`"" -WorkingDirectory $AgentRoot
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Days 365)
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -RunLevel Highest -Force
Write-Host "Registered startup task '$TaskName' for $AgentRoot."
