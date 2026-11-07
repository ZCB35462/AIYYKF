from pathlib import Path
root=Path(__file__).resolve().parent
source=(root.parent/'aiyykf-interface-learning-council-20261016-v7'/'verify_artifacts.py').read_text(encoding='utf-8')
source=source.replace('round8-model-metadata.json','round6-model-metadata.json').replace('range(1, 9)','range(1, 7)')
source=source.replace('all_sixteen_original_opinions_present','all_twelve_original_opinions_present')
source=source.replace("proof['successful_assistant_messages'] == 8","proof['successful_assistant_messages'] == 6")
source=source.replace("source['request_attempts'] == 8","source['request_attempts'] == 6")
old="documents = ['最终界面与成长设计建议.md', '页面清单与文字线框.md', '纠错持续改进机制.md', '演示验收与面试追问.md', '官方资料核对摘要.md']"
new="documents = ['影刀接入学习与环境最终建议.md', '影刀采集接入与验收设计.md', '学习路径与面试能力矩阵.md', '环境软件清单与准备顺序.md', '官方资料与证据边界.md']"
assert source.count(old)==1
source=source.replace(old,new).replace("'verified_rounds': 8, 'original_opinions': 16","'verified_rounds': 6, 'original_opinions': 12")
needle="source = load('project-verification.json')"
extra="""environment = load('environment-snapshot.json')
assert environment['checked_on'] == '2026-10-17'
assert environment['docker']['server_connected'] is False
assert environment['yingdao']['runtime_verified'] is False
assert environment['project_environment']['product_installed_or_tested'] is False
assert environment['timezone_lookup']['Asia_Shanghai_lookup'] is True
"""
assert source.count(needle)==1
source=source.replace(needle,extra+'\n'+needle)
target=root/'verify_artifacts.py'
assert not target.exists()
target.write_text(source,encoding='utf-8')
print('Prepared six-round document/provenance verifier')
