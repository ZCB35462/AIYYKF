# verify-all.ps1 - one command, clean environment, full verification (T31).
#
# Windows counterpart of scripts/verify-all.sh. Same nine steps, same order,
# same honesty rule: a step that cannot run is reported as SKIPPED with a
# reason, never counted as a pass.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts/verify-all.ps1
#   -SkipInstall          reuse the already-installed dependencies
#   -KeepRunning          leave the API running after the script finishes
param(
  [switch]$SkipInstall,
  [switch]$KeepRunning
)

$ErrorActionPreference = "Continue"

# Make the console read and write UTF-8 so Chinese output is not mojibake on
# a CP936/CP437 code page. Best-effort: a host without UTF-8 support keeps
# the previous behaviour instead of failing the script.
try {
  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
  $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {
  Write-Host "[warn] console encoding could not be set to UTF-8; Chinese output may be garbled"
}

$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Var = Join-Path $Root "var"
$Logs = Join-Path $Var "logs"
$ApiPort = if ($env:AIYYKF_API_PORT) { $env:AIYYKF_API_PORT } else { "8765" }
$QdrantPort = if ($env:AIYYKF_QDRANT_PORT) { $env:AIYYKF_QDRANT_PORT } else { "6333" }

New-Item -ItemType Directory -Force -Path $Logs | Out-Null

$script:Failed = 0
$script:Skipped = 0
$script:StepNo = 0
$script:ApiProc = $null
# The smoke question, built from Unicode code points so the file's own
# encoding can never mangle it.
$script:SmokeQuestion = -join (@(0x32, 0x6708, 0x7684, 0x652F, 0x4ED8, 0x6210, 0x529F, 0x91D1, 0x989D, 0x662F, 0x591A, 0x5C11, 0xFF1F) | ForEach-Object { [char]$_ })

function Write-Step($msg) {
  $script:StepNo++
  Write-Host ""
  Write-Host "== Step $($script:StepNo): $msg" -ForegroundColor Cyan
}
function Write-Ok($msg)   { Write-Host "  [OK]    $msg" -ForegroundColor Green }
function Write-Skip($msg) { Write-Host "  [SKIP]  $msg" -ForegroundColor Yellow; $script:Skipped++ }
function Write-Bad($msg)  { Write-Host "  [FAIL]  $msg" -ForegroundColor Red; $script:Failed++ }

# --- pick a python -----------------------------------------------------------
$Py = $null
$candidates = @(
  (Join-Path $Root "..\.venv\Scripts\python.exe"),
  (Join-Path $Root "..\.venv\bin\python")
)
foreach ($c in $candidates) {
  if (Test-Path $c) { $Py = $c; break }
}
if (-not $Py) {
  $cmd = Get-Command python -ErrorAction SilentlyContinue
  if ($cmd) { $Py = $cmd.Source }
}
if (-not $Py) {
  Write-Error "No python interpreter found. Install Python 3.12 and retry."
  exit 2
}
Write-Ok "python: $Py"

# --- 1/2. dependencies --------------------------------------------------------
if (-not $SkipInstall) {
  Write-Step "Install backend dependencies (requirements.lock)"
  & $Py -m pip install --quiet --upgrade pip
  if ($LASTEXITCODE -eq 0) {
    & $Py -m pip install --quiet -r (Join-Path $Backend "requirements.lock")
    if ($LASTEXITCODE -eq 0) { Write-Ok "backend dependencies installed" }
    else { Write-Bad "backend dependency install failed" }
  } else {
    Write-Bad "pip upgrade failed"
  }

  Write-Step "Install frontend dependencies (package-lock.json)"
  $npm = Get-Command npm -ErrorAction SilentlyContinue
  if ($npm) {
    Push-Location $Frontend
    try {
      & npm ci --no-audit --no-fund
      if ($LASTEXITCODE -eq 0) { Write-Ok "frontend dependencies installed" }
      else { Write-Bad "npm ci failed" }
    } finally { Pop-Location }
  } else {
    Write-Skip "npm not found - frontend steps skipped (not a pass)"
  }
} else {
  Write-Step "Install dependencies"
  Write-Skip "-SkipInstall - dependency install skipped (not a pass)"
}

# --- 3. qdrant ----------------------------------------------------------------
Write-Step "Start Qdrant and wait for readiness"
$qdrantUp = $false
if (Get-Command docker -ErrorAction SilentlyContinue) {
  $compose = Join-Path $Root "infra\compose.yaml"
  & docker compose -f $compose up -d qdrant 2>&1 | Out-Null
  for ($i = 1; $i -le 30; $i++) {
    try {
      $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$QdrantPort/readyz" -TimeoutSec 2 -UseBasicParsing
      if ($resp.StatusCode -eq 200) {
        Write-Ok "Qdrant ready after ${i}s"
        $qdrantUp = $true
        break
      }
    } catch { }
    Start-Sleep -Seconds 1
  }
}
if (-not $qdrantUp) {
  try {
    $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$QdrantPort/readyz" -TimeoutSec 2 -UseBasicParsing
    if ($resp.StatusCode -eq 200) { Write-Ok "Qdrant already running"; $qdrantUp = $true }
  } catch { }
}
if (-not $qdrantUp) {
  Write-Skip "Qdrant unavailable - knowledge-side integration checks will skip"
}

# --- 4. dataset ---------------------------------------------------------------
Write-Step "Generate the demo dataset"
$env:AIYYKF_ROOT = $Root
$genCode = @"
import sys
from pathlib import Path
sys.path.insert(0, r'$Backend/src')
from aiyykf.data.fixtures import build_fixture
m = build_fixture('retail-demo-v1', Path(r'$Var'))
print('dataset:', m.database_path)
print('dataset_hash:', m.dataset_hash)
"@
$genFile = Join-Path $Logs "verify-all-gen.py"
Set-Content -Path $genFile -Value $genCode -Encoding UTF8
& $Py $genFile
if ($LASTEXITCODE -eq 0) { Write-Ok "dataset generated under var\retail-demo-v1" }
else { Write-Bad "dataset generation failed" }

# --- 5. backend tests ---------------------------------------------------------
Write-Step "Run the backend test suite"
Push-Location $Backend
try {
  $env:PYTHONPATH = Join-Path $Backend "src"
  & $Py -m pytest -q --tb=short
  if ($LASTEXITCODE -eq 0) { Write-Ok "backend tests passed" }
  else { Write-Bad "backend tests failed" }
} finally { Pop-Location }

# --- 6/7. frontend ------------------------------------------------------------
$npm = Get-Command npm -ErrorAction SilentlyContinue
if ($npm) {
  Write-Step "Run the frontend unit tests"
  Push-Location $Frontend
  try {
    & npm test
    if ($LASTEXITCODE -eq 0) { Write-Ok "frontend tests passed" }
    else { Write-Bad "frontend tests failed" }
  } finally { Pop-Location }

  Write-Step "Build the frontend"
  Push-Location $Frontend
  try {
    & npm run build
    if ($LASTEXITCODE -eq 0) { Write-Ok "frontend build succeeded" }
    else { Write-Bad "frontend build failed" }
  } finally { Pop-Location }
} else {
  Write-Step "Frontend steps"
  Write-Skip "npm not found - frontend tests and build skipped (not a pass)"
}

# --- 8. start the API ---------------------------------------------------------
Write-Step "Start the API and wait for /health/ready"
$apiLog = Join-Path $Logs "verify-all-api.log"
$apiErrLog = Join-Path $Logs "verify-all-api-err.log"
$env:PYTHONPATH = Join-Path $Backend "src"
$env:AIYYKF_ROOT = $Root
$apiArgs = @('-m','uvicorn','aiyykf.main:create_app_factory','--factory','--host','127.0.0.1','--port',$ApiPort)
$script:ApiProc = Start-Process -FilePath $Py -WorkingDirectory $Backend -PassThru -WindowStyle Hidden -ArgumentList $apiArgs -RedirectStandardOutput $apiLog -RedirectStandardError $apiErrLog

$apiReady = $false
for ($i = 1; $i -le 40; $i++) {
  try {
    $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$ApiPort/health/ready" -TimeoutSec 2 -UseBasicParsing
    if ($resp.StatusCode -eq 200) {
      Write-Ok "API ready after ${i}s"
      $apiReady = $true
      break
    }
  } catch { }
  Start-Sleep -Seconds 1
}
if (-not $apiReady) {
  Write-Bad "API did not become ready (see $apiLog)"
  if (Test-Path $apiErrLog) { Get-Content $apiErrLog -Tail 30 }
}

# --- 9. smoke question --------------------------------------------------------
Write-Step "Smoke-test one question through /api/analysis/ask"
if ($apiReady) {
  $smokeOk = $false
  $session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
  # ops_east is the account that holds the run_analysis capability;
  # permission_admin manages identities but cannot run the analysis.
  $attempts = @(
    @{ u = "ops_east"; p = "demo-ops-east" },
    @{ u = "ops_west"; p = "demo-ops-west" }
  )
  foreach ($a in $attempts) {
    try {
      $login = Invoke-RestMethod -Uri "http://127.0.0.1:$ApiPort/api/auth/login" -Method Post -WebSession $session -ContentType "application/json" -Body (@{ username = $a.u; password = $a.p } | ConvertTo-Json)
      $csrf = $login.csrf_token
      if (-not $csrf) { continue }
      # Build the JSON body in memory and encode it as UTF-8 bytes:
      # ConvertTo-Json alone writes the body with the console encoding, which
      # mangles the Chinese question on a non-UTF-8 console.
      $bodyJson = @{ question = $script:SmokeQuestion } | ConvertTo-Json -Compress
      $bodyBytes = [System.Text.Encoding]::UTF8.GetBytes($bodyJson)
      $resp = Invoke-RestMethod -Uri "http://127.0.0.1:$ApiPort/api/analysis/ask" -Method Post -WebSession $session -ContentType "application/json; charset=utf-8" -Headers @{ "X-CSRF-Token" = $csrf } -Body $bodyBytes
      if ($resp.answer) {
        Write-Ok "smoke question answered"
        # Collapse whitespace without a regex, so no backslash can be lost.
        $flat = ($resp.answer -split "[\s]+" | Where-Object { $_ -ne "" }) -join " "
        # Write the preview to a UTF-8 file and read it back, so the console
        # shows the Chinese text instead of mojibake on a non-UTF-8 code page.
        $previewFile = Join-Path $Logs "verify-all-smoke-preview.txt"
        Set-Content -Path $previewFile -Value $flat -Encoding UTF8
        $preview = (Get-Content $previewFile -Raw -Encoding UTF8).Trim()
        Write-Host ("  " + $preview.Substring(0, [Math]::Min(240, $preview.Length)))
        $smokeOk = $true
        break
      }
    } catch { }
  }
  if (-not $smokeOk) { Write-Bad "smoke question did not return an answer" }
} else {
  Write-Skip "API not ready - smoke question skipped (not a pass)"
}

# --- summary ------------------------------------------------------------------
Write-Host ""
Write-Host "== Summary" -ForegroundColor Cyan
Write-Host "  failed steps : $($script:Failed)"
Write-Host "  skipped steps: $($script:Skipped)"
if ($script:ApiProc -and -not $KeepRunning) {
  try { Stop-Process -Id $script:ApiProc.Id -Force -ErrorAction SilentlyContinue } catch { }
  Write-Ok "API stopped"
}
if ($script:Failed -eq 0) {
  Write-Host "  VERIFY-ALL OK" -ForegroundColor Green
  exit 0
}
Write-Host "  VERIFY-ALL FAILED" -ForegroundColor Red
exit 1