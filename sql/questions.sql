-- Q1
SELECT count(*) FROM fact;
-- Q2
SELECT city, round(sum(gmv - refund_gmv), 2) AS net_gmv FROM fact WHERE since_launch GROUP BY 1 ORDER BY 2 DESC;
-- Q3
SELECT round(100 * avg(is_night::INT), 2) FROM fact WHERE since_launch;
-- Q4, Q5
SELECT is_night, round(avg(gmv), 2) AS aov, round(100 * avg((delivered_minutes <= promised_minutes)::INT), 2) AS on_time
FROM fact WHERE since_launch GROUP BY 1 ORDER BY 1;
-- Q6: subtracts the full store-night grid, so zero-order nights are counted
WITH v AS (SELECT is_night, sum(net_revenue - rider_cost - packaging_cost) AS var_c, count(*) AS n
           FROM fact WHERE since_launch GROUP BY 1)
SELECT is_night, round((var_c - CASE WHEN is_night THEN
         (SELECT count(*) FROM store_nights) * (SELECT night_store_cost_per_store_per_night_inr FROM cost)
         ELSE 0 END) / n, 2) AS cm_per_order
FROM v ORDER BY 1;
-- Q7
WITH v AS (SELECT city, sum(net_revenue - rider_cost - packaging_cost) AS var_c, count(*) AS n
           FROM fact WHERE since_launch AND is_night GROUP BY 1),
     f AS (SELECT city, count(*) * 2300.0 AS fixed FROM store_nights GROUP BY 1)
SELECT city, round((var_c - fixed) / n, 2) AS cm FROM v JOIN f USING (city) ORDER BY cm;
-- Q8
SELECT round(100 * avg((n >= 2)::INT), 2) FROM
 (SELECT customer_id, count(*) AS n FROM fact WHERE since_launch AND is_night GROUP BY 1);
-- Q9
SELECT is_night, round(100 * sum(refund_gmv) / sum(gmv), 2) FROM fact WHERE since_launch GROUP BY 1 ORDER BY 1;
-- Q10
SELECT count(*) - count(DISTINCT order_id) FROM raw_orders;
-- Q11
SELECT count(*) FROM raw_orders WHERE ends_with(created_at, 'Z');
-- Q12: all assigned users are the denominator
WITH n AS (SELECT customer_id, count(*) AS k FROM fact WHERE since_launch AND is_night GROUP BY 1),
     g AS (SELECT experiment_group, sum(coalesce(k, 0)) * 1.0 / count(*) AS per_user
           FROM assignment LEFT JOIN n USING (customer_id) GROUP BY 1)
SELECT round(f.per_user, 4) AS free, round(c.per_user, 4) AS control,
       round(100 * (f.per_user / c.per_user - 1), 2) AS lift_pct
FROM g f, g c WHERE f.experiment_group = 'free_delivery' AND c.experiment_group = 'control';
