$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonPath = Join-Path $projectRoot ".venv\Scripts\python.exe"
$appScript = Join-Path $projectRoot "app.py"

if (-not (Test-Path $pythonPath)) {
    throw "No se encontró el intérprete virtual en $pythonPath. Cree el entorno .venv antes de instalar la tarea."
}

if (-not (Test-Path $appScript)) {
    throw "No se encontró la aplicación en $appScript."
}

$taskAction = New-ScheduledTaskAction -Execute $pythonPath -Argument ('"{0}"' -f $appScript) -WorkingDirectory $projectRoot
$taskTrigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$taskPrincipal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive
$taskSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName "Correctivo HF - Dashboard" -Action $taskAction -Trigger $taskTrigger -Principal $taskPrincipal -Settings $taskSettings -Force | Out-Null

Write-Output "Tarea instalada: Correctivo HF - Dashboard"
Write-Output "El dashboard iniciará automáticamente al iniciar sesión en Windows."