# start-local.ps1 — bind 127.0.0.1 only; fail clearly on port conflict
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Port = if ($env:AIYYKF_API_PORT) { $env:AIYYKF_API_PORT } else { "8765" }

Write-Host "Starting AIYYKF API on 127.0.0.1:$Port"
$listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listener) {
  Write-Error "Port $Port already in use (PID $($listener.OwningProcess)). Not killing unknown process."
  exit 1
}

$env:PYTHONPATH = Join-Path $Backend "src"
Push-Location $Backend
try {
  python -m uvicorn aiyykf.main:create_app_factory --factory --host 127.0.0.1 --port $Port
} finally {
  Pop-Location
}
