from pathlib import Path
root = Path(__file__).resolve().parent
source = (root.parent / 'aiyykf-scope-expansion-council-20261016-v8' / 'council.py').read_text(encoding='utf-8')
old = "'aiyykf-interface-learning-council-20261016-v7' / '最终界面与成长设计建议.md'"
new = "'aiyykf-decision-closure-council-20261016-v9' / '剩余分歧最终定案.md'"
assert source.count(old) == 1
source = source.replace(old,new).replace('range(1, 11)','range(1, 7)').replace("result['request_attempts'] > 10","result['request_attempts'] > 6")
source = source.replace('At most ten rounds are authorized','Six rounds in this focused review')
source = source.replace('AIYYKF domain lifecycle policy corpus data generator agent configuration expansion','AIYYKF Yingdao RPA source connector learning interview local environment')
target=root/'council.py'
assert not target.exists()
target.write_text(source,encoding='utf-8')
print('Prepared six-round read-only RPA/learning/environment council')
