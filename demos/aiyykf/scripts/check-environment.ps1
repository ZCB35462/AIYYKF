# check-environment.ps1 — verify toolchain before T01 start
$ErrorActionPreference = "Stop"
Write-Host "== AIYYKF environment check =="

$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) { Write-Error "python not found"; exit 1 }
$pyVer = & python --version
Write-Host "Python: $pyVer"

$node = Get-Command node -ErrorAction SilentlyContinue
if ($node) { Write-Host "Node: $(node --version)" } else { Write-Host "Node: MISSING (frontend build will fail)" }

$docker = Get-Command docker -ErrorAction SilentlyContinue
if ($docker) {
  try {
    $dv = docker version --format '{{.Server.Version}}' 2>$null
    Write-Host "Docker Server: $dv"
  } catch { Write-Host "Docker: client present, server unavailable" }
} else {
  Write-Host "Docker: MISSING (Qdrant compose unavailable)"
}

$disk = Get-PSDrive -Name (Get-Location).Drive.Name
Write-Host "Free MB: $([math]::Round($disk.Free/1MB,1))"
Write-Host "OK"
