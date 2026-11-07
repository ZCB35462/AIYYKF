from pathlib import Path
root=Path(__file__).resolve().parent
source=(root.parent/'aiyykf-rpa-learning-environment-council-20261017-v10'/'council.py').read_text(encoding='utf-8')
old="attachments = [ROOT / 'inputs' / n for n in base.NAMES] + [PROJECT / 'artifacts' / 'aiyykf-decision-closure-council-20261016-v9' / '剩余分歧最终定案.md']"
new="attachments = [PROJECT / 'artifacts' / folder / name for folder, name in [('aiyykf-decision-closure-council-20261016-v9', '剩余分歧最终定案.md'), ('aiyykf-scope-expansion-council-20261016-v8', '最终扩展蓝图与分歧记录.md')]]"
assert source.count(old)==1
source=source.replace(old,new)
source=source.replace('AIYYKF Yingdao RPA source connector learning interview local environment','AIYYKF AI application developer learning demo evidence interview only')
target=root/'council.py'
assert not target.exists()
target.write_text(source,encoding='utf-8')
print('Prepared AI-app-only learning council with current design history attachments')
