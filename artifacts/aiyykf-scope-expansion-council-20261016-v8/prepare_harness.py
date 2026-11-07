from pathlib import Path
root = Path(__file__).resolve().parent
source = (root.parent / 'aiyykf-interface-learning-council-20261016-v7' / 'council.py').read_text(encoding='utf-8')
source = source.replace("'aiyykf-business-product-council-20261016-v6' / '最终产品设计与分歧记录.md'", "'aiyykf-interface-learning-council-20261016-v7' / '最终界面与成长设计建议.md'")
source = source.replace('AIYYKF business admin interfaces verified feedback improvement design', 'AIYYKF domain lifecycle policy corpus data generator agent configuration expansion')
target = root / 'council.py'
assert not target.exists()
target.write_text(source, encoding='utf-8')
print('Read-only expansion council harness prepared')
