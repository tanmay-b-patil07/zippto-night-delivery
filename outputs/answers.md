# Zippto Night Owl — Answers to the 12 Business Questions

All answers are generated directly by running [`sql/questions.sql`](../sql/questions.sql) against the tables built by [`sql/clean.sql`](../sql/clean.sql).

## Summary Table

| # | Question | Answer |
|---|---|---|
| 1 | Delivered orders after cleaning (all 16 weeks) | **316,981** |
| 2 | Net GMV by city since launch (ranked) | 1. Bengaluru: **₹32,123,771.74**<br>2. Mumbai: **₹29,164,027.49**<br>3. Gurugram: **₹17,017,372.66**<br>4. Hyderabad: **₹16,815,852.52** |
| 3 | Night share of orders since launch (%) | **16.89%** |
| 4 | Average order value (GMV) since launch | Night: **₹475.08** / Day: **₹575.30** |
| 5 | On-time % since launch | Night: **80.31%** / Day: **66.58%** |
| 6 | Contribution margin per order since launch (includes full store-night grid) | Night: **-₹24.36** / Day: **+₹94.88** |
| 7 | City with the most negative margin per night order | **Hyderabad (-₹54.67)**<br>(Gurugram: -₹53.49, Mumbai: -₹12.34, Bengaluru: -₹4.69) |
| 8 | Night repeat rate (2+ night orders since launch) | **85.72%** |
| 9 | Refund rate (refunded GMV / GMV) since launch | Night: **2.72%** / Day: **1.81%** |
| 10 | Duplicate order rows removed | **3,702** |
| 11 | Raw rows with UTC timestamps (`Z`) | **102,224** |
| 12 | Night orders per assigned user since launch (lift) | Free delivery: **0.7467** / Control: **0.6501** (**+14.85%**) |

---

## Queries and Exact Outputs

### Q1 — Delivered orders after cleaning (all 16 weeks)
```sql
SELECT count(*) FROM fact;
```
**Result:** `316,981`

### Q2 — Net GMV by city since launch (ranked)
```sql
SELECT city, round(sum(gmv - refund_gmv), 2) AS net_gmv FROM fact WHERE since_launch GROUP BY 1 ORDER BY 2 DESC;
```
**Result:**
| Rank | City | Net GMV (INR) |
|---:|---|---:|
| 1 | Bengaluru | 32,123,771.74 |
| 2 | Mumbai | 29,164,027.49 |
| 3 | Gurugram | 17,017,372.66 |
| 4 | Hyderabad | 16,815,852.52 |

### Q3 — Share of orders since launch that are night orders (%)
```sql
SELECT round(100 * avg(is_night::INT), 2) FROM fact WHERE since_launch;
```
**Result:** `16.89%`

### Q4 & Q5 — Average order value (GMV) and on-time % since launch
```sql
SELECT is_night, round(avg(gmv), 2) AS aov, round(100 * avg((delivered_minutes <= promised_minutes)::INT), 2) AS on_time
FROM fact WHERE since_launch GROUP BY 1 ORDER BY 1;
```
**Result:**
| `is_night` | AOV (INR) | On-time (%) |
|---|---:|---:|
| `false` (Day) | 575.30 | 66.58 |
| `true` (Night) | 475.08 | 80.31 |

### Q6 — Contribution margin per order since launch
```sql
WITH v AS (SELECT is_night, sum(net_revenue - rider_cost - packaging_cost) AS var_c, count(*) AS n
           FROM fact WHERE since_launch GROUP BY 1)
SELECT is_night, round((var_c - CASE WHEN is_night THEN
         (SELECT count(*) FROM store_nights) * (SELECT night_store_cost_per_store_per_night_inr FROM cost)
         ELSE 0 END) / n, 2) AS cm_per_order
FROM v ORDER BY 1;
```
**Result:**
| `is_night` | Contribution Margin / Order (INR) |
|---|---:|
| `false` (Day) | 94.88 |
| `true` (Night) | -24.36 |

### Q7 — City with the most negative contribution margin per night order
```sql
WITH v AS (SELECT city, sum(net_revenue - rider_cost - packaging_cost) AS var_c, count(*) AS n
           FROM fact WHERE since_launch AND is_night GROUP BY 1),
     f AS (SELECT city, count(*) * 2300.0 AS fixed FROM store_nights GROUP BY 1)
SELECT city, round((var_c - fixed) / n, 2) AS cm FROM v JOIN f USING (city) ORDER BY cm;
```
**Result:**
| City | Night CM / Order (INR) |
|---|---:|
| Hyderabad | -54.67 |
| Gurugram | -53.49 |
| Mumbai | -12.34 |
| Bengaluru | -4.69 |

### Q8 — Night repeat rate (descriptive)
```sql
SELECT round(100 * avg((n >= 2)::INT), 2) FROM
 (SELECT customer_id, count(*) AS n FROM fact WHERE since_launch AND is_night GROUP BY 1);
```
**Result:** `85.72%`

### Q9 — Refund rate since launch
```sql
SELECT is_night, round(100 * sum(refund_gmv) / sum(gmv), 2) FROM fact WHERE since_launch GROUP BY 1 ORDER BY 1;
```
**Result:**
| `is_night` | Refund Rate (%) |
|---|---:|
| `false` (Day) | 1.81 |
| `true` (Night) | 2.72 |

### Q10 — Duplicate order rows removed
```sql
SELECT count(*) - count(DISTINCT order_id) FROM raw_orders;
```
**Result:** `3,702`

### Q11 — Raw rows with UTC timestamps
```sql
SELECT count(*) FROM raw_orders WHERE ends_with(created_at, 'Z');
```
**Result:** `102,224`

### Q12 — Experiment: night orders per assigned user since launch
```sql
WITH n AS (SELECT customer_id, count(*) AS k FROM fact WHERE since_launch AND is_night GROUP BY 1),
     g AS (SELECT experiment_group, sum(coalesce(k, 0)) * 1.0 / count(*) AS per_user
           FROM assignment LEFT JOIN n USING (customer_id) GROUP BY 1)
SELECT round(f.per_user, 4) AS free, round(c.per_user, 4) AS control,
       round(100 * (f.per_user / c.per_user - 1), 2) AS lift_pct
FROM g f, g c WHERE f.experiment_group = 'free_delivery' AND c.experiment_group = 'control';
```
**Result:**
| Free delivery / user | Control / user | Lift (%) |
|---:|---:|---:|
| 0.7467 | 0.6501 | +14.85 |
