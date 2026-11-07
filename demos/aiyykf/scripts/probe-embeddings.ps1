# probe-embeddings.ps1 — ping the embedding API if configured; record embed section in reports/environment.json
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$EnvFile = Join-Path $Root ".env"
$Out = Join-Path $Root "reports\environment.json"

if (Test-Path $EnvFile) {
  Get-Content $EnvFile | ForEach-Object {
    if ($_ -match '^\s*([A-Z0-9_]+)=(.+)$') {
      # Non-empty .env values win; empty keys must not wipe pre-set env config.
      [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], "Process")
    }
  }
}

$env:PYTHONPATH = Join-Path $Backend "src"
Push-Location $Backend
try {
  & "D:\Program Files\AI\AIYYKF\demos\.venv\Scripts\python.exe" -c @"
from aiyykf.knowledge.embeddings import get_embedding_provider, HASH_V1_NOTE
from aiyykf.core.runtime_config import RuntimeConfigStore, resolve_embedding_settings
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
    _settings = resolve_embedding_settings(_store)
finally:
    if _store is not None:
        _store.close()

provider = get_embedding_provider(settings=_settings)
entry = {
    'profile_id': provider.profile_id,
    'production_quality': provider.production_quality,
    'model': getattr(provider, 'model', None),
    'base_url': getattr(provider, 'base_url', None),
    'api_key_set': bool(_settings.api_key),
    'sources': _settings.sources,
}

if provider.profile_id == 'hash-v1':
    entry['ping'] = 'skipped'
    entry['detail'] = HASH_V1_NOTE
    entry['ok'] = True  # local fallback is deterministic; not an API claim
else:
    try:
        vecs = provider.embed(['embedding probe ping'])
        entry['ping'] = 'ok'
        entry['dim'] = len(vecs[0]) if vecs else 0
        entry['ok'] = bool(vecs) and len(vecs[0]) > 0
        entry['detail'] = 'embed 1 text dim=' + str(entry['dim'])
    except Exception as exc:
        entry['ping'] = 'failed'
        entry['ok'] = False
        entry['detail'] = f'{type(exc).__name__}: {exc}'

payload = {
    'recorded_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
    'embed': entry,
}

path = Path(r'$Out')
path.parent.mkdir(parents=True, exist_ok=True)
if path.exists():
    try:
        existing = json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        existing = {}
else:
    existing = {}
existing['embed'] = entry
existing['embed_recorded_at'] = payload['recorded_at']
path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(entry, ensure_ascii=False, indent=2))
print('RESULT:', 'ok' if entry['ok'] else 'failed')
"@
} finally {
  Pop-Location
}
