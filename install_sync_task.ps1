$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonPath = Join-Path $projectRoot ".venv-rfc\Scripts\python.exe"
$legacyPythonPath = Join-Path $projectRoot ".venv\Scripts\python.exe"
$syncTaskScript = Join-Path $projectRoot "run_rfc_sync_task.ps1"
$pmSyncTaskScript = Join-Path $projectRoot "run_pm_sync_task.ps1"
$hyperdriveScript = Join-Path $projectRoot "sync_hyperdrive.py"
$sapAuthorScript = Join-Path $projectRoot "sync_sap_authors.py"

if (-not (Test-Path $pythonPath)) {
    $pythonPath = $legacyPythonPath
}
if (-not (Test-Path $pythonPath)) {
    throw "No se encontró un intérprete virtual para instalar las tareas."
}
if (-not (Test-Path $syncTaskScript)) {
    throw "No se encontró el lanzador de sincronización RFC."
}
if (-not (Test-Path $pmSyncTaskScript)) {
    throw "No se encontró el lanzador de sincronización PM."
}
if (-not (Test-Path $legacyPythonPath) -or -not (Test-Path $sapAuthorScript)) {
    throw "No se encontró el intérprete o sincronizador de autores SAP."
}

$taskAction = New-ScheduledTaskAction -Execute "powershell.exe" -Argument ('-NoProfile -ExecutionPolicy Bypass -File "{0}"' -f $syncTaskScript) -WorkingDirectory $projectRoot
$hourlyTriggers = 0..23 | ForEach-Object {
    New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.AddHours($_))
}
$preCloseTriggers = @("06:50", "14:40", "22:20") | ForEach-Object {
    New-ScheduledTaskTrigger -Daily -At $_
}
$taskTriggers = $hourlyTriggers + $preCloseTriggers
$taskSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$taskPrincipal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive
Register-ScheduledTask -TaskName "Correctivo HF - Sincronizacion" -Action $taskAction -Trigger $taskTriggers -Settings $taskSettings -Principal $taskPrincipal -Force | Out-Null

$pmTaskAction = New-ScheduledTaskAction -Execute "powershell.exe" -Argument ('-NoProfile -ExecutionPolicy Bypass -File "{0}"' -f $pmSyncTaskScript) -WorkingDirectory $projectRoot
$pmTaskTrigger = New-ScheduledTaskTrigger -Daily -At "07:30"
Register-ScheduledTask -TaskName "Correctivo HF - PM" -Action $pmTaskAction -Trigger $pmTaskTrigger -Settings $taskSettings -Principal $taskPrincipal -Force | Out-Null

$hyperdriveAction = New-ScheduledTaskAction -Execute $pythonPath -Argument ('"{0}"' -f $hyperdriveScript) -WorkingDirectory $projectRoot
$hyperdriveTrigger = New-ScheduledTaskTrigger -Daily -At "06:40"
Register-ScheduledTask -TaskName "Correctivo HF - Hiperdrive" -Action $hyperdriveAction -Trigger $hyperdriveTrigger -Settings $taskSettings -Principal $taskPrincipal -Force | Out-Null

$authorAction = New-ScheduledTaskAction -Execute $legacyPythonPath -Argument ('"{0}"' -f $sapAuthorScript) -WorkingDirectory $projectRoot
$authorTrigger = New-ScheduledTaskTrigger -Daily -DaysInterval 30 -At "08:40"
Register-ScheduledTask -TaskName "Correctivo HF - Autores SAP" -Action $authorAction -Trigger $authorTrigger -Settings $taskSettings -Principal $taskPrincipal -Force | Out-Null

Write-Output "Tareas instaladas: Sincronizacion cada hora, PM diario a las 07:30, refuerzo SAP y APS a las 06:50, 14:40 y 22:20, Hiperdrive diario a las 06:40 y autores SAP cada 30 días."