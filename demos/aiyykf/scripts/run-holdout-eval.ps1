# run-holdout-eval.ps1 — holdout real-eval runner (hash-gated, no plaintext)
# Usage:
#   .\run-holdout-eval.ps1                  # real profile if API key present
#   .\run-holdout-eval.ps1 -DryRun          # stub profile, no model call
#   .\run-holdout-eval.ps1 -Limit 2         # smoke: first 2 cases
#   .\run-holdout-eval.ps1 -Cases holdout-001,holdout-002
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$EnvFile = Join-Path $Root ".env"
$Python = "D:\Program Files\AI\AIYYKF\demos\.venv\Scripts\python.exe"

# load .env
if (Test-Path $EnvFile) {
  Get-Content $EnvFile | ForEach-Object {
    if ($_ -match '^\s*([A-Z0-9_]+)=(.*)$') {
      [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], "Process")
    }
  }
}

$env:PYTHONPATH = Join-Path $Backend "src"

$args = @()
if ($DryRun) { $args += "--dry-run" }
if ($Profile) { $args += @("--profile", $Profile) }
if ($Limit) { $args += @("--limit", "$Limit") }
if ($Cases) { $args += @("--cases") + $Cases.Split(",") }
if ($Output) { $args += @("--output", $Output) }

Push-Location $Root
try {
  & $Python (Join-Path $PSScriptRoot "run_holdout_eval.py") @args
} finally {
  Pop-Location
}
