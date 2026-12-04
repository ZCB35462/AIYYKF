# Compatibility entry: target only the deployed stack, never other projects.
$ErrorActionPreference = "Stop"
python (Join-Path $PSScriptRoot "scripts\serving_control.py") stop
exit $LASTEXITCODE
