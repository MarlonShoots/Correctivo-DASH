param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("Daily", "Weekly")]
    [string]$ReviewKind
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonPath = Join-Path $projectRoot ".venv-rfc\Scripts\python.exe"
$scriptPath = Join-Path $projectRoot "sync_sap_damage.py"
if (-not (Test-Path $pythonPath)) { throw "No se encontró .venv-rfc para revisar Breakdown SAP." }
if (-not (Test-Path $scriptPath)) { throw "No se encontró la sincronización de averías SAP." }

$today = Get-Date
$lookback = 4
if ($ReviewKind -eq "Weekly") { $lookback = 29 }
$startDate = $today.AddDays(-$lookback).ToString("yyyy-MM-dd")
$endDate = $today.ToString("yyyy-MM-dd")
$logsDirectory = Join-Path $projectRoot "logs"
New-Item -ItemType Directory -Path $logsDirectory -Force | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$logPrefix = "review_breakdown_${ReviewKind}_$timestamp"
& $pythonPath $scriptPath --from-date $startDate --to-date $endDate --operational-review --limit 5000 --max-seconds 3600 1> (Join-Path $logsDirectory "$logPrefix.stdout.log") 2> (Join-Path $logsDirectory "$logPrefix.stderr.log")
exit $LASTEXITCODE
