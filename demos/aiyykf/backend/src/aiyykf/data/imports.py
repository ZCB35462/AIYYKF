"""Fixed CSV contract import. Only a fresh candidate is ever written."""
from __future__ import annotations

import csv
import io
import re
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .dm_views import create_dm_views, table_schema_sql, validate_dm_views

CONTRACT = {
    'cash_events': 'event_id,event_type,amount_cent,occurred_at,source_ref,region_code,channel,branch_code,store_code,sku_code',
    'dim_region': 'region_code,region_name',
    'dim_branch': 'branch_code,branch_name,region_code',
    'dim_store': 'store_code,store_name,branch_code',
    'inventory_events': 'event_id,event_type,sku_id,location_id,qty,occurred_at,source_ref,region_code',
    'dim_sku': 'sku_code,sku_name,category_name',
    'dim_location': 'location_code,location_name,region_code',
}
REQUIRED = set(list(CONTRACT)[:4])
INVENTORY = set(CONTRACT) - REQUIRED
MAX_UPLOAD = 8 * 1024 * 1024


def template_package() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
        for table, columns in CONTRACT.items():
            archive.writestr(table + '.csv', ('\ufeff' + columns + '\n').encode())
    return out.getvalue()


def import_package(payload: bytes, destination: Path) -> dict:
    errors, rows = [], {}
    def error(file, row, field, message):
        if len(errors) < 100:
            errors.append({'file': file, 'row': row, 'field': field, 'message': message})
    try:
        if len(payload) > MAX_UPLOAD:
            raise ValueError('文件超过8MB，请缩小数据包')
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            names = archive.namelist()
            if len(names) > len(CONTRACT) or len(set(names)) != len(names):
                raise ValueError('数据包含重复文件或文件过多')
            if any(n not in {t + '.csv' for t in CONTRACT} for n in names):
                raise ValueError('只接受模板内的CSV文件，文件需直接放在ZIP根目录')
            if sum(i.file_size for i in archive.infolist()) > 32 * 1024 * 1024:
                raise ValueError('解压后超过32MB，请缩小数据包')
            tables = {n[:-4] for n in names}
            missing = REQUIRED - tables
            if missing:
                raise ValueError('缺少必需文件：' + ', '.join(sorted(t + '.csv' for t in missing)))
            if tables & INVENTORY and not INVENTORY <= tables:
                raise ValueError('库存数据必须同时提供inventory_events、dim_sku、dim_location三个文件')
            for table in tables:
                name = table + '.csv'
                reader = csv.DictReader(io.StringIO(archive.read(name).decode('utf-8-sig'), newline=''))
                fields = CONTRACT[table].split(',')
                accepted_fields = [fields]
                if table == 'cash_events':
                    accepted_fields.append([field for field in fields if field != 'sku_code'])
                matched = next(
                    (
                        candidate for candidate in accepted_fields
                        if reader.fieldnames
                        and set(reader.fieldnames) == set(candidate)
                        and len(reader.fieldnames) == len(candidate)
                    ),
                    None,
                )
                if matched is None:
                    for field in set(fields) - set(reader.fieldnames or []):
                        error(name, 1, field, '缺少必需列，请按模板补齐')
                    if not errors:
                        error(name, 1, 'header', '表头需与模板一致，不接受额外列或重复列')
                    continue
                rows[table], keys = [], set()
                for line, row in enumerate(reader, 2):
                    if line > 100001:
                        raise ValueError('单个文件超过10万行，请缩小数据包')
                    if None in row or any(v is None for v in row.values()):
                        error(name, line, 'row', '列数与表头不一致，请检查引号和分隔符')
                        continue
                    row = {k: v.strip() for k, v in row.items()}
                    if table == 'cash_events' and 'sku_code' not in row:
                        row['sku_code'] = 'ALL'
                    for field, value in row.items():
                        if not value:
                            error(name, line, field, '不能为空，请补齐原始值')
                    key = row[fields[0]]
                    if key in keys:
                        error(name, line, fields[0], '编码重复，请核对原始数据；不会自动去重')
                    keys.add(key)
                    for field in ('amount_cent', 'qty'):
                        if field in row:
                            if not re.fullmatch(r'\d{1,15}', row[field]):
                                error(name, line, field, '必须为非负整数；金额单位为分')
                            else:
                                row[field] = int(row[field])
                    if 'occurred_at' in row:
                        try:
                            when = datetime.fromisoformat(row['occurred_at'].replace('Z', '+00:00'))
                            if when.tzinfo:
                                when = when.astimezone(ZoneInfo('Asia/Shanghai'))
                            row['occurred_at'] = when.replace(tzinfo=None).isoformat(sep=' ', timespec='seconds')
                        except ValueError:
                            error(name, line, 'occurred_at', '日期时间无效，请使用ISO日期时间')
                    if table == 'cash_events':
                        if row['event_type'] not in {'payment', 'refund'}:
                            error(name, line, 'event_type', '仅支持payment或refund')
                        if row['channel'] not in {'online', 'offline', 'all'}:
                            error(name, line, 'channel', '仅支持online、offline或all')
                    if table == 'inventory_events' and row['event_type'] not in {'receipt', 'fulfillment', 'return_receipt', 'supplier_return', 'count_loss', 'damage', 'transfer_out', 'transfer_in'}:
                        error(name, line, 'event_type', '库存事件类型不在模板契约内')
                    rows[table].append((line, row))
    except (ValueError, UnicodeError, zipfile.BadZipFile, RuntimeError, csv.Error, OSError) as exc:
        error('package.zip', 1, 'file', str(exc))
    if errors:
        return {'ok': False, 'errors': errors, 'errors_limited': len(errors) == 100}
    regions = {r['region_code'] for _, r in rows['dim_region']}
    branches = {r['branch_code']: r['region_code'] for _, r in rows['dim_branch']}
    stores = {r['store_code']: r['branch_code'] for _, r in rows['dim_store']}
    skus = {r['sku_code'] for _, r in rows.get('dim_sku', [])}
    locations = {r['location_code']: r['region_code'] for _, r in rows.get('dim_location', [])}
    for table, entries in rows.items():
        for line, row in entries:
            if 'region_code' in row and row['region_code'] not in regions:
                error(table + '.csv', line, 'region_code', '地区不存在，请补齐dim_region')
            if 'branch_code' in row and table != 'dim_branch' and row['branch_code'] != 'ALL' and row['branch_code'] not in branches:
                error(table + '.csv', line, 'branch_code', '分公司不存在，请补齐dim_branch')
            if table == 'cash_events':
                if branches.get(row['branch_code']) != row['region_code']:
                    error(table + '.csv', line, 'region_code', '地区与分公司不一致，请核对归属')
                if row['store_code'] != 'ALL' and stores.get(row['store_code']) != row['branch_code']:
                    error(table + '.csv', line, 'store_code', '门店与分公司不一致，请核对归属')
            if table == 'inventory_events':
                if row['sku_id'] not in skus:
                    error(table + '.csv', line, 'sku_id', '商品不存在，请补齐dim_sku')
                if locations.get(row['location_id']) != row['region_code']:
                    error(table + '.csv', line, 'location_id', '地点不存在或地区不一致，请补齐dim_location')
    if not rows['cash_events']:
        error('cash_events.csv', 2, 'event_id', '至少需要一条现金事件，空模板不能启用')
    if errors:
        return {'ok': False, 'errors': errors, 'errors_limited': len(errors) == 100}
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    db = destination / 'business.sqlite'
    with db.open('xb'):
        pass
    try:
        with sqlite3.connect(db) as conn:
            conn.executescript(table_schema_sql())
            conn.execute('CREATE TABLE dim_location(location_code TEXT PRIMARY KEY,location_name TEXT NOT NULL,region_code TEXT NOT NULL)')
            for table, entries in rows.items():
                columns = CONTRACT[table].split(',')
                conn.executemany(f"INSERT INTO {table}({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})", [tuple(row[c] for c in columns) for _, row in entries])
            create_dm_views(conn)
            problems = validate_dm_views(conn)
            if problems:
                raise ValueError('; '.join(problems))
            data_cutoff = max(
                (row['occurred_at'][:10] for _, row in rows['cash_events']),
                default='',
            )
            manifest = {'source_type': 'csv_upload', 'is_demo': 'false', 'contract_version': 'cash-csv-v1',
                'imported_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
                'data_cutoff': data_cutoff}
            conn.executemany('INSERT OR REPLACE INTO dataset_manifest(key,value) VALUES (?,?)', manifest.items())
            cash = conn.execute("SELECT count(*),sum(CASE WHEN event_type='payment' THEN amount_cent ELSE 0 END),sum(CASE WHEN event_type='refund' THEN amount_cent ELSE 0 END),min(attributed_date),max(attributed_date) FROM dm_cash").fetchone()
            assert cash[0] == len(rows['cash_events']), 'DM row count mismatch'
        return {'ok': True, 'errors': [], 'cash': {'rows': cash[0], 'payment_cent': cash[1], 'refund_cent': cash[2], 'net_cent': cash[1]-cash[2]},
            'coverage': {'start': cash[3], 'end': cash[4]}, 'inventory_rows': len(rows.get('inventory_events', [])), 'imported_at': manifest['imported_at']}
    except Exception:
        db.unlink(missing_ok=True)
        raise
