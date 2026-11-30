-- AIYYKF 数据底座 schema（计划 25 终态：明细宽表 + 口径定义 + 查询时聚合）。
-- Amounts in cents; quantities in units.
--
-- 形态：
--
--   cash_events / inventory_events  明细宽表（每主题一张）：一行一笔业务事件，
--                                   维度列拼在行上 —— 聚合自由、可下钻、可对拍
--   dim_*                          维度表：事实存编码，中文经 LEFT JOIN 透出
--   dm_                            DM 行级消费视图（DM-VIEWS-BEGIN/END 段）：
--                                   明细宽表的行级拷贝（裁列 + 计算列），**不聚合**
--                                   ChatBI 唯一数据入口；指标聚合由受控编译器
--                                   按指标目录的口径定义查询时生成（GROUP BY）
--
-- 口径的可执行形态在指标目录（computation + 结构化排除），不在库里；
-- 口径版本只按当前版出数，变更历史留在目录 versions。加工链与口径表已删。
-- 老模板数据集（toy-v1、S01-S10）只有事件表 —— 仍然成立，宽表就是事件表。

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

-- 维度表：事实表存编码，维度表存中文名，编译器 LEFT JOIN 取中文。
-- 生成器直接种入（retail 模板种真实种子行，其余模板留空、编码透传）。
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

-- 查询计划索引（P2-10）：期间过滤是所有查询的主路径；维度分组列次之
CREATE INDEX IF NOT EXISTS idx_cash_occurred ON cash_events(occurred_at);
CREATE INDEX IF NOT EXISTS idx_cash_channel ON cash_events(channel);
CREATE INDEX IF NOT EXISTS idx_cash_region ON cash_events(region_code);
CREATE INDEX IF NOT EXISTS idx_inv_occurred ON inventory_events(occurred_at);

-- =====================================================================
-- DM — 行级消费视图（计划 25 R1）：ChatBI 的唯一数据消费入口
-- 职责：把明细宽表的物理实现挡在视图后面；ChatBI SQL 只允许出现 dm_ 视图名。
-- **不聚合** —— 行级拷贝（裁列 + 计算列 business_date/归属）；指标聚合由
-- 受控编译器按指标目录的口径定义查询时生成（GROUP BY / SUM(CASE…)）。
-- 口径版本只按当前版出数（目录 current semver），结果随行标注。
-- 创建时机：造数成功后由 data/dm_views.create_dm_views 应用本段；
-- 旧库只在隔离候选副本上创建并验证，活动库绝不修改。
-- 下方标记行之间的语句由 dm_views.py 提取执行，
-- 生成器建表阶段不执行本段 —— 视图存在不等于数据已发布。
-- =====================================================================
-- DM-VIEWS-BEGIN
CREATE VIEW IF NOT EXISTS dm_cash AS
SELECT event_id, event_type, amount_cent, source_ref,
       substr(occurred_at, 1, 10) AS business_date,
       occurred_at, region_code, channel, branch_code, store_code, sku_code,
       substr(occurred_at, 1, 7) AS attributed_period,
       substr(occurred_at, 1, 10) AS attributed_date
FROM cash_events;

CREATE VIEW IF NOT EXISTS dm_inventory AS
SELECT event_id, event_type, sku_id, location_id, qty,
       substr(occurred_at, 1, 10) AS business_date,
       occurred_at, source_ref, region_code,
       substr(occurred_at, 1, 7) AS attributed_period
FROM inventory_events;
-- DM-VIEWS-END
