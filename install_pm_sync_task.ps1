$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$taskScript = Join-Path $projectRoot "run_pm_sync_task.ps1"
if (-not (Test-Path $taskScript)) { throw "No se encontró el lanzador de sincronización PM." }

$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument ('-NoProfile -ExecutionPolicy Bypass -File "{0}"' -f $taskScript) -WorkingDirectory $projectRoot
$triggers = @(
    New-ScheduledTaskTrigger -Daily -At "07:00"
    New-ScheduledTaskTrigger -Daily -At "16:00"
)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive
Register-ScheduledTask -TaskName "Correctivo HF - PM SAP" -Action $action -Trigger $triggers -Settings $settings -Principal $principal -Force | Out-Null
Write-Output "Tarea instalada: Correctivo HF - PM SAP, todos los días a las 07:00 y 16:00."