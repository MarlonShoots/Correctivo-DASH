$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonPath = Join-Path $projectRoot ".venv\Scripts\python.exe"
$scriptPath = Join-Path $projectRoot "sync_aps_ranges.py"
$logsDirectory = Join-Path $projectRoot "logs"
New-Item -ItemType Directory -Path $logsDirectory -Force | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
& $pythonPath $scriptPath 1> (Join-Path $logsDirectory "sync_aps_ranges_$timestamp.stdout.log") 2> (Join-Path $logsDirectory "sync_aps_ranges_$timestamp.stderr.log")
exit $LASTEXITCODE
