# Instala a telemetria no Windows como tarefa agendada (inicia no logon). Rode de qualquer pasta.
param([string]$AgentId = "pc-principal")
$ErrorActionPreference = "Stop"
$dir = $PSScriptRoot
$venv = Join-Path $dir ".venv"
$py = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $py)) {
  if (Get-Command py -ErrorAction SilentlyContinue) { py -3 -m venv $venv } else { python -m venv $venv }
}
& $py -m pip install -q -r (Join-Path $dir "requirements-telemetry.txt")
if ($LASTEXITCODE -ne 0) { throw "pip falhou" }

$envFile = Join-Path $dir ".env"
$sec = Read-Host "CC_AGENT_KEY de $AgentId (Enter = manter o .env atual)" -AsSecureString
$key = (New-Object System.Net.NetworkCredential("", $sec)).Password.Trim()
if ($key) {
  [IO.File]::WriteAllLines($envFile, [string[]]@("CC_HUB_URL=https://command-center-hub.onrender.com", "CC_AGENT_ID=$AgentId", "CC_AGENT_KEY=$key"))
  icacls $envFile /inheritance:r /grant:r "$($env:USERNAME):F" | Out-Null
} elseif (-not (Test-Path $envFile)) { throw "Sem .env e sem chave" }

$name = "CommandCenter-Telemetria"
Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
$action = New-ScheduledTaskAction -Execute (Join-Path $venv "Scripts\pythonw.exe") -Argument "-m telemetry" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $set -Force | Out-Null
Start-ScheduledTask -TaskName $name
Write-Host "Tarefa '$name' iniciada. Log: $dir\telemetry.log"
