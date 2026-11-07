"""Checks discussion records and Markdown links; does not run product code."""
import hashlib
import json
from pathlib import Path
import re

root = Path(__file__).resolve().parent
load = lambda name: json.loads((root / name).read_text(encoding='utf-8'))
meta = load('round6-model-metadata.json')
proof = {
    'successful_assistant_messages': len(meta['assistant_messages']),
    'all_actual_models_match': all(m['providerID'] == 'xiaomi-token-plan-cn' and m['modelID'] == 'mimo-v2.6-pro' for m in meta['assistant_messages']),
    'all_twelve_original_drafts_present': all((root / f'{a}-round{n}.md').is_file() for a in ('codex', 'mimo') for n in range(1, 7)),
    'codex_drafts_precede_requests': all((root / f'codex-round{n}.md').stat().st_mtime <= load(f'round{n}-attempt.json')['started_epoch'] for n in range(1, 7)),
    'all_prompt_hashes_unchanged': all(hashlib.sha256((root / f'round{n}-prompt.txt').read_bytes()).hexdigest() == load(f'round{n}-attempt.json')['prompt_sha256'] for n in range(1, 7)),
    'only_text_events': all(load(f'round{n}-meta.json')['event_types'] == ['step_finish', 'step_start', 'text'] for n in range(1, 7)),
}
originals = []
for number in range(1, 7):
    events = []
    for line in (root / f'round{number}.jsonl').read_text(encoding='utf-8').splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    extracted = '\n\n'.join(e['part']['text'] for e in events if e.get('type') == 'text')
    originals.append(extracted == (root / f'mimo-round{number}.md').read_text(encoding='utf-8'))
proof['all_mimo_drafts_match_raw_responses'] = all(originals)
assert proof['successful_assistant_messages'] == 6
assert all(value for key, value in proof.items() if key != 'successful_assistant_messages')
(root / 'transcript-verification.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding='utf-8')

documents = ['最终设计建议与分歧记录.md', '实施与学习路线.md', '面试追问与回答提纲.md']
checks = []
for name in documents:
    text = (root / name).read_text(encoding='utf-8')
    assert sum(line.startswith('```') for line in text.splitlines()) % 2 == 0, name
    links = re.findall(r'\]\((\./[^)]+)\)', text)
    assert all((root / link[2:]).is_file() for link in links), name
    checks.append({'name': name, 'local_links': len(links), 'balanced_code_fences': True})
questions = len(re.findall(r'^### \d+[．.]', (root / documents[-1]).read_text(encoding='utf-8'), re.M))
assert questions == 24
report = {'documents': checks, 'interview_cards': questions, 'transcript_checks_passed': True, 'product_tests_executed': False}
(root / 'artifact-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'verified_discussion_rounds': 6, 'original_drafts': 12, 'deliverables': 3, 'interview_cards': questions, 'local_links_valid': True, 'source_checks': load('project-verification.json'), 'product_tests_executed': False}, ensure_ascii=False))
