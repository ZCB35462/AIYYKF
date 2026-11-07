# verify-core.ps1 — deterministic core smoke only (T17).
# Real model / Server / human checks are listed as NOT COVERED here and must
# not be counted as pass. Skipped tests are reported separately from passes.
$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$VenvPy = "D:\Program Files\AI\AIYYKF\demos\.venv\Scripts\python.exe"

Write-Host "== AIYYKF verify-core =="

if (-not (Test-Path $VenvPy)) {
  Write-Host "FAIL: venv python not found at $VenvPy"
  exit 1
}

Push-Location $Backend
try {
  # merge stderr so pytest warnings do not look like a native-command error
  $out = (& cmd /c "`"$VenvPy`" -m pytest tests/ -q --tb=line 2>&1" | Out-String)
  $pytestExit = $LASTEXITCODE
  Write-Host $out
  if ($pytestExit -ne 0) {
    Write-Host "FAIL: pytest exit $pytestExit"
    exit 1
  }
  if ($out -match '(\d+) passed') {
    Write-Host "deterministic tests: $($Matches[1]) passed"
  }
  if ($out -match '(\d+) skipped') {
    Write-Host "skipped (NOT pass): $($Matches[1])"
  }
  if ($out -match '(\d+) failed') {
    Write-Host "FAIL: $($Matches[1]) failed"
    exit 1
  }
} finally {
  Pop-Location
}

Write-Host ""
Write-Host "NOT COVERED by this script (do not count as pass):"
Write-Host "  - real model runs (scripts/probe-model.ps1 / run-agent-eval)"
Write-Host "  - Qdrant/Server roundtrips"
Write-Host "  - frontend build / E2E / manual UI acceptance"
Write-Host "  - holdout suite with real invoke_fn"
Write-Host "OK (deterministic core only)"
