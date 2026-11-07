"""Verifies discussion provenance and document consistency, not app functionality."""
import hashlib
import json
from pathlib import Path
import re

root = Path(__file__).resolve().parent
load = lambda name: json.loads((root / name).read_text(encoding='utf-8'))
meta = load('round8-model-metadata.json')
proof = {
    'successful_assistant_messages': len(meta['assistant_messages']),
    'live_connection_verified': meta['connection_verified'],
    'all_actual_models_match': all(item['providerID'] == 'xiaomi-token-plan-cn' and item['modelID'] == 'mimo-v2.6-pro' for item in meta['assistant_messages']),
    'all_sixteen_original_opinions_present': all((root / f'{who}-round{n}.md').is_file() for who in ('codex', 'mimo') for n in range(1, 9)),
    'codex_drafts_precede_requests': all((root / f'codex-round{n}.md').stat().st_mtime <= load(f'round{n}-attempt.json')['started_epoch'] for n in range(1, 9)),
    'all_prompt_hashes_unchanged': all(hashlib.sha256((root / f'round{n}-prompt.txt').read_bytes()).hexdigest() == load(f'round{n}-attempt.json')['prompt_sha256'] for n in range(1, 9)),
    'only_text_response_events': all(load(f'round{n}-meta.json')['event_types'] == ['step_finish', 'step_start', 'text'] for n in range(1, 9)),
    'one_session': len({load(f'round{n}-meta.json')['session_id'] for n in range(1, 9)}) == 1,
}
identical = []
for n in range(1, 9):
    events = []
    for line in (root / f'round{n}.jsonl').read_text(encoding='utf-8').splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    original = '\n\n'.join(item['part']['text'] for item in events if item.get('type') == 'text')
    identical.append(original == (root / f'mimo-round{n}.md').read_text(encoding='utf-8'))
proof['mimo_originals_equal_raw_text'] = all(identical)
assert proof['successful_assistant_messages'] == 8
assert all(value for key, value in proof.items() if key != 'successful_assistant_messages'), proof
(root / 'transcript-verification.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding='utf-8')

documents = ['最终扩展蓝图与分歧记录.md', '全渠道零售业务与制度蓝图.md', 'Agent配置与新增页面设计.md', '数据生成器与场景验收.md', '发散功能池与首版边界.md', '官方参考与证据边界.md']
checks = []
for name in documents:
    value = (root / name).read_text(encoding='utf-8')
    assert sum(line.startswith('```') for line in value.splitlines()) % 2 == 0, name
    links = re.findall(r'\]\((\./[^)]+)\)', value)
    assert all(link == './artifact-validation.json' or (root / link[2:]).is_file() for link in links), name
    checks.append({'name': name, 'local_links': len(links), 'balanced_fences': True})

# Only checks arithmetic printed in the design, not generated data or product code.
toy_text = (root / '数据生成器与场景验收.md').read_text(encoding='utf-8')
expected_totals = {'0': 10, '1': 20, '2': 20, '3': 20, '4': 20, '5': 17, '6a': 18, '6b': 18, '7': 18, '8': 16, '9': 15, '10': 14}
seen = {}
for line in toy_text.splitlines():
    cells = line.split('|')
    if len(cells) >= 9 and cells[1] in expected_totals:
        values = [int(cell) for cell in cells[3:7]]
        assert all(value >= 0 for value in values)
        seen[cells[1]] = sum(values)
assert seen == expected_totals, seen
cash = re.search(r'资金(\d+)−(\d+)＝(\d+)元', toy_text)
assert cash and int(cash[1]) - int(cash[2]) == int(cash[3])

source = load('project-verification.json')
assert source['discussion_rounds'] == source['request_attempts'] == 8
assert source['source_files_unchanged'] and source['all_attachments_unchanged'] and source['temporary_credential_removed']
report = {'deliverables': checks, 'source_verification': source, 'illustrative_document_arithmetic_checked': True, 'product_tests_executed': False, 'model_training_performed': False, 'product_or_plan_changes_applied': False}
(root / 'artifact-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
for name in documents:
    links = re.findall(r'\]\((\./[^)]+)\)', (root / name).read_text(encoding='utf-8'))
    assert all((root / link[2:]).is_file() for link in links), name
print(json.dumps({'verified_rounds': 8, 'original_opinions': 16, 'source_files_unchanged': True, 'local_links_valid': True, 'illustrative_document_arithmetic_checked': True, 'product_tests_executed': False}, ensure_ascii=False))
