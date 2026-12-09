$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonPath = Join-Path $projectRoot ".venv-rfc\Scripts\python.exe"
$scriptPath = Join-Path $projectRoot "sync_pm_sources.py"
if (-not (Test-Path $pythonPath)) { throw "No se encontró .venv-rfc para sincronizar PM." }

$logsDirectory = Join-Path $projectRoot "logs"
New-Item -ItemType Directory -Path $logsDirectory -Force | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
& $pythonPath $scriptPath 1> (Join-Path $logsDirectory "sync_pm_$timestamp.stdout.log") 2> (Join-Path $logsDirectory "sync_pm_$timestamp.stderr.log")
exit $LASTEXITCODE