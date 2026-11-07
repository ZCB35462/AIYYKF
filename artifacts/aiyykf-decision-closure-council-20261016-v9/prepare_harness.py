from pathlib import Path
root = Path(__file__).resolve().parent
source = (root.parent / 'aiyykf-scope-expansion-council-20261016-v8' / 'council.py').read_text(encoding='utf-8')
old = "[PROJECT / 'artifacts' / 'aiyykf-interface-learning-council-20261016-v7' / '最终界面与成长设计建议.md']"
new = "[PROJECT / 'artifacts' / 'aiyykf-scope-expansion-council-20261016-v8' / name for name in ('最终扩展蓝图与分歧记录.md', 'codex-round8.md', 'mimo-round8.md')]"
assert source.count(old) == 1
source = source.replace(old,new)
source = source.replace('range(1, 11)', 'range(1, 5)').replace("result['request_attempts'] > 10", "result['request_attempts'] > 4")
source = source.replace('At most ten read-only MiMo demo-design discussion rounds.', 'Four focused read-only MiMo decision-closure rounds.')
source = source.replace('At most ten rounds are authorized', 'Four focused rounds are authorized in this pass')
source = source.replace('AIYYKF domain lifecycle policy corpus data generator agent configuration expansion', 'AIYYKF close generator anomaly runtime SQL design disagreements')
target = root / 'council.py'
assert not target.exists()
target.write_text(source,encoding='utf-8')
print('Prepared four-round read-only closure harness')
