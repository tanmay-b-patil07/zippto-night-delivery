-- Run from the folder that holds the raw files. All timestamps are naive IST.
CREATE OR REPLACE TABLE raw_orders AS
SELECT * FROM read_csv('orders.csv', header=true, types={'created_at':'VARCHAR'});

CREATE OR REPLACE TABLE orders_typed AS
SELECT * REPLACE (
  CASE lower(trim(city))
    WHEN 'bengaluru' THEN 'Bengaluru' WHEN 'bangalore' THEN 'Bengaluru' WHEN 'blr' THEN 'Bengaluru'
    WHEN 'mumbai' THEN 'Mumbai' WHEN 'bombay' THEN 'Mumbai'
    WHEN 'gurugram' THEN 'Gurugram' WHEN 'gurgaon' THEN 'Gurugram'
    WHEN 'hyderabad' THEN 'Hyderabad' WHEN 'hyd' THEN 'Hyderabad'
  END AS city),
  -- 'Z' rows are UTC: shift by +05:30 (IST has no DST). Other rows are already IST.
  CASE WHEN ends_with(created_at, 'Z')
       THEN CAST(rtrim(created_at, 'Z') AS TIMESTAMP) + INTERVAL 330 MINUTE
       ELSE CAST(created_at AS TIMESTAMP) END AS ts
FROM raw_orders;

-- One row per order_id; app copy preferred so the choice is deterministic.
CREATE OR REPLACE TABLE orders_dedup AS
SELECT * FROM orders_typed
QUALIFY row_number() OVER (PARTITION BY order_id ORDER BY source_system) = 1;

CREATE OR REPLACE TABLE refunds AS
SELECT regexp_replace(order_id, '-R$', '') AS order_id, -sum(gmv) AS refund_gmv
FROM orders_dedup WHERE status = 'REFUNDED' AND NOT is_test GROUP BY 1;

CREATE OR REPLACE TABLE stores AS SELECT * FROM read_csv('stores.csv', header=true);
CREATE OR REPLACE TABLE assignment AS SELECT * FROM read_csv('experiment_assignment.csv', header=true);
CREATE OR REPLACE TABLE rider_cost AS SELECT * FROM read_csv('cost_rider_by_hour.csv', header=true);
CREATE OR REPLACE TABLE cost AS SELECT * FROM read_json('cost_sheet.json');

-- Every enabled store x every night from launch to the last order date, orders or not.
CREATE OR REPLACE TABLE store_nights AS
SELECT s.store_id, s.city, CAST(g.d AS DATE) AS night
FROM stores s,
     generate_series(TIMESTAMP '2026-09-28',
                     (SELECT CAST(CAST(max(ts) AS DATE) AS TIMESTAMP) FROM orders_dedup
                       WHERE status = 'DELIVERED' AND NOT is_test),
                     INTERVAL 1 DAY) AS g(d)
WHERE s.night_enabled;

CREATE OR REPLACE TABLE fact AS
WITH base AS (
  SELECT o.*, coalesce(r.refund_gmv, 0) AS refund_gmv,
         hour(o.ts) AS hr, hour(o.ts) < 4 AS is_night,
         o.ts >= TIMESTAMP '2026-09-28' AS since_launch
  FROM orders_dedup o LEFT JOIN refunds r USING (order_id)
  WHERE o.status = 'DELIVERED' AND NOT o.is_test
)
SELECT b.*, a.experiment_group,
  c.gross_margin_on_goods * (b.gmv - b.refund_gmv - b.discount) + b.delivery_fee AS net_revenue,
  rc.rider_cost_per_order AS rider_cost,
  c.packaging_cost_per_order AS packaging_cost,
  -- Computed here, before any dashboard filter, so filtering never re-splits the 2300.
  CASE WHEN b.is_night AND b.since_launch AND s.night_enabled
       THEN c.night_store_cost_per_store_per_night_inr
            / count(*) OVER (PARTITION BY b.store_id, CAST(b.ts AS DATE), b.is_night)
       ELSE 0 END AS store_cost
FROM base b
CROSS JOIN cost c
JOIN rider_cost rc ON rc.hour = b.hr
JOIN stores s ON s.store_id = b.store_id
LEFT JOIN assignment a ON a.customer_id = b.customer_id;
