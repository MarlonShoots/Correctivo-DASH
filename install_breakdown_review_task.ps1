$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$taskScript = Join-Path $projectRoot "run_breakdown_review_task.ps1"
if (-not (Test-Path $taskScript)) { throw "No se encontró el lanzador de revisión Breakdown SAP." }

$dailyName = "Correctivo HF - Revision Breakdown SAP"
$weeklyName = "Correctivo HF - Revision Breakdown SAP semanal"
foreach ($name in @($dailyName, $weeklyName)) {
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
        throw "Ya existe la tarea '$name'; no se modificó ninguna tarea."
    }
}
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$dailyAction = New-ScheduledTaskAction -Execute "powershell.exe" -Argument ('-NoProfile -ExecutionPolicy Bypass -File "{0}" -ReviewKind Daily' -f $taskScript) -WorkingDirectory $projectRoot
$weeklyAction = New-ScheduledTaskAction -Execute "powershell.exe" -Argument ('-NoProfile -ExecutionPolicy Bypass -File "{0}" -ReviewKind Weekly' -f $taskScript) -WorkingDirectory $projectRoot
$dailyTriggers = @(New-ScheduledTaskTrigger -Daily -At "07:10"; New-ScheduledTaskTrigger -Daily -At "16:10")
$weeklyTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At "03:10"
Register-ScheduledTask -TaskName $dailyName -Action $dailyAction -Trigger $dailyTriggers -Principal $principal -Settings $settings | Out-Null
Register-ScheduledTask -TaskName $weeklyName -Action $weeklyAction -Trigger $weeklyTrigger -Principal $principal -Settings $settings | Out-Null
Write-Output "Revisión Breakdown SAP instalada: diaria 07:10 y 16:10; semanal lunes 03:10."
