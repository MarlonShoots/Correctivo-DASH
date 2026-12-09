$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonPath = Join-Path $projectRoot ".venv-rfc\Scripts\python.exe"
if (-not (Test-Path $pythonPath)) {
    throw "No se encontró .venv-rfc; se cancela la sincronización para no exportar órdenes sin Work SAP confirmado."
}

$logsDirectory = Join-Path $projectRoot "logs"
New-Item -ItemType Directory -Path $logsDirectory -Force | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$stdoutLog = Join-Path $logsDirectory "sync_rfc_$timestamp.stdout.log"
$stderrLog = Join-Path $logsDirectory "sync_rfc_$timestamp.stderr.log"

& $pythonPath (Join-Path $projectRoot "sync_sources.py") 1> $stdoutLog 2> $stderrLog
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
$today = Get-Date
$monthStart = $today.ToString("yyyy-MM-01")
$todayText = $today.ToString("yyyy-MM-dd")
& $pythonPath (Join-Path $projectRoot "sync_sap_damage.py") --from-date $monthStart --to-date $todayText --max-seconds 120 1>> $stdoutLog 2>> $stderrLog
exit $LASTEXITCODE