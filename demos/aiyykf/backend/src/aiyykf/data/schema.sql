-- AIYYKF event schema (T03 core + review fix C1: region for scope enforcement).
-- Amounts in cents; quantities in units.

CREATE TABLE IF NOT EXISTS inventory_events (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL CHECK (
        event_type IN (
            'receipt', 'fulfillment', 'return_receipt', 'supplier_return',
            'count_loss', 'damage', 'transfer_out', 'transfer_in'
        )
    ),
    sku_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK (qty >= 0),
    occurred_at TEXT NOT NULL,
    source_ref TEXT,
    region_code TEXT NOT NULL DEFAULT 'CN-ALL'
);

CREATE TABLE IF NOT EXISTS cash_events (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL CHECK (event_type IN ('payment', 'refund')),
    amount_cent INTEGER NOT NULL CHECK (amount_cent >= 0),
    occurred_at TEXT NOT NULL,
    source_ref TEXT,
    region_code TEXT NOT NULL DEFAULT 'CN-ALL',
    channel TEXT NOT NULL DEFAULT 'all' CHECK (channel IN ('online', 'offline', 'all')),
    branch_code TEXT NOT NULL DEFAULT 'ALL',
    store_code TEXT NOT NULL DEFAULT 'ALL',
    sku_code TEXT NOT NULL DEFAULT 'ALL'
);

-- 维度表（2026-10-24 扩充）：事实表存编码，维度表存中文名，编译器 LEFT JOIN 取中文。
-- 缺维度行的编码经 COALESCE 原样透出，老数据不破。
CREATE TABLE IF NOT EXISTS dim_region (
    region_code TEXT PRIMARY KEY,
    region_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_branch (
    branch_code TEXT PRIMARY KEY,
    branch_name TEXT NOT NULL,
    region_code TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_store (
    store_code TEXT PRIMARY KEY,
    store_name TEXT NOT NULL,
    branch_code TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_sku (
    sku_code TEXT PRIMARY KEY,
    sku_name TEXT NOT NULL,
    category_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dataset_manifest (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- 查询计划索引（P2-10，Cube 预聚合思路的轻量替代）：
-- 期间过滤是所有查询的主路径；维度分组列次之
CREATE INDEX IF NOT EXISTS idx_cash_occurred ON cash_events(occurred_at);
CREATE INDEX IF NOT EXISTS idx_cash_channel ON cash_events(channel);
CREATE INDEX IF NOT EXISTS idx_cash_region ON cash_events(region_code);
CREATE INDEX IF NOT EXISTS idx_inv_occurred ON inventory_events(occurred_at);
