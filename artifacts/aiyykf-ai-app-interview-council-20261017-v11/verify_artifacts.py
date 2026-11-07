"""Verifies discussion provenance and document consistency, not app functionality."""
import hashlib
import json
from pathlib import Path
import re

root = Path(__file__).resolve().parent
load = lambda name: json.loads((root / name).read_text(encoding='utf-8'))
meta = load('round6-model-metadata.json')
proof = {
    'successful_assistant_messages': len(meta['assistant_messages']),
    'live_connection_verified': meta['connection_verified'],
    'all_actual_models_match': all(item['providerID'] == 'xiaomi-token-plan-cn' and item['modelID'] == 'mimo-v2.6-pro' for item in meta['assistant_messages']),
    'all_twelve_original_opinions_present': all((root / f'{who}-round{n}.md').is_file() for who in ('codex', 'mimo') for n in range(1, 7)),
    'codex_drafts_precede_requests': all((root / f'codex-round{n}.md').stat().st_mtime <= load(f'round{n}-attempt.json')['started_epoch'] for n in range(1, 7)),
    'all_prompt_hashes_unchanged': all(hashlib.sha256((root / f'round{n}-prompt.txt').read_bytes()).hexdigest() == load(f'round{n}-attempt.json')['prompt_sha256'] for n in range(1, 7)),
    'only_text_response_events': all(load(f'round{n}-meta.json')['event_types'] == ['step_finish', 'step_start', 'text'] for n in range(1, 7)),
    'one_session': len({load(f'round{n}-meta.json')['session_id'] for n in range(1, 7)}) == 1,
}
identical = []
for n in range(1, 7):
    events = []
    for line in (root / f'round{n}.jsonl').read_text(encoding='utf-8').splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    original = '\n\n'.join(item['part']['text'] for item in events if item.get('type') == 'text')
    identical.append(original == (root / f'mimo-round{n}.md').read_text(encoding='utf-8'))
proof['mimo_originals_equal_raw_text'] = all(identical)
assert proof['successful_assistant_messages'] == 6
assert all(value for key, value in proof.items() if key != 'successful_assistant_messages'), proof
(root / 'transcript-verification.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding='utf-8')

documents = ['AI应用Demo学习与面试最终路线.md', 'AI应用学习路线与Demo证据矩阵.md', 'AI应用面试32题与追问.md', '面试前实操与模拟面试清单.md', '官方机制与岗位证据边界.md']
checks = []
for name in documents:
    value = (root / name).read_text(encoding='utf-8')
    assert sum(line.startswith('```') for line in value.splitlines()) % 2 == 0, name
    links = re.findall(r'\]\((\./[^)]+)\)', value)
    assert all(link == './artifact-validation.json' or (root / link[2:]).is_file() for link in links), name
    checks.append({'name': name, 'local_links': len(links), 'balanced_fences': True})

cards = (root / 'AI应用面试32题与追问.md').read_text(encoding='utf-8')
assert re.findall(r'^### Q(\d{2})', cards, re.MULTILINE) == [f'{n:02d}' for n in range(1, 33)]
assert '**必答追问：数据契约演进。**' in cards and '**必答追问：评测污染。**' in cards
for name in documents[:4]:
    value = (root / name).read_text(encoding='utf-8')
    assert not any(term in value for term in ['若继续投大数据', '如果仍投', 'Hadoop', 'PySpark', 'Flink']), name

source = load('project-verification.json')
assert source['discussion_rounds'] == source['request_attempts'] == 6
assert source['source_files_unchanged'] and source['all_attachments_unchanged'] and source['temporary_credential_removed']
report = {'deliverables': checks, 'source_verification': source, 'product_tests_executed': False, 'model_training_performed': False, 'product_or_plan_changes_applied': False}
(root / 'artifact-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
for name in documents:
    links = re.findall(r'\]\((\./[^)]+)\)', (root / name).read_text(encoding='utf-8'))
    assert all((root / link[2:]).is_file() for link in links), name
print(json.dumps({'verified_rounds': 6, 'original_opinions': 12, 'source_files_unchanged': True, 'local_links_valid': True, 'product_tests_executed': False}, ensure_ascii=False))
