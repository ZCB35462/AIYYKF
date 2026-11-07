# probe-model.ps1 — after filling demos/aiyykf/.env, verify text model roundtrip
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$EnvFile = Join-Path $Root ".env"

if (Test-Path $EnvFile) {
  Get-Content $EnvFile | ForEach-Object {
    if ($_ -match '^\s*([A-Z0-9_]+)=(.*)$') {
      [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], "Process")
    }
  }
}

$env:PYTHONPATH = Join-Path $Backend "src"
Push-Location $Backend
try {
  & "D:\Program Files\AI\AIYYKF\demos\.venv\Scripts\python.exe" -c @"
from aiyykf.agents.model_gateway import ModelGateway
from aiyykf.core.probes import run_all_probes
from aiyykf.core.runtime_config import RuntimeConfigStore, resolve_model_settings
import json, os, time
from pathlib import Path

# admin runtime config (app_state.sqlite) wins over env
_root = Path(r'$Root')
_store = None
_dbp = _root / 'var' / 'app_state.sqlite'
if _dbp.exists():
    try:
        _store = RuntimeConfigStore(db_path=_dbp)
    except Exception:
        _store = None
try:
    _settings = resolve_model_settings(_store)
finally:
    if _store is not None:
        _store.close()

gw = ModelGateway(**_settings.as_gateway_kwargs())
print('provider_mode:', 'stub' if gw.is_stub else 'openai-compatible')
print('model:', gw.model)
print('base_url:', gw.base_url or '(default openai)')
print('sources:', _settings.sources)

if gw.is_stub:
    print('RESULT: stub — configure in admin UI (or .env: AIYYKF_MODEL_API_KEY / NAME / BASE_URL)')
else:
    reply = gw.respond([{'role':'user','content':'ping'}])
    print('RESULT:', 'ok' if reply.ok else 'failed')
    print('model_echo:', reply.model)
    print('usage:', reply.usage)
    if reply.error:
        print('error:', reply.error)
    else:
        print('content:', (reply.content or '')[:120])

results = run_all_probes(
    model_api_key=_settings.api_key or None,
    model_name=_settings.model or None,
    business_db_ready=True,
)
print('model_config_probe:', results['model_config'].ok, results['model_config'].detail)
"@
} finally {
  Pop-Location
}
