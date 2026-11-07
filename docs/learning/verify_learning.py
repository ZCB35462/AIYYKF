"""Checks learning-document structure/provenance; does not run courses or product tests."""
import ast
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
load = lambda name: json.loads((HERE / name).read_text(encoding='utf-8'))
digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
files = [
    'README.md', '01-通用知识主线与学习计划.md', '02-视频文档与配套代码导航.md',
    '03-逐节跟学与实操任务.md', '04-进度记录与面试衔接.md', '05-资源核对与修订说明.md',
    '06-中文工程实操讲义.md',
]
resources, units, baseline = load('resources.json'), load('curriculum.json'), load('revision-baseline.json')
assert len(resources) == 18
resource_map = {r['id']: r for r in resources}
assert len(resource_map) == len(resources)
assert all(r.get('language') == 'zh-CN' and '中文' in r.get('language_mode', '') for r in resources)
assert not ({'V02', 'V04', 'V06', 'V08', 'V09', 'D04', 'D05', 'D06', 'D07', 'D08', 'D09', 'D10', 'D11'} & set(resource_map))
urls = {r['url'] for r in resources if r['url'].startswith('https://')}
urls.update(c['url'] for r in resources for c in r['companions'])
assert all(url.startswith('https://') for url in urls)
assert all(r['verification'] and r['selection'] for r in resources)
for r in resources:
    if not r['url'].startswith('https://'):
        assert (HERE / r['url']).is_file(), r
expected_units = ([f'A{n:02d}' for n in range(1, 9)] + [f'B{n:02d}' for n in range(1, 5)]
                  + [f'C{n:02d}' for n in range(1, 5)] + [f'D{n:02d}' for n in range(1, 9)]
                  + [f'E{n:02d}' for n in range(1, 7)] + [f'F{n:02d}' for n in range(1, 6)]
                  + [f'G{n:02d}' for n in range(1, 6)] + [f'H{n:02d}' for n in range(1, 5)])
assert [u['id'] for u in units] == expected_units and len(units) == 44
assert all(rid in resource_map for u in units for rid in u['resource_ids'])
assert all(all(u[k] for k in ('phase', 'title', 'topics', 'exercise', 'expected', 'interview')) for u in units)
assert all(u['status'] == '未记录' for u in units)

checks = []
python_examples = 0
for name in files:
    content = (HERE / name).read_text(encoding='utf-8')
    assert sum(line.startswith('```') for line in content.splitlines()) % 2 == 0, name
    assert not re.search(r'\b(?:TODO|TBD)\b', content), name
    for index, code in enumerate(re.findall(r'```python\n(.*?)```', content, re.S), 1):
        ast.parse(code, filename=f'{name}:example-{index}')
        python_examples += 1
    local, external = 0, 0
    for link in re.findall(r'\]\((<[^>]+>|[^)]+)\)', content):
        link = link.strip('<>')
        if link.startswith('https://'):
            assert link in urls, (name, link)
            external += 1
        elif link.startswith('#'):
            continue
        else:
            target = HERE / link
            assert target.name == 'learning-validation.json' or target.is_file(), (name, link)
            local += 1
    checks.append({'file': name, 'lines': len(content.splitlines()), 'local_links': local,
                   'registered_external_links': external, 'sha256': digest(HERE / name)})

workbook = (HERE / files[3]).read_text(encoding='utf-8')
assert re.findall(r'^### ([A-H]\d{2}) ', workbook, re.M) == expected_units
for label in ('**看什么：**', '**跟着做：**', '**本人核对/继续条件：**', '**面试追问：**'):
    assert workbook.count(label) == 44, label
progress = (HERE / files[4]).read_text(encoding='utf-8')
assert re.findall(r'^\|([A-H]\d{2})\|', progress, re.M) == expected_units
main = (HERE / files[1]).read_text(encoding='utf-8')
assert re.findall(r'^## \d+\. 阶段(\d)：', main, re.M) == list('12345678')
assert all(word not in main for word in ('若继续投大数据', '如果仍投', 'PySpark', 'Hadoop', 'Flink'))

for rel, expected in baseline['protected_hashes'].items():
    assert digest(PROJECT / rel) == expected, rel
product_files = sorted(str(p.relative_to(PROJECT)) for p in (PROJECT / 'demos').rglob('*') if p.is_file())
assert product_files == sorted(baseline['product_files'])
archive = HERE / 'history/v12-原项目配套学习路线.txt'
old_entry = PROJECT / 'artifacts/aiyykf-learning-resources-council-20261017-v12/01-一步步学习路径与内容.md'
current = old_entry.read_text(encoding='utf-8')
assert current.startswith('> **当前学习入口已更新')
assert current.split('\n\n', 1)[1] == archive.read_text(encoding='utf-8')

report = {
    'current_documents': checks, 'knowledge_phases': 8, 'learning_units': 44,
    'resource_bundles': len(resources), 'registered_unique_urls': len(urls),
    'all_curriculum_resources_chinese': True,
    'retired_english_courses_not_in_curriculum': True,
    'teaching_python_syntax_checked': python_examples,
    'unit_resource_and_progress_coverage': True,
    'protected_files_unchanged': len(baseline['protected_hashes']),
    'product_directory_unchanged': True,
    'old_route_body_preserved': True, 'archive_sha256': digest(archive),
    'video_playback_verified': False, 'course_examples_executed': False,
    'product_tests_executed': False, 'new_mimo_requests': 0,
    'external_resource_check_depth': 'See Chinese per-resource verification; original/translated/authored materials distinguished',
}
(HERE / 'learning-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({k: report[k] for k in (
    'knowledge_phases', 'learning_units', 'resource_bundles', 'registered_unique_urls',
    'all_curriculum_resources_chinese', 'teaching_python_syntax_checked',
    'protected_files_unchanged', 'product_directory_unchanged',
    'old_route_body_preserved', 'video_playback_verified', 'course_examples_executed',
)}, ensure_ascii=True))
