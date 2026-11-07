"""Five fresh, text-only MiMo discussion rounds; no product changes."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent.parent
PREVIOUS = PROJECT / 'artifacts' / 'aiyykf-career-council-20261016-v2'
spec = importlib.util.spec_from_file_location('previous_harness', PREVIOUS / 'council.py')
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)
prior.ROOT = ROOT
prior.base.ROOT = ROOT
base = prior.base
save = prior.save

def run(number):
    if number not in range(1, 6):
        raise ValueError('Exactly five rounds are authorized')
    label = f'round{number}'
    if (ROOT / f'{label}-attempt.json').exists():
        raise RuntimeError('Round already attempted; no automatic duplicate')
    if not (ROOT / 'preflight.json').exists():
        raise RuntimeError('Local preflight missing')
    if number > 1 and not (ROOT / f'round{number-1}-model-metadata.json').exists():
        raise RuntimeError('Prior round not verified')
    runtime = prior.load_runtime()
    config, key = base.runtime_config(base.original_configuration())
    path = runtime / 'config' / 'mimocode.json'
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(config, ensure_ascii=False), encoding='utf-8')
    prompt = (ROOT / f'{label}-prompt.txt').read_text(encoding='utf-8')
    args = [base.MIMO, 'run', prompt, '--model', base.MODEL, '--agent', base.AGENT, '--format', 'json', '--pure', '--dir', str(runtime / 'workspace'), '--title', 'AIYYKF direction decision five-round council']
    attachments = []
    if number == 1:
        attachments = [ROOT / 'inputs' / n for n in base.NAMES]
    elif number == 2:
        attachments = [PREVIOUS / n for n in ['codex-round1.md', 'mimo-round1.md', 'codex-round2.md', 'mimo-round2.md', 'codex-round3.md', 'mimo-round3.md', '最终建议与分歧记录.md']]
        attachments.append(PROJECT / 'artifacts' / 'aiyykf-mimo-brainstorm-20261016' / '最终建议与分歧记录.md')
    for attachment in attachments:
        args.extend(['--file', str(attachment)])
    if number > 1:
        args.extend(['--session', json.loads((ROOT / 'session.json').read_text(encoding='utf-8'))['session_id']])
    save(f'{label}-attempt.json', {'round': number, 'started_epoch': time.time(), 'prompt_sha256': base.digest(ROOT / f'{label}-prompt.txt'), 'attachments': [{'name': p.name, 'path': str(p), 'sha256': base.digest(p)} for p in attachments]})
    started = time.monotonic()
    try:
        proc = subprocess.run(args, cwd=runtime / 'workspace', env=base.child_environment(runtime), capture_output=True, encoding='utf-8', errors='replace', timeout=300)
        output = base.clean(proc.stdout, key)
        save(f'{label}.jsonl', output)
        save(f'{label}-stderr.txt', base.clean(proc.stderr, key))
        events = []
        for line in output.splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        if any(e.get('type') not in ('step_start', 'step_finish', 'text') for e in events):
            raise RuntimeError('Unexpected event; inspect saved evidence')
        answer = '\n\n'.join(e['part']['text'] for e in events if e.get('type') == 'text')
        save(f'mimo-{label}.md', answer)
        sessions = {e['sessionID'] for e in events if e.get('sessionID')}
        if proc.returncode or not answer or len(sessions) != 1:
            raise RuntimeError('Successful text reply missing; no automatic retry')
        session = next(iter(sessions))
        prior.actual_metadata(runtime, session, label)
        save('session.json', {'session_id': session})
        result = {'round': number, 'actual_model': base.MODEL, 'elapsed_seconds': round(time.monotonic() - started, 2), 'answer_chars': len(answer), 'session_id': session, 'event_types': sorted({e['type'] for e in events})}
        save(f'{label}-meta.json', result)
        print(json.dumps(result, ensure_ascii=False))
    finally:
        if path.exists():
            path.unlink()

def compose(number):
    files = [f'round{number}-instructions.txt', f'codex-round{number}.md']
    if number == 2:
        files.insert(1, 'codex-round1.md')
        files.insert(1, 'user-correction-and-codex-revision.md')
    save(f'round{number}-prompt.txt', '\n\n'.join((ROOT / p).read_text(encoding='utf-8') for p in files))

def verify():
    result = {'source_files_unchanged': json.loads((ROOT / 'source-hashes.json').read_text(encoding='utf-8')) == prior.hashes(), 'discussion_rounds': len(list(ROOT.glob('round*-meta.json'))), 'request_attempts': len(list(ROOT.glob('round*-attempt.json'))), 'temporary_credential_removed': not (prior.load_runtime() / 'config' / 'mimocode.json').exists()}
    if (ROOT / 'round2-attempt.json').exists():
        result['historical_inputs_unchanged'] = all(base.digest(Path(p['path'])) == p['sha256'] for p in json.loads((ROOT / 'round2-attempt.json').read_text(encoding='utf-8'))['attachments'])
    save('project-verification.json', result)
    if not result['source_files_unchanged'] or result['request_attempts'] > 5:
        raise RuntimeError('Verification failed')
    print(json.dumps(result, ensure_ascii=False))

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['init', 'compose', 'run', 'verify'])
    parser.add_argument('number', type=int, nargs='?')
    args = parser.parse_args()
    if args.action == 'init':
        prior.init()
    elif args.action == 'verify':
        verify()
    else:
        globals()[args.action](args.number)
