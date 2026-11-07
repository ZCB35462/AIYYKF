from pathlib import Path

root = Path(__file__).resolve().parent
source = (root.parent / 'aiyykf-agent-rag-depth-council-20261016-v5' / 'council.py').read_text(encoding='utf-8')
old = "attachments = [PROJECT / 'artifacts' / 'aiyykf-demo-design-council-20261016-v4' / '最终设计建议与分歧记录.md']"
new = "attachments = [PROJECT / 'artifacts' / 'aiyykf-agent-rag-depth-council-20261016-v5' / '最终设计建议与分歧记录.md']"
assert source.count(old) == 1
source = source.replace(old, new).replace('AIYYKF Agent vector database retrieval context interview depth', 'AIYYKF business user AI analytics knowledge product GitHub research')
needle = "    if number == 2:\n        names.insert(1, 'codex-round1.md')"
replacement = "    if number == 1:\n        names = [f'round{number}-instructions.txt', 'GitHub研究摘要.md']\n    elif number == 2:\n        names.insert(1, 'codex-round1.md')"
assert source.count(needle) == 1
source = source.replace(needle, replacement)
target = root / 'council.py'
assert not target.exists()
target.write_text(source, encoding='utf-8')
print('Prepared business-product discussion harness')
