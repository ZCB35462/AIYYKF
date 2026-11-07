"""Validates discussion provenance and Markdown, not product functionality."""
import hashlib
import json
from pathlib import Path
import re

root = Path(__file__).resolve().parent
load = lambda name: json.loads((root / name).read_text(encoding='utf-8'))
meta = load('round8-model-metadata.json')
proof = {
    'successful_assistant_messages': len(meta['assistant_messages']),
    'all_actual_models_match': all(m['providerID'] == 'xiaomi-token-plan-cn' and m['modelID'] == 'mimo-v2.6-pro' for m in meta['assistant_messages']),
    'all_sixteen_drafts_present': all((root / f'{who}-round{n}.md').is_file() for who in ('codex', 'mimo') for n in range(1, 9)),
    'codex_drafts_precede_requests': all((root / f'codex-round{n}.md').stat().st_mtime <= load(f'round{n}-attempt.json')['started_epoch'] for n in range(1, 9)),
    'all_prompt_hashes_unchanged': all(hashlib.sha256((root / f'round{n}-prompt.txt').read_bytes()).hexdigest() == load(f'round{n}-attempt.json')['prompt_sha256'] for n in range(1, 9)),
    'only_text_events': all(load(f'round{n}-meta.json')['event_types'] == ['step_finish', 'step_start', 'text'] for n in range(1, 9)),
}
matches = []
for n in range(1, 9):
    events = []
    for line in (root / f'round{n}.jsonl').read_text(encoding='utf-8').splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    text = '\n\n'.join(e['part']['text'] for e in events if e.get('type') == 'text')
    matches.append(text == (root / f'mimo-round{n}.md').read_text(encoding='utf-8'))
proof['mimo_drafts_match_raw_responses'] = all(matches)
assert proof['successful_assistant_messages'] == 8
assert all(v for k, v in proof.items() if k != 'successful_assistant_messages')
(root / 'transcript-verification.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding='utf-8')
names = ['最终设计建议与分歧记录.md', '高频能力与实操矩阵.md', '32组高频面试追问与证据.md']
checks = []
for name in names:
    text = (root / name).read_text(encoding='utf-8')
    assert sum(line.startswith('```') for line in text.splitlines()) % 2 == 0, name
    links = re.findall(r'\]\((\./[^)]+)\)', text)
    assert all((root / link[2:]).is_file() for link in links), name
    checks.append({'name': name, 'local_links': len(links), 'balanced_fences': True})
cards = len(re.findall(r'^### \d+[．.]', (root / names[-1]).read_text(encoding='utf-8'), re.M))
assert cards == 32
report = {'deliverables': checks, 'interview_cards': cards, 'source_verification': load('project-verification.json'), 'product_tests_executed': False}
(root / 'artifact-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'verified_rounds': 8, 'original_drafts': 16, 'interview_cards': cards, 'local_links_valid': True, 'source_files_unchanged': report['source_verification']['source_files_unchanged'], 'product_tests_executed': False}, ensure_ascii=False))
