-- Disposable PostgreSQL fixture for the real read-only connector check.
-- Apply with: psql "$AIYYKF_TEST_POSTGRES_DSN" -f postgres_e2e.sql
-- It creates an `analytics` schema that mirrors the DM contract used by ChatBI.

DROP SCHEMA IF EXISTS analytics CASCADE;
CREATE SCHEMA analytics;

CREATE TABLE analytics.dim_region (
    region_code text PRIMARY KEY,
    region_name text NOT NULL
);
CREATE TABLE analytics.dim_branch (
    branch_code text PRIMARY KEY,
    branch_name text NOT NULL,
    region_code text NOT NULL
);
CREATE TABLE analytics.dim_store (
    store_code text PRIMARY KEY,
    store_name text NOT NULL,
    branch_code text NOT NULL
);
CREATE TABLE analytics.dim_sku (
    sku_code text PRIMARY KEY,
    sku_name text NOT NULL
);
CREATE TABLE analytics.dim_location (
    location_code text PRIMARY KEY,
    location_name text NOT NULL,
    region_code text NOT NULL
);

INSERT INTO analytics.dim_region VALUES ('CN-ALL', '全国');
INSERT INTO analytics.dim_branch VALUES ('B01', '华东一店', 'CN-ALL');
INSERT INTO analytics.dim_store VALUES ('S01', '上海旗舰店', 'B01');
INSERT INTO analytics.dim_sku VALUES ('s1', '演示商品');
INSERT INTO analytics.dim_location VALUES ('l1', '上海仓', 'CN-ALL');

CREATE TABLE analytics.cash_events (
    event_id text PRIMARY KEY,
    event_type text NOT NULL,
    amount_cent integer NOT NULL,
    source_ref text,
    occurred_at timestamp NOT NULL,
    region_code text NOT NULL,
    channel text NOT NULL,
    branch_code text,
    store_code text,
    sku_code text
);

INSERT INTO analytics.cash_events VALUES
    ('e1', 'payment', 10000, 'o1', '2026-02-01 10:00:00', 'CN-ALL', 'online', 'B01', 'S01', 's1'),
    ('e2', 'refund',   2000, 'o1', '2026-02-02 11:00:00', 'CN-ALL', 'online', 'B01', 'S01', 's1'),
    ('e3', 'payment',  5000, 'o3', '2026-02-03 12:00:00', 'CN-ALL', 'offline', 'B01', 'S01', 's1'),
    ('e4', 'payment',  9999, 'test-1', '2026-02-04 12:00:00', 'CN-ALL', 'online', 'B01', 'S01', 's1');

CREATE TABLE analytics.inventory_events (
    event_id text PRIMARY KEY,
    event_type text NOT NULL,
    sku_id text NOT NULL,
    location_id text NOT NULL,
    qty integer NOT NULL,
    occurred_at timestamp NOT NULL,
    source_ref text,
    region_code text NOT NULL
);

INSERT INTO analytics.inventory_events VALUES
    ('i1', 'receipt', 's1', 'l1', 5, '2026-02-01 09:00:00', 'r1', 'CN-ALL'),
    ('i2', 'receipt', 's1', 'l1', 3, '2026-02-02 09:00:00', 'r2', 'CN-ALL'),
    ('i3', 'damage',  's1', 'l1', 1, '2026-02-03 09:00:00', 'r3', 'CN-ALL');

CREATE VIEW analytics.dm_cash AS
SELECT event_id,
       event_type,
       amount_cent,
       source_ref,
       occurred_at::date AS business_date,
       occurred_at,
       region_code,
       channel,
       branch_code,
       store_code,
       sku_code,
       to_char(occurred_at, 'YYYY-MM') AS attributed_period,
       occurred_at::date AS attributed_date
FROM analytics.cash_events;

CREATE VIEW analytics.dm_inventory AS
SELECT event_id,
       event_type,
       sku_id,
       location_id,
       qty,
       occurred_at::date AS business_date,
       occurred_at,
       source_ref,
       region_code,
       to_char(occurred_at, 'YYYY-MM') AS attributed_period
FROM analytics.inventory_events;

-- A demo-only restricted role: it can discover/read the two DM views and the
-- governed dimension tables, but cannot read the physical event tables.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aiyykf_readonly') THEN
        CREATE ROLE aiyykf_readonly LOGIN PASSWORD 'readonly-pass';
    END IF;
END
$$;

REVOKE ALL ON ALL TABLES IN SCHEMA analytics FROM aiyykf_readonly;
GRANT USAGE ON SCHEMA analytics TO aiyykf_readonly;
GRANT SELECT ON analytics.dm_cash, analytics.dm_inventory TO aiyykf_readonly;
GRANT SELECT ON analytics.dim_region, analytics.dim_branch,
    analytics.dim_store, analytics.dim_sku, analytics.dim_location
    TO aiyykf_readonly;
