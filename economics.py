"""Phase 3: Unit economics analysis built from app_data/ parquet tables.

Uses sql/clean.sql definitions exported to app_data/ by build.py.
"""

import json
from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parent
APP_DATA_DIR = PROJECT_ROOT / "app_data"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"


def _connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    for name in ("fact", "store_nights", "assignment", "cost"):
        path = (APP_DATA_DIR / f"{name}.parquet").as_posix()
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{path}')")
    return con


def compute_economics() -> dict:
    """Compute margin waterfall, refund sensitivity, hourly/city/store tables, and break-even."""
    con = _connect()
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)

    fixed_rate = float(
        con.execute("SELECT night_store_cost_per_store_per_night_inr FROM cost").fetchone()[0]
    )
    gm_rate = float(
        con.execute("SELECT gross_margin_on_goods FROM cost").fetchone()[0]
    )
    total_store_nights = int(con.execute("SELECT count(*) FROM store_nights").fetchone()[0])
    total_night_fixed_cost = total_store_nights * fixed_rate

    # 1. Margin waterfall (day vs night, since launch)
    waterfall_query = f"""
        SELECT
            CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
            is_night,
            count(*)::BIGINT AS orders,
            round(sum(gmv), 2) AS gmv,
            round(sum(refund_gmv), 2) AS refund_gmv,
            round(sum(discount), 2) AS discount,
            round(sum(delivery_fee), 2) AS delivery_fee,
            round(sum(net_revenue), 2) AS net_revenue,
            round(sum(rider_cost), 2) AS rider_cost,
            round(sum(packaging_cost), 2) AS packaging_cost,
            round(sum(net_revenue - rider_cost - packaging_cost), 2) AS variable_contribution,
            CASE WHEN is_night THEN {total_night_fixed_cost} ELSE 0.0 END AS store_cost,
            round(
                sum(net_revenue - rider_cost - packaging_cost)
                - CASE WHEN is_night THEN {total_night_fixed_cost} ELSE 0.0 END,
                2
            ) AS total_margin,
            round(avg(net_revenue), 2) AS net_revenue_per_order,
            round(avg(rider_cost), 2) AS rider_cost_per_order,
            round(avg(packaging_cost), 2) AS packaging_cost_per_order,
            round(avg(net_revenue - rider_cost - packaging_cost), 2) AS var_c_per_order,
            round(
                (CASE WHEN is_night THEN {total_night_fixed_cost} ELSE 0.0 END) / count(*),
                2
            ) AS store_cost_per_order,
            round(
                (sum(net_revenue - rider_cost - packaging_cost)
                 - CASE WHEN is_night THEN {total_night_fixed_cost} ELSE 0.0 END) / count(*),
                2
            ) AS cm_per_order
        FROM fact
        WHERE since_launch
        GROUP BY is_night
        ORDER BY is_night
    """
    con.execute(
        f"COPY ({waterfall_query}) TO '{(APP_DATA_DIR / 'economics_waterfall.parquet').as_posix()}' (FORMAT PARQUET)"
    )
    wf_rows = con.execute(waterfall_query).fetchall()
    wf_cols = [d[0] for d in con.execute(waterfall_query).description]
    waterfall = [dict(zip(wf_cols, r)) for r in wf_rows]

    # 2. Refund sensitivity (refunds subtracted vs literal cost-sheet formula omitting refunds)
    sens_query = f"""
        SELECT
            CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
            is_night,
            round(
                (sum(net_revenue - rider_cost - packaging_cost)
                 - CASE WHEN is_night THEN {total_night_fixed_cost} ELSE 0.0 END) / count(*),
                2
            ) AS cm_with_refunds_subtracted,
            round(
                (sum(({gm_rate} * (gmv - discount) + delivery_fee) - rider_cost - packaging_cost)
                 - CASE WHEN is_night THEN {total_night_fixed_cost} ELSE 0.0 END) / count(*),
                2
            ) AS cm_literal_no_refunds,
            round(avg({gm_rate} * refund_gmv), 2) AS refund_impact_per_order
        FROM fact
        WHERE since_launch
        GROUP BY is_night
        ORDER BY is_night
    """
    sens_rows = con.execute(sens_query).fetchall()
    sens_cols = [d[0] for d in con.execute(sens_query).description]
    refund_sensitivity = [dict(zip(sens_cols, r)) for r in sens_rows]

    # 3. Hourly margin (since launch, 0..23)
    hourly_query = """
        SELECT
            hr,
            is_night,
            count(*)::BIGINT AS orders,
            round(sum(net_revenue), 2) AS net_revenue,
            round(sum(rider_cost), 2) AS rider_cost,
            round(sum(packaging_cost), 2) AS packaging_cost,
            round(sum(store_cost), 2) AS store_cost,
            round(sum(net_revenue - rider_cost - packaging_cost), 2) AS variable_contribution,
            round(sum(net_revenue - rider_cost - packaging_cost - store_cost), 2) AS total_margin,
            round(avg(net_revenue - rider_cost - packaging_cost - store_cost), 2) AS cm_per_order
        FROM fact
        WHERE since_launch
        GROUP BY hr, is_night
        ORDER BY hr
    """
    con.execute(
        f"COPY ({hourly_query}) TO '{(APP_DATA_DIR / 'economics_hourly.parquet').as_posix()}' (FORMAT PARQUET)"
    )
    hr_rows = con.execute(hourly_query).fetchall()
    hr_cols = [d[0] for d in con.execute(hourly_query).description]
    hourly = [dict(zip(hr_cols, r)) for r in hr_rows]

    # 4. City margin (night and day, since launch; fixed cost from store_nights grid)
    city_query = f"""
        WITH v AS (
            SELECT
                city,
                is_night,
                count(*)::BIGINT AS orders,
                round(sum(net_revenue), 2) AS net_revenue,
                round(sum(rider_cost), 2) AS rider_cost,
                round(sum(packaging_cost), 2) AS packaging_cost,
                round(sum(net_revenue - rider_cost - packaging_cost), 2) AS variable_contribution
            FROM fact
            WHERE since_launch
            GROUP BY city, is_night
        ),
        f AS (
            SELECT city, count(*)::BIGINT AS store_nights, count(*) * {fixed_rate} AS store_cost
            FROM store_nights
            GROUP BY city
        )
        SELECT
            v.city,
            CASE WHEN v.is_night THEN 'Night' ELSE 'Day' END AS period,
            v.is_night,
            v.orders,
            CASE WHEN v.is_night THEN f.store_nights ELSE 0 END AS store_nights,
            v.net_revenue,
            v.rider_cost,
            v.packaging_cost,
            v.variable_contribution,
            CASE WHEN v.is_night THEN f.store_cost ELSE 0.0 END AS store_cost,
            round(v.variable_contribution - CASE WHEN v.is_night THEN f.store_cost ELSE 0.0 END, 2) AS total_margin,
            round((v.variable_contribution - CASE WHEN v.is_night THEN f.store_cost ELSE 0.0 END) / v.orders, 2) AS cm_per_order,
            CASE WHEN v.is_night THEN round(v.orders * 1.0 / f.store_nights, 2) ELSE NULL END AS orders_per_store_night
        FROM v
        LEFT JOIN f ON f.city = v.city
        ORDER BY v.is_night DESC, cm_per_order ASC
    """
    con.execute(
        f"COPY ({city_query}) TO '{(APP_DATA_DIR / 'economics_city.parquet').as_posix()}' (FORMAT PARQUET)"
    )
    city_rows = con.execute(city_query).fetchall()
    city_cols = [d[0] for d in con.execute(city_query).description]
    by_city = [dict(zip(city_cols, r)) for r in city_rows]

    # 5. Store-level night table (all 16 night-enabled stores from store_nights grid)
    store_query = f"""
        WITH f AS (
            SELECT store_id, city, count(*)::BIGINT AS store_nights, count(*) * {fixed_rate} AS store_cost
            FROM store_nights
            GROUP BY store_id, city
        ),
        v AS (
            SELECT
                store_id,
                count(*)::BIGINT AS orders,
                sum(net_revenue) AS net_revenue,
                sum(rider_cost) AS rider_cost,
                sum(packaging_cost) AS packaging_cost,
                sum(net_revenue - rider_cost - packaging_cost) AS variable_contribution
            FROM fact
            WHERE since_launch AND is_night
            GROUP BY store_id
        )
        SELECT
            f.store_id,
            f.city,
            f.store_nights,
            coalesce(v.orders, 0)::BIGINT AS orders,
            round(coalesce(v.orders, 0) * 1.0 / f.store_nights, 2) AS orders_per_store_night,
            round(coalesce(v.variable_contribution, 0), 2) AS variable_contribution,
            round(coalesce(v.variable_contribution, 0) / nullif(v.orders, 0), 2) AS var_c_per_order,
            round(f.store_cost, 2) AS store_cost,
            round(coalesce(v.variable_contribution, 0) - f.store_cost, 2) AS total_margin,
            round((coalesce(v.variable_contribution, 0) - f.store_cost) / nullif(v.orders, 0), 2) AS cm_per_order,
            round(
                {fixed_rate} / nullif(coalesce(v.variable_contribution, 0) / nullif(v.orders, 0), 0),
                2
            ) AS break_even_orders_per_store_night
        FROM f
        LEFT JOIN v USING (store_id)
        ORDER BY total_margin DESC
    """
    con.execute(
        f"COPY ({store_query}) TO '{(APP_DATA_DIR / 'economics_stores.parquet').as_posix()}' (FORMAT PARQUET)"
    )
    store_rows = con.execute(store_query).fetchall()
    store_cols = [d[0] for d in con.execute(store_query).description]
    stores = [dict(zip(store_cols, r)) for r in store_rows]

    # 6. Overall night break-even (unrounded exact var_c_per_order for precision)
    night_orders, night_var_c = con.execute(
        """
        SELECT count(*)::BIGINT, sum(net_revenue - rider_cost - packaging_cost)
        FROM fact WHERE since_launch AND is_night
        """
    ).fetchone()
    night_var_c_per_order = night_var_c / night_orders
    break_even_orders = fixed_rate / night_var_c_per_order
    actual_orders_per_store_night = night_orders / total_store_nights

    # 7. Waived delivery fee estimate on night orders (free_delivery vs control mean fee)
    fee_rows = con.execute(
        """
        SELECT
            experiment_group,
            count(*)::BIGINT AS orders,
            avg(delivery_fee) AS avg_fee,
            sum(delivery_fee) AS total_fee
        FROM fact
        WHERE since_launch AND is_night
        GROUP BY experiment_group
        """
    ).fetchall()
    fee_by_group = {r[0]: {"orders": r[1], "avg_fee": r[2], "total_fee": r[3]} for r in fee_rows}
    waived_fee_total = (
        fee_by_group["control"]["avg_fee"] - fee_by_group["free_delivery"]["avg_fee"]
    ) * fee_by_group["free_delivery"]["orders"]
    waived_fee_per_night_order = waived_fee_total / night_orders

    # 8. Pre vs post launch day orders per week (8 weeks before, 8 weeks after)
    day_wk_rows = con.execute(
        """
        SELECT since_launch, count(*)::BIGINT / 8.0 AS avg_weekly_day_orders
        FROM fact
        WHERE NOT is_night
        GROUP BY since_launch
        ORDER BY since_launch
        """
    ).fetchall()
    day_orders_pre_post = {
        "pre_launch_weekly_avg": round(day_wk_rows[0][1], 2),
        "post_launch_weekly_avg": round(day_wk_rows[1][1], 2),
    }

    con.close()

    result = {
        "fixed_cost_per_store_night_inr": fixed_rate,
        "total_store_nights": total_store_nights,
        "total_night_fixed_cost_inr": total_night_fixed_cost,
        "night_orders": int(night_orders),
        "night_variable_contribution_inr": round(night_var_c, 2),
        "night_var_c_per_order_inr": round(night_var_c_per_order, 2),
        "night_total_margin_inr": round(night_var_c - total_night_fixed_cost, 2),
        "break_even_orders_per_store_night": round(break_even_orders, 2),
        "actual_orders_per_store_night": round(actual_orders_per_store_night, 2),
        "waived_fees_total_inr": round(waived_fee_total, 2),
        "waived_fees_per_night_order_inr": round(waived_fee_per_night_order, 2),
        "day_orders_pre_post": day_orders_pre_post,
        "waterfall": waterfall,
        "refund_sensitivity": refund_sensitivity,
        "hourly": hourly,
        "by_city": by_city,
        "stores": stores,
    }

    (OUTPUTS_DIR / "economics.json").write_text(
        json.dumps(result, indent=2, default=float), encoding="utf-8"
    )
    _write_markdown(result)
    return result


def _write_markdown(data: dict) -> None:
    lines = [
        "# Zippto Night Owl — Unit Economics (Phase 3)",
        "",
        "Computed directly from `app_data/` parquet tables built by `sql/clean.sql`.",
        "",
        "## Headline Night Economics (Since Launch: 28 Sep – 22 Nov 2026)",
        "",
        f"- **Night orders:** {data['night_orders']:,}",
        f"- **Store-nights:** {data['total_store_nights']} (16 night-enabled stores × 56 nights)",
        f"- **Night variable contribution:** ₹{data['night_variable_contribution_inr']:,.2f} (₹{data['night_var_c_per_order_inr']:.2f} / order)",
        f"- **Night fixed store cost:** ₹{data['total_night_fixed_cost_inr']:,.2f}",
        f"- **Night total margin:** ₹{data['night_total_margin_inr']:,.2f}",
        f"- **Break-even orders / store-night:** **{data['break_even_orders_per_store_night']:.2f}** (`2300 / {data['night_var_c_per_order_inr']:.2f}`)",
        f"- **Actual orders / store-night:** **{data['actual_orders_per_store_night']:.2f}**",
        f"- **Waived delivery fees (estimated):** ₹{data['waived_fees_total_inr']:,.2f} (₹{data['waived_fees_per_night_order_inr']:.2f} / night order)",
        f"- **Day orders / week (before vs after launch, descriptive):** {data['day_orders_pre_post']['pre_launch_weekly_avg']:,.2f} → {data['day_orders_pre_post']['post_launch_weekly_avg']:,.2f}",
        "",
        "## Margin Waterfall (Since Launch)",
        "",
        "| Period | Orders | Net Revenue (₹) | Rider Cost (₹) | Packaging (₹) | Variable Contrib (₹) | Store Cost (₹) | Total Margin (₹) | CM / Order (₹) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in data["waterfall"]:
        lines.append(
            f"| {r['period']} | {r['orders']:,} | {r['net_revenue']:,.2f} | {r['rider_cost']:,.2f} | "
            f"{r['packaging_cost']:,.2f} | {r['variable_contribution']:,.2f} | {r['store_cost']:,.2f} | "
            f"{r['total_margin']:,.2f} | {r['cm_per_order']:.2f} |"
        )

    lines += [
        "",
        "## Refund Sensitivity (Per Order, Since Launch)",
        "",
        "| Period | Refunds Subtracted (₹) | Literal Formula / No Refunds (₹) | Diff (₹) |",
        "|---|---:|---:|---:|",
    ]
    for r in data["refund_sensitivity"]:
        diff = r["cm_literal_no_refunds"] - r["cm_with_refunds_subtracted"]
        lines.append(
            f"| {r['period']} | {r['cm_with_refunds_subtracted']:.2f} | {r['cm_literal_no_refunds']:.2f} | +{diff:.2f} |"
        )

    lines += [
        "",
        "## Night Margin by City (Since Launch)",
        "",
        "| City | Orders | Store-nights | Orders/Store-night | Variable Contrib (₹) | Store Cost (₹) | Total Margin (₹) | CM / Order (₹) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in data["by_city"]:
        if r["is_night"]:
            lines.append(
                f"| {r['city']} | {r['orders']:,} | {r['store_nights']} | {r['orders_per_store_night']:.2f} | "
                f"{r['variable_contribution']:,.2f} | {r['store_cost']:,.2f} | {r['total_margin']:,.2f} | {r['cm_per_order']:.2f} |"
            )

    lines += [
        "",
        "## All 16 Night-Enabled Stores (Since Launch)",
        "",
        "| Store | City | Orders | Orders/Store-night | Var C / Order (₹) | Break-even / Night | Total Margin (₹) | CM / Order (₹) |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in data["stores"]:
        lines.append(
            f"| {r['store_id']} | {r['city']} | {r['orders']:,} | {r['orders_per_store_night']:.2f} | "
            f"{r['var_c_per_order']:.2f} | {r['break_even_orders_per_store_night']:.2f} | {r['total_margin']:,.2f} | {r['cm_per_order']:.2f} |"
        )

    lines += [
        "",
        "## Margin by Hour (Since Launch)",
        "",
        "| Hour (IST) | Band | Orders | Net Revenue (₹) | Rider Cost (₹) | Packaging (₹) | Store Cost (₹) | CM / Order (₹) |",
        "|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in data["hourly"]:
        band = "Night" if r["is_night"] else "Day"
        lines.append(
            f"| {r['hr']:02d}:00 | {band} | {r['orders']:,} | {r['net_revenue']:,.2f} | {r['rider_cost']:,.2f} | "
            f"{r['packaging_cost']:,.2f} | {r['store_cost']:,.2f} | {r['cm_per_order']:.2f} |"
        )

    (OUTPUTS_DIR / "economics.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    out = compute_economics()
    print(f"Night variable contribution: Rs {out['night_variable_contribution_inr']:,.2f}")
    print(f"Night fixed store cost:      Rs {out['total_night_fixed_cost_inr']:,.2f}")
    print(f"Night total margin:          Rs {out['night_total_margin_inr']:,.2f}")
    print(f"Break-even orders/store-night: {out['break_even_orders_per_store_night']:.2f}")
    print(f"Actual orders/store-night:     {out['actual_orders_per_store_night']:.2f}")
    print(f"Best store:  {out['stores'][0]['store_id']} ({out['stores'][0]['total_margin']:,.2f})")
    print(f"Worst store: {out['stores'][-1]['store_id']} ({out['stores'][-1]['total_margin']:,.2f})")
