# acceptance-smoke.ps1 - T18 acceptance smoke (ASCII-safe for Windows PowerShell 5.1).
# Required: backend pytest. Optional: env probe / model probe / frontend build.
# Any failure exits non-zero. Skipped != pass. Real-model trajectories and human UI
# acceptance are NOT covered here and must not be counted as pass.
param(
  [switch]$WithEnvironmentProbe,
  [switch]$WithModelProbe,
  [switch]$WithFrontendBuild
)
$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$VenvPy = "D:\Program Files\AI\AIYYKF\demos\.venv\Scripts\python.exe"
$Failed = $false

Write-Host "== AIYYKF acceptance-smoke =="

if (-not (Test-Path $VenvPy)) {
  Write-Host "FAIL: venv python not found at $VenvPy"
  exit 1
}

function Invoke-Step {
  param([string]$Name, [scriptblock]$Body)
  Write-Host ""
  Write-Host "-- $Name --"
  & $Body
}

# --- required: deterministic pytest ---
Invoke-Step "pytest (required)" {
  Push-Location $Backend
  try {
    $out = (& cmd /c "`"$VenvPy`" -m pytest tests/ -q --tb=line 2>&1" | Out-String)
    $pytestExit = $LASTEXITCODE
    Write-Host $out
    if ($pytestExit -ne 0) {
      Write-Host "FAIL: pytest exit $pytestExit"
      $script:Failed = $true
    }
    if ($out -match '(\d+) passed') {
      Write-Host "deterministic tests: $($Matches[1]) passed"
    }
    if ($out -match '(\d+) skipped') {
      Write-Host "skipped (NOT pass): $($Matches[1])"
    }
    if ($out -match '(\d+) failed') {
      Write-Host "FAIL: $($Matches[1]) failed"
      $script:Failed = $true
    }
  } finally {
    Pop-Location
  }
}

# --- optional: environment probes (writes reports/environment.json) ---
if ($WithEnvironmentProbe) {
  Invoke-Step "probe-environment (optional)" {
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "probe-environment.ps1")
    if ($LASTEXITCODE -ne 0) {
      Write-Host "FAIL: probe-environment exit $LASTEXITCODE"
      $script:Failed = $true
    } else {
      Write-Host "OK: environment probes recorded"
    }
  }
}

# --- optional: real model roundtrip (requires demos/aiyykf/.env) ---
if ($WithModelProbe) {
  Invoke-Step "probe-model (optional, real model)" {
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "probe-model.ps1")
    if ($LASTEXITCODE -ne 0) {
      Write-Host "FAIL: probe-model exit $LASTEXITCODE"
      $script:Failed = $true
    } else {
      Write-Host "OK: model probe finished (check output for stub vs openai-compatible)"
    }
  }
}

# --- optional: frontend build ---
if ($WithFrontendBuild) {
  Invoke-Step "frontend build (optional)" {
    if (-not (Test-Path (Join-Path $Frontend "package.json"))) {
      Write-Host "FAIL: frontend/package.json missing"
      $script:Failed = $true
      return
    }
    Push-Location $Frontend
    try {
      & cmd /c "npm run build 2>&1"
      if ($LASTEXITCODE -ne 0) {
        Write-Host "FAIL: npm run build exit $LASTEXITCODE"
        $script:Failed = $true
      } else {
        Write-Host "OK: vite build"
      }
    } finally {
      Pop-Location
    }
  }
}

Write-Host ""
Write-Host "NOT COVERED by this script (do not count as pass):"
Write-Host "  - real model trajectories (scripts/probe-trajectories.ps1)"
Write-Host "  - human UI acceptance (reports/manual-ui.md) / screenshots"
Write-Host "  - frontend E2E (npx playwright test) - separate, see reports/acceptance-matrix.md"
Write-Host "  - production embedding quality (hash-v1 is non-production)"

if ($Failed) {
  Write-Host "RESULT: FAIL"
  exit 1
}
Write-Host "RESULT: OK"
exit 0