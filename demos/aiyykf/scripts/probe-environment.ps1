# probe-environment.ps1 — record Docker/Qdrant/model probe results
$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Out = Join-Path $Root "reports\environment.json"

$env:PYTHONPATH = Join-Path $Backend "src"
Push-Location $Backend
try {
  & "D:\Program Files\AI\AIYYKF\demos\.venv\Scripts\python.exe" -c @"
from aiyykf.core.probes import run_all_probes
import json, os, time
from pathlib import Path

results = run_all_probes(
    qdrant_host=os.environ.get('AIYYKF_QDRANT_HOST','127.0.0.1'),
    qdrant_port=int(os.environ.get('AIYYKF_QDRANT_PORT','6333')),
    model_api_key=os.environ.get('AIYYKF_MODEL_API_KEY'),
    model_name=os.environ.get('AIYYKF_MODEL_NAME'),
    business_db_ready=Path('var/app_state.sqlite').exists(),
)
payload = {
  'recorded_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
  'task': 'T01-env-probes',
  'probes': {
    name: {'ok': r.ok, 'detail': r.detail, 'data': r.data}
    for name, r in results.items()
  },
}
path = Path(r'$Out')
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(payload, ensure_ascii=False, indent=2))
"@
} finally {
  Pop-Location
}
