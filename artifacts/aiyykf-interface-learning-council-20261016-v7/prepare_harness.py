from pathlib import Path

root = Path(__file__).resolve().parent
previous = root.parent / 'aiyykf-business-product-council-20261016-v6'
source = (previous / 'council.py').read_text(encoding='utf-8')
source = source.replace("names = [f'round{number}-instructions.txt', 'GitHub研究摘要.md']", "names = [f'round{number}-instructions.txt', '00-context.md']")
source = source.replace("attachments = [ROOT / 'inputs' / n for n in base.NAMES]", "attachments = [ROOT / 'inputs' / n for n in base.NAMES] + [PROJECT / 'artifacts' / 'aiyykf-business-product-council-20261016-v6' / '最终产品设计与分歧记录.md']")
source = source.replace("    elif number == 2:\n        attachments = [PROJECT / 'artifacts' / 'aiyykf-agent-rag-depth-council-20261016-v5' / '最终设计建议与分歧记录.md']\n", "")
source = source.replace('AIYYKF business user AI analytics knowledge product GitHub research', 'AIYYKF business admin interfaces verified feedback improvement design')
target = root / 'council.py'
assert not target.exists()
target.write_text(source, encoding='utf-8')
print('Prepared isolated discussion harness; no product code written')
