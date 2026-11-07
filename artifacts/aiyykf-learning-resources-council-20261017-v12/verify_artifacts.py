"""Checks council and learning documents, not product behavior or course playback."""
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
load = lambda name: json.loads((ROOT / name).read_text(encoding='utf-8'))
digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
metadata = load('round3-model-metadata.json')
proof = {
    'successful_assistant_messages': len(metadata['assistant_messages']),
    'live_connection_verified': metadata['connection_verified'],
    'all_actual_models_match': all(m['providerID'] == 'xiaomi-token-plan-cn'
                                   and m['modelID'] == 'mimo-v2.6-pro'
                                   and m['finish'] == 'stop'
                                   for m in metadata['assistant_messages']),
    'all_six_original_opinions_present': all((ROOT / f'{who}-round{n}.md').is_file()
                                            for who in ('codex', 'mimo') for n in range(1, 4)),
    'codex_drafts_precede_requests': all((ROOT / f'codex-round{n}.md').stat().st_mtime
                                       <= load(f'round{n}-attempt.json')['started_epoch']
                                       for n in range(1, 4)),
    'prompt_hashes_unchanged': all(digest(ROOT / f'round{n}-prompt.txt')
                                  == load(f'round{n}-attempt.json')['prompt_sha256']
                                  for n in range(1, 4)),
    'only_text_response_events': all(load(f'round{n}-meta.json')['event_types']
                                     == ['step_finish', 'step_start', 'text'] for n in range(1, 4)),
    'one_session': len({load(f'round{n}-meta.json')['session_id'] for n in range(1, 4)}) == 1,
}
for n in range(1, 4):
    events = []
    for line in (ROOT / f'round{n}.jsonl').read_text(encoding='utf-8').splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    raw_text = '\n\n'.join(e['part']['text'] for e in events if e.get('type') == 'text')
    assert raw_text == (ROOT / f'mimo-round{n}.md').read_text(encoding='utf-8')
proof['mimo_originals_equal_raw_text'] = True
assert proof['successful_assistant_messages'] == 3
assert all(v for k, v in proof.items() if k != 'successful_assistant_messages'), proof
(ROOT / 'transcript-verification.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding='utf-8')

resources = load('resources.json')
assert len(resources) == 31
assert len({r['id'] for r in resources}) == 31
assert all(r['url'].startswith('https://') for r in resources)
allowed_urls = {r['url'] for r in resources}
for r in resources:
    allowed_urls.update(r.get('related_urls', []))
documents = [
    '00-本轮结论与讨论过程.md', '01-一步步学习路径与内容.md',
    '02-教程视频与链接清单.md', '03-前五次学习与AI协作模板.md', '04-学习进度与验收记录.md',
]
checks = []
for name in documents:
    value = (ROOT / name).read_text(encoding='utf-8')
    assert sum(line.startswith('```') for line in value.splitlines()) % 2 == 0, name
    local, external = 0, 0
    for link in re.findall(r'\]\((<[^>]+>|[^)]+)\)', value):
        link = link.strip('<>')
        if link.startswith('https://'):
            assert link in allowed_urls, (name, link)
            external += 1
        elif link.startswith('#'):
            continue
        else:
            target = ROOT / link
            assert target.name == 'artifact-validation.json' or target.is_file(), (name, link)
            local += 1
    assert not re.search(r'\b(?:TODO|TBD)\b', value), name
    checks.append({'document': name, 'local_links': local, 'catalogued_external_links': external,
                   'sha256': digest(ROOT / name)})

route = (ROOT / documents[1]).read_text(encoding='utf-8')
assert re.findall(r'^## (S\d{2})[：:]', route, re.M) == [f'S{n:02d}' for n in range(13)]
for title in ('先看', '学习单元', '交给AI', '你检查', '反例', '面试追问', '可以继续'):
    assert route.count(f'**{title}') == 13, title
first = (ROOT / documents[3]).read_text(encoding='utf-8')
assert len(re.findall(r'^## 第[一二三四五12345]次', first, re.M)) == 5
assert all(term not in route for term in ['若继续投大数据', '如果仍投', 'PySpark', 'Hadoop', 'Flink'])

source = load('project-verification.json')
assert source['discussion_rounds'] == source['request_attempts'] == 3
assert source['source_files_unchanged'] and source['all_attachments_unchanged'] and source['temporary_credential_removed']
attempts = [load(f'round{n}-attempt.json') for n in range(1, 4)]
assert [len(a['attachments']) for a in attempts] == [1, 4, 0]
assert attempts[0]['attachments'][0]['name'] == 'AI应用Demo学习与面试最终路线.md'
assert {a['name'] for a in attempts[1]['attachments']} == {
    '00-实施总计划.md', '02-ChatBI经营分析实施计划.md', '03-企业制度RAG实施计划.md', '05-验收与学习证据计划.md'}
report = {
    'deliverables': checks, 'resource_count': 31, 'topic_cards': 13, 'project_cycles': 8,
    'first_learning_sessions': 5, 'source_verification': source,
    'attachment_counts_by_round': [1, 4, 0],
    'external_links_checked_to_stated_depth_only': True,
    'video_playback_verified': False, 'product_tests_executed': False,
    'learning_completed_for_user': False, 'product_or_implementation_plan_modified': False,
}
(ROOT / 'artifact-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'verified_discussion_rounds': 3, 'original_opinions': 6, 'resources': 31,
                  'topic_cards': 13, 'local_links_valid': True,
                  'source_files_unchanged': True, 'video_playback_verified': False,
                  'product_tests_executed': False}, ensure_ascii=True))
