"""Four focused read-only MiMo decision-closure rounds."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent.parent
PRIOR = PROJECT / 'artifacts' / 'aiyykf-career-council-20261016-v2'
spec = importlib.util.spec_from_file_location('prior_harness', PRIOR / 'council.py')
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)
prior.ROOT = ROOT
prior.base.ROOT = ROOT
base = prior.base
save = prior.save

def compose(number):
    names = [f'round{number}-instructions.txt', f'codex-round{number}.md']
    if number == 1:
        names = [f'round{number}-instructions.txt', '00-context.md']
    elif number == 2:
        names.insert(1, 'codex-round1.md')
    save(f'round{number}-prompt.txt', '\n\n'.join((ROOT / p).read_text(encoding='utf-8') for p in names))

def run(number):
    if number not in range(1, 5):
        raise ValueError('Four focused rounds are authorized in this pass')
    label = f'round{number}'
    if (ROOT / f'{label}-attempt.json').exists():
        raise RuntimeError('Already attempted; no automatic duplicate')
    if not (ROOT / 'preflight.json').exists():
        raise RuntimeError('Local preflight required')
    if number > 1 and not (ROOT / f'round{number-1}-model-metadata.json').exists():
        raise RuntimeError('Previous response not verified')
    runtime = prior.load_runtime()
    config, key = base.runtime_config(base.original_configuration())
    config_path = runtime / 'config' / 'mimocode.json'
    config_path.parent.mkdir(exist_ok=True)
    config_path.write_text(json.dumps(config, ensure_ascii=False), encoding='utf-8')
    args = [base.MIMO, 'run', (ROOT / f'{label}-prompt.txt').read_text(encoding='utf-8'), '--model', base.MODEL, '--agent', base.AGENT, '--format', 'json', '--pure', '--dir', str(runtime / 'workspace'), '--title', 'AIYYKF close generator anomaly runtime SQL design disagreements']
    attachments = []
    if number == 1:
        attachments = [ROOT / 'inputs' / n for n in base.NAMES] + [PROJECT / 'artifacts' / 'aiyykf-scope-expansion-council-20261016-v8' / name for name in ('最终扩展蓝图与分歧记录.md', 'codex-round8.md', 'mimo-round8.md')]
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
            raise RuntimeError('Unexpected event; inspect evidence')
        answer = '\n\n'.join(e['part']['text'] for e in events if e.get('type') == 'text')
        save(f'mimo-{label}.md', answer)
        sessions = {e['sessionID'] for e in events if e.get('sessionID')}
        if proc.returncode or not answer or len(sessions) != 1:
            raise RuntimeError('Successful reply missing; no automatic retry')
        session = next(iter(sessions))
        prior.actual_metadata(runtime, session, label)
        save('session.json', {'session_id': session})
        result = {'round': number, 'actual_model': base.MODEL, 'elapsed_seconds': round(time.monotonic() - started, 2), 'answer_chars': len(answer), 'session_id': session, 'event_types': sorted({e['type'] for e in events})}
        save(f'{label}-meta.json', result)
        print(json.dumps(result, ensure_ascii=False))
    finally:
        if config_path.exists():
            config_path.unlink()

def verify():
    attempts = sorted(ROOT.glob('round*-attempt.json'))
    before = json.loads((ROOT / 'source-hashes.json').read_text(encoding='utf-8'))
    result = {'source_files_unchanged': before == prior.hashes(), 'tracked_source_files': len(before), 'discussion_rounds': len(list(ROOT.glob('round*-meta.json'))), 'request_attempts': len(attempts), 'temporary_credential_removed': not (prior.load_runtime() / 'config' / 'mimocode.json').exists(), 'all_attachments_unchanged': all(base.digest(Path(a['path'])) == a['sha256'] for p in attempts for a in json.loads(p.read_text(encoding='utf-8'))['attachments'])}
    save('project-verification.json', result)
    if not result['source_files_unchanged'] or result['request_attempts'] > 4:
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
