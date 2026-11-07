"""Verify visual asset files/links and record concurrent source changes, not product behavior."""
import hashlib
import json
from pathlib import Path
import re
import struct

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
load = lambda name: json.loads((HERE / name).read_text(encoding='utf-8'))
digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
manifest = load('manifest.json')
images = manifest['final_images']
assert len(images) == 14
assert [im['file'][:2] for im in images] == [f'{n:02d}' for n in range(1, 15)]
assert sorted(p.name for p in HERE.glob('*.png')) == sorted(im['file'] for im in images)
assert len({im['sha256'] for im in images}) == 14
for im in images:
    target = HERE / im['file']
    data = target.read_bytes()
    assert data[:8] == b'\x89PNG\r\n\x1a\n', im['file']
    width, height = struct.unpack('>II', data[16:24])
    assert (width, height) == (im['width'], im['height'])
    assert width >= 1400 and height >= 900 and 1.25 <= width / height <= 1.8
    assert digest(target) == im['sha256'] == digest((HERE / im['source']).resolve())

primary = [im for im in images if im['view'] == '主页面']
assert len(primary) == len({im['route'] for im in primary}) == 12
assert len([im for im in images if im['view'] == '重点状态']) == 2
assert images[2]['file'] == '03-admin-feedback.png'
assert images[2]['source'] == 'drafts/11-feedback-admin-v2.png'
assert digest(HERE / images[2]['file']) != digest(PROJECT / 'artifacts/ui-concepts-v1/03-admin-v2.png')
assert images[0]['sha256'] == digest(PROJECT / 'artifacts/ui-concepts-v1/01-analysis.png')
assert images[1]['sha256'] == digest(PROJECT / 'artifacts/ui-concepts-v1/02-knowledge.png')
assert len(list((HERE / 'drafts').glob('*.png'))) == 20

plan = PROJECT / 'docs/superpowers/plans/2026-10-17-aiyykf/04-界面与交互实施计划.md'
master = plan.with_name('00-实施总计划.md')
plan_text = plan.read_text(encoding='utf-8')
route_rows = [line for line in plan_text.splitlines() if re.match(r'^\|`/', line)]
assert len(route_rows) == 12
assert all(line.count('|') == 6 for line in route_rows)
assert {re.match(r'^\|`([^`]+)`', line).group(1) for line in route_rows} == {im['route'] for im in primary}
embedded = re.findall(r'!\[[^\]]*\]\((<[^>]+>|[^)]+)\)', plan_text)
assert len(embedded) == 14
assert {Path(link.strip('<>')).name for link in embedded} == {im['file'] for im in images}

doc_checks = []
for path in (HERE / 'README.md', HERE / 'consistency-review.md', plan, master):
    text = path.read_text(encoding='utf-8')
    assert sum(line.startswith('```') for line in text.splitlines()) % 2 == 0, path
    links = re.findall(r'\]\((<[^>]+>|[^)]+)\)', text)
    local_count = 0
    for link in links:
        link = link.strip('<>')
        if link.startswith(('https://', 'http://', '#')):
            continue
        target = Path(link) if re.match(r'^[A-Za-z]:[/\\]', link) else path.parent / link
        if target.name == 'validation.json':
            continue
        assert target.is_file(), (str(path), link)
        local_count += 1
    doc_checks.append({'file': str(path.relative_to(PROJECT)), 'local_links': local_count,
                       'balanced_fences': True, 'sha256': digest(path)})

records = load('generation-records.json')
assert len(records) == manifest['initial_requests'] == 12
assert sum(r['refined'] for r in records) + sum(bool(r.get('additional_refinement')) for r in records) == 8
assert all((HERE / r['initial_archived']).is_file() and (HERE / r['canonical_file']).is_file() for r in records)

baseline = load('source-baseline.json')
changed, preserved = [], []
for rel, sha in baseline['protected'].items():
    path = PROJECT / rel
    (preserved if path.is_file() and digest(path) == sha else changed).append(rel)
changed_originals = [rel for rel in changed if Path(rel).parts[:2] == ('artifacts', 'ui-concepts-v1')]
assert not changed_originals, changed_originals
concurrent_changes = [rel for rel in changed if Path(rel).parts[:2] == ('demos', 'aiyykf')]
assert len(changed) == len(concurrent_changes), changed

report = {
    'date': '2026-10-24', 'selected_images': 14, 'main_routes': 12, 'detail_states': 2,
    'continuous_numbering_01_to_14': True,
    '01_02_copied_unchanged': True, '03_uses_new_six_entry_admin_design': True,
    'initial_image_requests': 12, 'targeted_refinement_requests': 8, 'drafts_preserved': 20,
    'png_headers_dimensions_hashes_and_source_copies_verified': True,
    'documents': doc_checks, 'original_v1_assets_unchanged': True,
    'product_files_written_by_this_task': False,
    'product_hashes_unchanged': not concurrent_changes,
    'observed_concurrent_product_changes': concurrent_changes,
    'concurrent_changes_reverted': False,
    'visual_semantic_review': 'See consistency-review.md; model visual review, not automated OCR or pixel identity assertion',
    'product_tests_executed': False, 'live_product_screenshot_capture_performed': False,
}
(HERE / 'validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({
    'selected_images': 14, 'routes': 12, 'detail_states': 2,
    'includes_01_02_03': True, 'links_and_pngs_valid': True,
    'original_v1_assets_unchanged': True, 'observed_concurrent_product_changes': len(concurrent_changes),
    'product_tests_executed': False,
}, ensure_ascii=True))
