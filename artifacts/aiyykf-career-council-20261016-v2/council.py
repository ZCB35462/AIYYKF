"""Discussion-only harness. Never edits project plans or business code."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent.parent
OLD = PROJECT / 'artifacts' / 'aiyykf-mimo-brainstorm-20261016'
spec = importlib.util.spec_from_file_location('previous_council', OLD / 'council.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
base.ROOT = ROOT

def load_runtime():
    runtime = ROOT / 'runtime'
    if runtime.resolve().parent != ROOT.resolve():
        raise RuntimeError('Unexpected runtime path')
    return runtime

base.load_runtime = load_runtime

def save(name, value):
    (ROOT / name).write_text(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')

def hashes():
    files = list((PROJECT / '求职材料').glob('*')) + list((PROJECT / 'demos').rglob('*'))
    return {str(p.relative_to(PROJECT)): base.digest(p) for p in files if p.is_file()}

def init():
    if (ROOT / 'source-hashes.json').exists() and json.loads((ROOT / 'source-hashes.json').read_text(encoding='utf-8')) != hashes():
        raise RuntimeError('Sources changed since initial snapshot')
    save('source-hashes.json', hashes())
    (ROOT / 'inputs').mkdir(exist_ok=True)
    for name in base.NAMES:
        shutil.copyfile(PROJECT / '求职材料' / name, ROOT / 'inputs' / name)
    runtime = load_runtime()
    (runtime / 'workspace').mkdir(parents=True, exist_ok=True)
    save('runtime-location.json', {'runtime': str(runtime)})
    original = base.original_configuration()
    save('local-model-selection.json', {'cli_version': subprocess.check_output([base.MIMO, '--version'], text=True).strip(), 'original_default_model': original.get('model'), 'selected_model': base.MODEL, 'provider_present': base.PROVIDER in original.get('provider', {})})
    base.inspect()

def actual_metadata(runtime, session, label):
    proc = subprocess.run([base.MIMO, 'export', session, '--pure'], cwd=runtime / 'workspace', env=base.child_environment(runtime), capture_output=True, encoding='utf-8', errors='replace', timeout=60)
    if proc.returncode:
        raise RuntimeError('Metadata export failed')
    data = json.loads(proc.stdout)
    assistants = [{k: m['info'].get(k) for k in ('id', 'providerID', 'modelID', 'finish', 'tokens')} for m in data.get('messages', []) if m.get('info', {}).get('role') == 'assistant']
    if not assistants or any(a['providerID'] != base.PROVIDER or a['modelID'] != 'mimo-v2.6-pro' for a in assistants):
        raise RuntimeError('Actual provider/model mismatch')
    user_messages = [{'id': m['info'].get('id'), 'files': [p.get('filename') or p.get('source', {}).get('path') for p in m.get('parts', []) if p.get('type') == 'file']} for m in data.get('messages', []) if m.get('info', {}).get('role') == 'user']
    save(label + '-model-metadata.json', {'session_id': session, 'connection_verified': True, 'assistant_messages': assistants, 'user_attachments': user_messages})

def run(label):
    if label not in ('probe', 'round1', 'round2', 'round3', 'round4'):
        raise ValueError('Unauthorized round')
    if (ROOT / (label + '-attempt.json')).exists():
        raise RuntimeError('No automatic duplicate requests')
    if label != 'probe' and not (ROOT / 'probe-model-metadata.json').exists():
        raise RuntimeError('Verify live connection before discussion')
    runtime = base.load_runtime()
    config, key = base.runtime_config(base.original_configuration())
    config_path = runtime / 'config' / 'mimocode.json'
    config_path.parent.mkdir(exist_ok=True)
    config_path.write_text(json.dumps(config, ensure_ascii=False), encoding='utf-8')
    prompt = (ROOT / (label + '-prompt.txt')).read_text(encoding='utf-8')
    args = [base.MIMO, 'run', prompt, '--model', base.MODEL, '--agent', base.AGENT, '--format', 'json', '--pure', '--dir', str(runtime / 'workspace'), '--title', 'AIYYKF career-grounded read-only council']
    attachments = []
    if label == 'round1':
        attachments = [ROOT / 'inputs' / name for name in base.NAMES]
    if label == 'round2':
        attachments = [OLD / name for name in ['00-protocol.md', 'codex-round1.md', 'mimo-round1.md', 'codex-round2.md', 'mimo-round2.md', 'codex-round3.md', 'mimo-round3.md', '最终建议与分歧记录.md']]
    for attachment in attachments:
        args.extend(['--file', str(attachment)])
    if label in ('round2', 'round3', 'round4'):
        args.extend(['--session', json.loads((ROOT / 'session.json').read_text())['session_id']])
    save(label + '-attempt.json', {'label': label, 'attachments': [{'name': p.name, 'sha256': base.digest(p)} for p in attachments], 'started_epoch': time.time()})
    started = time.monotonic()
    try:
        proc = subprocess.run(args, cwd=runtime / 'workspace', env=base.child_environment(runtime), capture_output=True, encoding='utf-8', errors='replace', timeout=300)
        stdout = base.clean(proc.stdout, key)
        save(label + '.jsonl', stdout)
        save(label + '-stderr.txt', base.clean(proc.stderr, key))
        events = []
        for line in stdout.splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        if any(e.get('type') not in ('step_start', 'step_finish', 'text') for e in events):
            raise RuntimeError('Unexpected event; inspect redacted evidence')
        text = '\n\n'.join(e['part']['text'] for e in events if e.get('type') == 'text')
        save('mimo-' + label + '.md', text)
        sessions = {e['sessionID'] for e in events if e.get('sessionID')}
        if proc.returncode or not text or len(sessions) != 1:
            raise RuntimeError('No successful text response; no retry')
        session = next(iter(sessions))
        actual_metadata(runtime, session, label)
        if label != 'probe':
            save('session.json', {'session_id': session})
        summary = {'label': label, 'elapsed_seconds': round(time.monotonic() - started, 2), 'answer_chars': len(text), 'actual_model': base.MODEL, 'event_types': sorted({e['type'] for e in events}), 'session_id': session}
        save(label + '-meta.json', summary)
        print(json.dumps(summary, ensure_ascii=False))
    finally:
        if config_path.exists():
            config_path.unlink()

def verify():
    before = json.loads((ROOT / 'source-hashes.json').read_text(encoding='utf-8'))
    after = hashes()
    changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    result = {'source_files_unchanged': not changed, 'changed': changed, 'tracked_source_files': len(before), 'discussion_rounds': len(list(ROOT.glob('round*-meta.json'))), 'total_request_attempts_including_probe': len(list(ROOT.glob('*-attempt.json'))), 'temporary_credential_removed': not (base.load_runtime() / 'config' / 'mimocode.json').exists()}
    save('project-verification.json', result)
    if changed or result['total_request_attempts_including_probe'] > 5:
        raise RuntimeError('Verification failed')
    print(json.dumps(result, ensure_ascii=False))

if __name__ == '__main__':
    action = argparse.ArgumentParser()
    action.add_argument('action', choices=['init', 'probe', 'round1', 'round2', 'round3', 'round4', 'verify'])
    value = action.parse_args().action
    if value in ('init', 'verify'):
        globals()[value]()
    else:
        run(value)
