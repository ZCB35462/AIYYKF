from pathlib import Path
root = Path(__file__).resolve().parent
source = (root.parent / 'aiyykf-interface-learning-council-20261016-v7' / 'verify_artifacts.py').read_text(encoding='utf-8')
old = "documents = ['最终界面与成长设计建议.md', '页面清单与文字线框.md', '纠错持续改进机制.md', '演示验收与面试追问.md', '官方资料核对摘要.md']"
new = "documents = ['最终扩展蓝图与分歧记录.md', '全渠道零售业务与制度蓝图.md', 'Agent配置与新增页面设计.md', '数据生成器与场景验收.md', '发散功能池与首版边界.md', '官方参考与证据边界.md']"
assert source.count(old) == 1
source = source.replace(old, new)
extra = '''# Only checks arithmetic printed in the design, not generated data or product code.
toy_text = (root / '数据生成器与场景验收.md').read_text(encoding='utf-8')
expected_totals = {'0': 10, '1': 20, '2': 20, '3': 20, '4': 20, '5': 17, '6a': 18, '6b': 18, '7': 18, '8': 16, '9': 15, '10': 14}
seen = {}
for line in toy_text.splitlines():
    cells = line.split('|')
    if len(cells) >= 9 and cells[1] in expected_totals:
        values = [int(cell) for cell in cells[3:7]]
        assert all(value >= 0 for value in values)
        seen[cells[1]] = sum(values)
assert seen == expected_totals, seen
cash = re.search(r'资金(\\d+)−(\\d+)＝(\\d+)元', toy_text)
assert cash and int(cash[1]) - int(cash[2]) == int(cash[3])

'''
assert source.count("source = load('project-verification.json')") == 1
source = source.replace("source = load('project-verification.json')", extra + "source = load('project-verification.json')")
source = source.replace("'product_tests_executed': False", "'illustrative_document_arithmetic_checked': True, 'product_tests_executed': False")
target = root / 'verify_artifacts.py'
assert not target.exists()
target.write_text(source, encoding='utf-8')
print('Prepared document and provenance verifier')
