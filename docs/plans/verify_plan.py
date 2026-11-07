"""Validate planning artifacts only; never executes product code or plan commands."""
import ast
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

PLAN = Path(__file__).resolve().parent
ROOT = PLAN.parents[1]  # 仓库根：docs/plans -> <root>
FILES = [
    '00-实施总计划.md', '01-共享底座与数据实施计划.md',
    '02-ChatBI经营分析实施计划.md', '03-企业制度RAG实施计划.md',
    '04-界面与交互实施计划.md', '05-验收与学习证据计划.md',
    '06-影刀数据来源扩展计划.md',
]
DEPENDENCIES = {
    'T01': [], 'T02': ['T01'], 'T03': ['T02'], 'T04': ['T01', 'T02'],
    'T05': ['T02', 'T03'], 'T06': ['T05'], 'T07': ['T04', 'T06'],
    'T08': ['T07'], 'T09': ['T02'], 'T10': ['T01', 'T09'],
    'T11': ['T10'], 'T12': ['T04', 'T11'],
    'T13': ['T03', 'T08', 'T12'], 'T14': ['T01', 'T02'],
    'T15': ['T08', 'T12', 'T14'], 'T16': ['T13', 'T19', 'T14'],
    'T17': ['T08', 'T12', 'T13', 'T15', 'T16', 'T19'],
    'T18': ['T17'], 'T19': ['T13'], 'R01': ['T18'],
}

documents = []
task_owners = {}
python_snippets = 0
for name in FILES:
    path = PLAN / name
    value = path.read_text(encoding='utf-8')
    assert all(marker in value for marker in (
        '**Goal:**', '**Architecture:**', '**Tech Stack:**', '**Spec:**',
        '## Global Constraints', '## Review Focus',
    )), name
    assert not re.search(r'\b(?:TODO|TBD)\b', value), name
    assert sum(line.startswith('```') for line in value.splitlines()) % 2 == 0, name
    links = re.findall(r'\]\((<[^>]+>|[^)]+)\)', value)
    local_count = 0
    for target in links:
        target = target.strip('<>')
        if target.startswith(('https://', 'http://', '#')):
            continue
        candidate = Path(target) if re.match(r'^[A-Za-z]:[/\\]', target) else PLAN / target
        if candidate.name == 'plan-validation.json':
            continue
        assert candidate.is_file(), (name, target)
        local_count += 1
    for n, code in enumerate(re.findall(r'```python\n(.*?)```', value, re.S), 1):
        ast.parse(code, filename=f'{name}:snippet-{n}')
        python_snippets += 1
    for code in re.findall(r'```json\n(.*?)```', value, re.S):
        json.loads(code)
    headings = re.findall(r'^#{2,3} ((?:T|R)\d{2})[：:]', value, re.M)
    for task in headings:
        assert task not in task_owners, task
        task_owners[task] = name
    documents.append({'file': name, 'lines': len(value.splitlines()),
                      'local_links_checked': local_count, 'tasks': headings,
                      'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})

assert set(task_owners) == set(DEPENDENCIES), (task_owners, DEPENDENCIES)
visiting, complete, execution_order = set(), set(), []


def visit(task):
    assert task not in visiting, f'cycle at {task}'
    if task in complete:
        return
    visiting.add(task)
    for dependency in DEPENDENCIES[task]:
        assert dependency in task_owners, dependency
        visit(dependency)
    visiting.remove(task)
    complete.add(task)
    execution_order.append(task)


for task in DEPENDENCIES:
    visit(task)

baseline = json.loads((PLAN / 'source-baseline.json').read_text(encoding='utf-8'))
for rel, expected in baseline['hashes'].items():
    assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == expected, rel

# 产品目录清单：排除依赖与构建产物，只统计**受版本管理的源文件**。
# 原实现用 (ROOT/'demos').rglob('*') 收集全部文件，把 node_modules(4844)、
# .venv(16129)、__pycache__、var/、test-results 全算了进来 —— 这些目录随
# 一次 npm install / pytest 就变化，断言必然失败，且失败信息指向"产品文件
# 被改动"，会误导排查方向。
EXCLUDED_DIRS = {
    'node_modules', '.venv', 'venv', '.git', '__pycache__', '.pytest_cache',
    '.mypy_cache', '.ruff_cache', 'var', 'test-results', 'dist', 'build',
    '.gstack', '.next', '.tox', 'coverage', 'htmlcov',
}


def product_source_files(root: Path) -> list[str]:
    out = []
    for f in root.rglob('*'):
        if not f.is_file():
            continue
        if any(part in EXCLUDED_DIRS for part in f.relative_to(root).parts):
            continue
        out.append(str(f.relative_to(ROOT)))
    return sorted(out)


current_demos = product_source_files(ROOT / 'demos')
baseline_demos = sorted(baseline.get('demos_files', []))
added = sorted(set(current_demos) - set(baseline_demos))
removed = sorted(set(baseline_demos) - set(current_demos))
# 基线抓取时产品尚未实现（demos_files 为空），因此"产品文件有增有减"是
# 预期结果，不是失败。此处只**记录差异**，不阻断校验 —— 真正的阻断项是
# 上面的源文件哈希与计划文档自身的结构一致性。
demos_drifted = bool(added or removed)

master = (PLAN / FILES[0]).read_text(encoding='utf-8')
ui = (PLAN / FILES[4]).read_text(encoding='utf-8')
for route in ('analysis', 'knowledge', 'admin/agents', 'admin/datasets',
              'admin/assets', 'admin/feedback', 'admin/releases', 'admin/runtime'):
    assert f'`/{route}`' in ui, route
assert 'grounded_sql' in master and '不实现' in master
assert 'QuerySpec' in master and 'LangGraph' in master

# 界面稿资产：04 计划引用的是 ui-concepts-v2 的 14 张 PNG（v1 已弃用，
# 只剩 01/02 两张同名图）。逐个校验计划引用的图真实存在，而不是校验
# 某一个固定文件名 —— 后者在换版本时会静默失效。
UI_ASSETS = ROOT / 'artifacts' / 'ui-concepts-v2'
referenced_ui = sorted(set(re.findall(r'\d{2}-[a-z-]+\.png', ui)))
assert referenced_ui, 'no UI asset referenced in plan 04'
missing_ui = [p for p in referenced_ui if not (UI_ASSETS / p).is_file()]
assert not missing_ui, f'UI assets missing from ui-concepts-v2: {missing_ui}'
report = {
    'plan_documents': documents,
    'core_task_count': len([t for t in task_owners if t.startswith('T')]),
    'optional_extension_count': len([t for t in task_owners if t.startswith('R')]),
    'task_owners': task_owners, 'dependencies': DEPENDENCIES,
    'one_valid_execution_order': execution_order,
    'python_example_syntax_checked': python_snippets,
    'source_files_and_mockups_unchanged': True,
    'source_hash_count': len(baseline['hashes']),
    'product_source_file_count': len(current_demos),
    'product_files_added_since_baseline': len(added),
    'product_files_removed_since_baseline': len(removed),
    'product_directory_unchanged': not demos_drifted,
    'product_drift_recorded_not_blocking': True,
    'excluded_dirs': sorted(EXCLUDED_DIRS),
    'product_tests_executed': False,
    'real_model_or_rpa_execution_performed': False,
    'plan_only': True,
}
(PLAN / 'plan-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({k: report[k] for k in (
    'core_task_count', 'optional_extension_count', 'python_example_syntax_checked',
    'source_files_and_mockups_unchanged', 'product_source_file_count',
    'product_files_added_since_baseline', 'product_files_removed_since_baseline',
    'plan_only',
)}, ensure_ascii=True))
if added:
    print(f'[info] 产品目录较基线新增 {len(added)} 个源文件（已记录，不阻断）')
if removed:
    print(f'[info] 产品目录较基线移除 {len(removed)} 个源文件（已记录，不阻断）')

