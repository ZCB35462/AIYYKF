# probe-trajectories.ps1 — T23: record REAL ModelGateway tool trajectories
# (growth vs decline counterfactuals). Reads demos/aiyykf/.env; if the key is
# missing the probe marks scenarios not_run (never fakes a pass).
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$EnvFile = Join-Path $Root ".env"
$Py = "D:\Program Files\AI\AIYYKF\demos\.venv\Scripts\python.exe"

if (Test-Path $EnvFile) {
  Get-Content $EnvFile | ForEach-Object {
    if ($_ -match '^\s*([A-Z0-9_]+)=(.*)$') {
      [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], "Process")
    }
  }
} else {
  Write-Host "WARN: $EnvFile not found — probe will mark scenarios not_run"
}

$env:PYTHONPATH = Join-Path $Backend "src"
Push-Location $Root
try {
  & $Py (Join-Path $PSScriptRoot "probe_trajectories.py")
  $code = $LASTEXITCODE
  if ($code -ne 0) {
    Write-Host "probe_trajectories.py exited with $code"
    exit $code
  }
} finally {
  Pop-Location
}
