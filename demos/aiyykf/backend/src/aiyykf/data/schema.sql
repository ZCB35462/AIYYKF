-- AIYYKF event schema (T03 core + review fix C1: region for scope enforcement).
-- Amounts in cents; quantities in units.
--
-- T40 adds the four warehouse layers. The layering is the point of the change:
-- the caliber (口径) has exactly one home, and the Agent reads only the last one.
--
--   ods_  原始事件层  贴源事件流，不做业务加工。可重放、可追溯原始事实。
--   dwd_  明细事实层  清洗 + 标准化 + 维度退化。口径第一次落地的地方。
--   dws_  轻度汇总层  按 (业务日期 × 维度) 预聚合。对应"主题数据集/预聚合"。
--   ads_  应用指标层  口径唯一出口。Agent 只读这一层。
--
-- The original flat tables (cash_events / inventory_events) are kept: they are
-- the ODS source of truth that older datasets (toy-v1, S01-S10) still use, and
-- the compiler falls back to them when a dataset has no ads_ tables yet.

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

-- =====================================================================
-- ODS — 原始事件层：贴源事件流
-- 职责：可重放、可追溯原始事实。这一层不做任何业务判断。
-- =====================================================================

CREATE TABLE IF NOT EXISTS ods_cash_events (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    amount_cent INTEGER NOT NULL,
    occurred_at TEXT NOT NULL,
    source_ref TEXT,
    region_code TEXT NOT NULL DEFAULT 'CN-ALL',
    channel TEXT NOT NULL DEFAULT 'all',
    branch_code TEXT NOT NULL DEFAULT 'ALL',
    store_code TEXT NOT NULL DEFAULT 'ALL',
    sku_code TEXT NOT NULL DEFAULT 'ALL',
    -- 贴源元数据：重放与追溯靠它
    ingest_ts TEXT NOT NULL,
    source_system TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ods_inventory_events (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    qty INTEGER NOT NULL,
    occurred_at TEXT NOT NULL,
    source_ref TEXT,
    region_code TEXT NOT NULL DEFAULT 'CN-ALL',
    ingest_ts TEXT NOT NULL,
    source_system TEXT NOT NULL
);

-- =====================================================================
-- DWD — 明细事实层：清洗 + 标准化 + 维度退化
-- 职责：口径第一次落地的地方。business_date 是统一分区键。
-- attributed_period 是退款归属期 —— 口径变更的唯一注入点（T32 挂这里）。
-- =====================================================================

CREATE TABLE IF NOT EXISTS dwd_cash_fact (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    amount_cent INTEGER NOT NULL,
    -- 分区键：所有事实表统一按业务日期分区
    business_date TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    source_ref TEXT,
    region_code TEXT NOT NULL DEFAULT 'CN-ALL',
    channel TEXT NOT NULL DEFAULT 'all',
    branch_code TEXT NOT NULL DEFAULT 'ALL',
    store_code TEXT NOT NULL DEFAULT 'ALL',
    sku_code TEXT NOT NULL DEFAULT 'ALL',
    -- 归属期与归属日：口径点在 DWD 落定。
    -- 默认按发生期/发生日归属；改成按支付期/支付日归属时，
    -- 只需改口径规则重跑 DWD→ADS，明细行数不变。
    attributed_period TEXT NOT NULL,
    attributed_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dwd_inventory_fact (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    qty INTEGER NOT NULL,
    business_date TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    source_ref TEXT,
    region_code TEXT NOT NULL DEFAULT 'CN-ALL',
    attributed_period TEXT NOT NULL
);

-- =====================================================================
-- DWS — 轻度汇总层：按 (业务日期 × 维度) 预聚合
-- 职责：减少重复扫描，是"查询计划索引"思路的正式化。
-- 每个 (业务日期 × 维度组合 × 指标) 一行。
-- =====================================================================

CREATE TABLE IF NOT EXISTS dws_cash_daily_dim (
    business_date TEXT NOT NULL,
    region_code TEXT NOT NULL,
    channel TEXT NOT NULL,
    branch_code TEXT NOT NULL,
    store_code TEXT NOT NULL,
    sku_code TEXT NOT NULL,
    metric_id TEXT NOT NULL,
    metric_value INTEGER NOT NULL,
    event_count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS dws_inventory_daily_dim (
    business_date TEXT NOT NULL,
    region_code TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    metric_id TEXT NOT NULL,
    metric_value INTEGER NOT NULL,
    event_count INTEGER NOT NULL
);

-- =====================================================================
-- ADS — 应用指标层：口径唯一出口
-- 职责：Agent 只读这一层。编译器生成的 SQL 只出现 ads_ 表名。
-- caliber_version 记录这条口径是按哪一版算出来的（T32 挂这里）。
-- =====================================================================

CREATE TABLE IF NOT EXISTS ads_cash_metric (
    metric_id TEXT NOT NULL,
    business_date TEXT NOT NULL,
    region_code TEXT NOT NULL,
    channel TEXT NOT NULL,
    branch_code TEXT NOT NULL,
    store_code TEXT NOT NULL,
    sku_code TEXT NOT NULL,
    metric_value INTEGER NOT NULL,
    event_count INTEGER NOT NULL,
    caliber_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ads_inventory_metric (
    metric_id TEXT NOT NULL,
    business_date TEXT NOT NULL,
    region_code TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    metric_value INTEGER NOT NULL,
    event_count INTEGER NOT NULL,
    caliber_version TEXT NOT NULL
);

-- ODS 维度来源表：与 dim_* 同列，承载生成器现有种子行；dim_* 由 build_dimensions 生成。
CREATE TABLE IF NOT EXISTS ods_dim_region (
    region_code TEXT PRIMARY KEY,
    region_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ods_dim_branch (
    branch_code TEXT PRIMARY KEY,
    branch_name TEXT NOT NULL,
    region_code TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ods_dim_store (
    store_code TEXT PRIMARY KEY,
    store_name TEXT NOT NULL,
    branch_code TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ods_dim_sku (
    sku_code TEXT PRIMARY KEY,
    sku_name TEXT NOT NULL,
    category_name TEXT NOT NULL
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

-- 四层各自的查询路径索引：分区键 + 维度分组列
CREATE INDEX IF NOT EXISTS idx_ods_cash_occurred ON ods_cash_events(occurred_at);
CREATE INDEX IF NOT EXISTS idx_ods_cash_ref ON ods_cash_events(source_ref);
CREATE INDEX IF NOT EXISTS idx_ods_inv_occurred ON ods_inventory_events(occurred_at);
CREATE INDEX IF NOT EXISTS idx_dwd_cash_bizdate ON dwd_cash_fact(business_date);
CREATE INDEX IF NOT EXISTS idx_dwd_cash_region ON dwd_cash_fact(region_code);
CREATE INDEX IF NOT EXISTS idx_dwd_cash_attr ON dwd_cash_fact(attributed_period);
CREATE INDEX IF NOT EXISTS idx_dwd_inv_bizdate ON dwd_inventory_fact(business_date);
CREATE INDEX IF NOT EXISTS idx_dws_cash_date ON dws_cash_daily_dim(business_date);
CREATE INDEX IF NOT EXISTS idx_dws_cash_metric ON dws_cash_daily_dim(metric_id);
CREATE INDEX IF NOT EXISTS idx_dws_inv_date ON dws_inventory_daily_dim(business_date);
CREATE INDEX IF NOT EXISTS idx_dws_inv_metric ON dws_inventory_daily_dim(metric_id);
CREATE INDEX IF NOT EXISTS idx_ads_cash_metric ON ads_cash_metric(metric_id);
CREATE INDEX IF NOT EXISTS idx_ads_cash_date ON ads_cash_metric(business_date);
CREATE INDEX IF NOT EXISTS idx_ads_cash_region ON ads_cash_metric(region_code);
CREATE INDEX IF NOT EXISTS idx_ads_inv_metric ON ads_inventory_metric(metric_id);
CREATE INDEX IF NOT EXISTS idx_ads_inv_date ON ads_inventory_metric(business_date);

-- =====================================================================
-- DM — 消费视图层（D0 Task 2）：ChatBI 的唯一数据消费入口
-- 职责：把 ADS/DWD 的物理实现挡在视图后面；ChatBI SQL 只允许出现 dm_ 视图名。
-- 两张现金视图分别聚合：M01/M04 只进 dm_payment_daily、M02 只进 dm_refund_daily；
-- M03（净收款 = M01 − M02）由程序派生，这里不伪造第三份事实。
-- 创建时机：完整加工成功后由 data/dm_views.create_dm_views 应用本段；
-- 旧库只在隔离候选副本上创建并验证，活动库绝不修改。
-- 下方标记行之间的语句由 dm_views.py 提取执行，
-- 生成器建表阶段不执行本段 —— 视图存在不等于数据已加工。
-- =====================================================================
-- DM-VIEWS-BEGIN

CREATE VIEW IF NOT EXISTS dm_payment_daily AS
SELECT business_date, region_code, channel, branch_code, store_code, sku_code,
       metric_id, metric_value, event_count, caliber_version
FROM ads_cash_metric
WHERE metric_id IN ('M01', 'M04');

CREATE VIEW IF NOT EXISTS dm_refund_daily AS
SELECT business_date, region_code, channel, branch_code, store_code, sku_code,
       metric_id, metric_value, event_count, caliber_version
FROM ads_cash_metric
WHERE metric_id = 'M02';

CREATE VIEW IF NOT EXISTS dm_inventory_metric AS
SELECT business_date, region_code, sku_id, location_id,
       metric_id, metric_value, event_count, caliber_version
FROM ads_inventory_metric;

CREATE VIEW IF NOT EXISTS dm_inventory_snapshot_events AS
SELECT event_id, event_type, sku_id, location_id, qty,
       business_date, occurred_at, source_ref, region_code, attributed_period
FROM dwd_inventory_fact;

CREATE VIEW IF NOT EXISTS dm_cash_records AS
SELECT event_id, event_type, amount_cent, source_ref,
       business_date, occurred_at, region_code, channel, branch_code, store_code,
       sku_code, attributed_period, attributed_date
FROM dwd_cash_fact;
-- DM-VIEWS-END
