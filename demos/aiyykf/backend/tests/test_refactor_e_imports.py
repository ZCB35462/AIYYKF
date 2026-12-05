import csv
import io
import sqlite3
import zipfile

import pytest


def package(**overrides):
    files = {
        'dim_region.csv': 'region_code,region_name\nCN-EAST,华东\n',
        'dim_branch.csv': 'branch_code,branch_name,region_code\nb,分公司,CN-EAST\n',
        'dim_store.csv': 'store_code,store_name,branch_code\ns,门店,b\n',
        'cash_events.csv': 'event_id,event_type,amount_cent,occurred_at,source_ref,region_code,channel,branch_code,store_code\np,payment,10000,2026-02-01T16:30:00Z,o1,CN-EAST,online,b,s\nr,refund,1200,2026-02-03 09:00:00,o1,CN-EAST,online,b,s\n',
    }
    files.update(overrides)
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        for name, value in files.items():
            if value is not None:
                archive.writestr(zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)), value.encode('utf-8-sig'))
    return out.getvalue()


def test_valid_cash_package_has_exact_totals_shanghai_dates_and_dm(tmp_path):
    from aiyykf.data.imports import import_package
    report = import_package(package(), tmp_path / 'candidate')
    assert report['ok']
    assert report['cash'] == {'rows': 2, 'payment_cent': 10000, 'refund_cent': 1200, 'net_cent': 8800}
    assert report['coverage'] == {'start': '2026-02-02', 'end': '2026-02-03'}
    with sqlite3.connect(tmp_path / 'candidate/business.sqlite') as conn:
        assert conn.execute("SELECT attributed_date FROM dm_cash WHERE event_id='p'").fetchone()[0] == '2026-02-02'
        manifest = dict(conn.execute('SELECT key,value FROM dataset_manifest'))
        assert manifest['source_type'] == 'csv_upload'
        assert manifest['is_demo'] == 'false'


@pytest.mark.parametrize('value,expected', [
    ('event_id,event_type,amount_cent,occurred_at,source_ref,region_code,channel,branch_code,store_code\np,payment,1.5,2026-02-01,o,CN-EAST,online,b,s\n', 'amount_cent'),
    ('event_id,event_type,amount_cent,occurred_at,source_ref,region_code,channel,branch_code,store_code\np,payment,100,2026-02-01,o,CN-WEST,online,b,s\n', 'region_code'),
    ('event_id,event_type,amount_cent,occurred_at,source_ref,region_code,channel,branch_code,store_code\np,payment,100,wrong,o,CN-EAST,online,b,s\n', 'occurred_at'),
    ('event_id,event_type,occurred_at\np,payment,2026-02-01\n', 'amount_cent'),
])
def test_bad_rows_block_entire_candidate_with_file_row_and_field(tmp_path, value, expected):
    from aiyykf.data.imports import import_package
    report = import_package(package(**{'cash_events.csv': value}), tmp_path / 'candidate')
    assert not report['ok']
    assert any(e['file'] == 'cash_events.csv' and e['row'] >= 1 and e['field'] == expected for e in report['errors'])
    assert not (tmp_path / 'candidate/business.sqlite').exists()


def test_path_duplicate_and_missing_files_are_rejected(tmp_path):
    from aiyykf.data.imports import import_package
    for payload in (package(**{'../secret.csv': 'x'}), package(**{'dim_region.csv': None})):
        result = import_package(payload, tmp_path / 'candidate')
        assert not result['ok']
    assert not (tmp_path / 'secret.csv').exists()


def test_duplicate_events_are_not_silently_deduplicated(tmp_path):
    from aiyykf.data.imports import import_package
    source = 'event_id,event_type,amount_cent,occurred_at,source_ref,region_code,channel,branch_code,store_code\np,payment,100,2026-02-01,o,CN-EAST,online,b,s\np,payment,100,2026-02-01,o,CN-EAST,online,b,s\n'
    result = import_package(package(**{'cash_events.csv': source}), tmp_path / 'candidate')
    assert not result['ok']
    assert any(e['row'] == 3 and e['field'] == 'event_id' for e in result['errors'])


def test_template_is_a_real_parseable_empty_contract(tmp_path):
    from aiyykf.data.imports import template_package, import_package
    with zipfile.ZipFile(io.BytesIO(template_package())) as archive:
        assert 'cash_events.csv' in archive.namelist()
        header = next(csv.reader(io.StringIO(archive.read('cash_events.csv').decode('utf-8-sig'))))
        assert 'amount_cent' in header
        assert 'sku_code' in header
    assert not import_package(template_package(), tmp_path / 'empty')['ok']


def test_new_sku_header_and_all_store_placeholder_are_accepted(tmp_path):
    from aiyykf.data.imports import import_package
    source = (
        'event_id,event_type,amount_cent,occurred_at,source_ref,region_code,'
        'channel,branch_code,store_code,sku_code\n'
        'p,payment,10000,2026-02-01,o1,CN-EAST,online,b,ALL,SKU-A01\n'
    )
    report = import_package(package(**{'cash_events.csv': source}), tmp_path / 'candidate')
    assert report['ok'], report
