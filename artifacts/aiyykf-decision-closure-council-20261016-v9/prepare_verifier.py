from pathlib import Path
root = Path(__file__).resolve().parent
source = (root.parent / 'aiyykf-interface-learning-council-20261016-v7' / 'verify_artifacts.py').read_text(encoding='utf-8')
source = source.replace('round8-model-metadata.json','round4-model-metadata.json')
source = source.replace('range(1, 9)','range(1, 5)')
source = source.replace('all_sixteen_original_opinions_present','all_eight_original_opinions_present')
source = source.replace("proof['successful_assistant_messages'] == 8", "proof['successful_assistant_messages'] == 4")
source = source.replace("source['request_attempts'] == 8", "source['request_attempts'] == 4")
old = "documents = ['最终界面与成长设计建议.md', '页面清单与文字线框.md', '纠错持续改进机制.md', '演示验收与面试追问.md', '官方资料核对摘要.md']"
new = "documents = ['剩余分歧最终定案.md', '四项默认与验收草案.md', '官方机制核对.md']"
assert source.count(old) == 1
source = source.replace(old,new).replace("'verified_rounds': 8, 'original_opinions': 16", "'verified_rounds': 4, 'original_opinions': 8")
target = root / 'verify_artifacts.py'
assert not target.exists()
target.write_text(source,encoding='utf-8')
print('Prepared four-round provenance/document verifier')
