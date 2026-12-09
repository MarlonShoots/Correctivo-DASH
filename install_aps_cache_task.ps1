$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonPath = Join-Path $projectRoot ".venv\Scripts\python.exe"
$syncScript = Join-Path $projectRoot "run_aps_cache_task.ps1"
if (-not (Test-Path $pythonPath) -or -not (Test-Path $syncScript)) {
    throw "No se encontró el intérprete o sincronizador de rangos APS."
}

$action = New-ScheduledTaskAction -Execute (Join-Path $PSHOME "powershell.exe") -Argument ('-NoProfile -ExecutionPolicy Bypass -File "{0}"' -f $syncScript) -WorkingDirectory $projectRoot
$trigger = New-ScheduledTaskTrigger -Daily -At "08:00"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive
Register-ScheduledTask -TaskName "Correctivo HF - Rangos APS" -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Write-Output "Rangos APS: sincronización diaria a las 08:00."
