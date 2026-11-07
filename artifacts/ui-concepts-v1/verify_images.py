import hashlib
import json
from pathlib import Path
import struct

root = Path(__file__).resolve().parent
project = root.parent.parent
images = []
for name in ['01-analysis.png', '02-knowledge.png', '03-admin-v2.png']:
    content = (root / name).read_bytes()
    assert content[:8] == b'\x89PNG\r\n\x1a\n'
    width, height = struct.unpack('>II', content[16:24])
    assert width >= 1200 and height >= 800
    images.append({'file': name, 'width': width, 'height': height, 'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()})
before = json.loads((root.parent / 'aiyykf-interface-learning-council-20261016-v7' / 'source-hashes.json').read_text(encoding='utf-8'))
files = list((project / '求职材料').glob('*')) + list((project / 'demos').rglob('*'))
after = {str(p.relative_to(project)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.is_file()}
assert before == after
report = {'generation': 'built-in image_gen', 'selected_images': images, 'source_files_unchanged': True, 'product_tests_executed': False, 'review': 'Visually inspected three mockups and made one targeted two-cell admin text correction'}
(root / 'image-manifest.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'selected_images': len(images), 'dimensions': [[i['width'], i['height']] for i in images], 'source_files_unchanged': True}, ensure_ascii=False))
