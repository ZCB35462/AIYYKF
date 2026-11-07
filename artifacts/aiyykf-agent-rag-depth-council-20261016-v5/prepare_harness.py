from pathlib import Path

root = Path(__file__).resolve().parent
source = (root.parent / 'aiyykf-demo-design-council-20261016-v4' / 'council.py').read_text(encoding='utf-8')
old = "attachments = [PROJECT / 'artifacts' / 'aiyykf-direction-council-20261016-v3' / '最终建议与分歧记录.md']"
new = "attachments = [PROJECT / 'artifacts' / 'aiyykf-demo-design-council-20261016-v4' / '最终设计建议与分歧记录.md']"
assert source.count(old) == 1
source = source.replace(old, new).replace('AIYYKF RAG ChatBI design learning interview council', 'AIYYKF Agent vector database retrieval context interview depth')
target = root / 'council.py'
assert not target.exists()
target.write_text(source, encoding='utf-8')
print('Prepared isolated discussion harness; no product changes')
