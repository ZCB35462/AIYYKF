"""Check discussion provenance and documents; does not test either product."""
import hashlib
import json
from pathlib import Path
import re

root = Path(__file__).resolve().parent
load = lambda name: json.loads((root / name).read_text(encoding='utf-8'))
metadata = load('round8-model-metadata.json')
proof = {
    'successful_assistant_messages': len(metadata['assistant_messages']),
    'connection_verified_by_exported_responses': metadata['connection_verified'],
    'all_actual_models_match': all(m['providerID'] == 'xiaomi-token-plan-cn' and m['modelID'] == 'mimo-v2.6-pro' for m in metadata['assistant_messages']),
    'all_sixteen_original_opinions_present': all((root / f'{who}-round{n}.md').is_file() for who in ('codex', 'mimo') for n in range(1, 9)),
    'codex_drafts_precede_requests': all((root / f'codex-round{n}.md').stat().st_mtime <= load(f'round{n}-attempt.json')['started_epoch'] for n in range(1, 9)),
    'all_prompt_hashes_unchanged': all(hashlib.sha256((root / f'round{n}-prompt.txt').read_bytes()).hexdigest() == load(f'round{n}-attempt.json')['prompt_sha256'] for n in range(1, 9)),
    'only_text_response_events': all(load(f'round{n}-meta.json')['event_types'] == ['step_finish', 'step_start', 'text'] for n in range(1, 9)),
    'one_continuous_session': len({load(f'round{n}-meta.json')['session_id'] for n in range(1, 9)}) == 1,
}
identities = []
for n in range(1, 9):
    events = []
    for line in (root / f'round{n}.jsonl').read_text(encoding='utf-8').splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    answer = '\n\n'.join(e['part']['text'] for e in events if e.get('type') == 'text')
    identities.append(answer == (root / f'mimo-round{n}.md').read_text(encoding='utf-8'))
proof['mimo_originals_equal_raw_response_text'] = all(identities)
assert proof['successful_assistant_messages'] == 8, proof
assert all(value for key, value in proof.items() if key != 'successful_assistant_messages'), proof
(root / 'transcript-verification.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding='utf-8')

names = ['最终产品设计与分歧记录.md', '业务交互故事板.md', '实现与学习验收路线.md', 'GitHub研究摘要.md']
checks = []
for name in names:
    value = (root / name).read_text(encoding='utf-8')
    assert sum(line.startswith('```') for line in value.splitlines()) % 2 == 0, name
    links = re.findall(r'\]\((\./[^)]+)\)', value)
    assert all(link == './artifact-validation.json' or (root / link[2:]).is_file() for link in links), name
    checks.append({'name': name, 'valid_local_links': len(links), 'balanced_fences': True})

# Check only the arithmetic printed in the fictional storyboard, not database queries.
story = (root / '业务交互故事板.md').read_text(encoding='utf-8')
rows = {}
for line in story.splitlines():
    columns = line.split('|')
    if len(columns) >= 6 and columns[1] in ('支付金额', '成功退款金额', '期间净收款', '线上净收款', '线下净收款'):
        rows[columns[1]] = (int(columns[2]), int(columns[3]))
for i in (0, 1):
    assert rows['支付金额'][i] - rows['成功退款金额'][i] == rows['期间净收款'][i]
    assert rows['线上净收款'][i] + rows['线下净收款'][i] == rows['期间净收款'][i]
assert rows['期间净收款'][1] - rows['期间净收款'][0] == -20000
assert (rows['期间净收款'][1] - rows['期间净收款'][0]) * 100 == -20 * rows['期间净收款'][0]

manifest = load('github-source-manifest.json')
assert len(manifest['repositories']) == 6
assert all(re.fullmatch(r'[0-9a-f]{40}', item['commit']) for item in manifest['repositories'])
assert all(item['read_success'] and re.fullmatch(r'[0-9a-f]{40}', item['blob_sha']) for item in manifest['files'])
source = load('project-verification.json')
assert source['discussion_rounds'] == source['request_attempts'] == 8
assert source['source_files_unchanged'] and source['all_attachments_unchanged'] and source['temporary_credential_removed']
report = {'deliverables': checks, 'source_verification': source, 'repository_snapshots': 6, 'fictional_story_arithmetic_consistent': True, 'product_tests_executed': False}
(root / 'artifact-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
for name in names:
    links = re.findall(r'\]\((\./[^)]+)\)', (root / name).read_text(encoding='utf-8'))
    assert all((root / link[2:]).is_file() for link in links), name
print(json.dumps({'verified_rounds': 8, 'original_opinions': 16, 'repositories': 6, 'source_files_unchanged': True, 'local_links_valid': True, 'product_tests_executed': False}, ensure_ascii=False))
