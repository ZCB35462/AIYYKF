# stop-demo.ps1 — kill AIYYKF demo processes
$ErrorActionPreference = "SilentlyContinue"
Get-CimInstance Win32_Process | ForEach-Object {
  $cl = $_.CommandLine
  if ($cl -and ($cl -match "create_app_factory" -or $cl -match "npm run dev" -or $cl -match "vite")) {
    Stop-Process -Id $_.ProcessId -Force
  }
}
Write-Host "[OK] AIYYKF demo stopped."
