"""Pure data-access helpers for the Zippto Night Owl Streamlit dashboard.

Reads ONLY derived parquet files in app_data/ and JSON/MD summaries in outputs/.
Never recomputes store_cost per order after filtering.
"""

import json
from pathlib import Path
from typing import Sequence

import duckdb
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent
APP_DATA_DIR = PROJECT_ROOT / "app_data"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"

LAUNCH_DATE = "2026-09-28"
WEEK1_START = "2026-08-03"


def connect_app_data() -> duckdb.DuckDBPyConnection:
    """Create an in-memory DuckDB connection with views over app_data/*.parquet."""
    con = duckdb.connect(":memory:")
    for name in (
        "fact",
        "store_nights",
        "assignment",
        "cost",
        "customers",
        "economics_waterfall",
        "economics_hourly",
        "economics_city",
        "economics_stores",
        "experiment_customers",
        "experiment_weekly",
    ):
        path = APP_DATA_DIR / f"{name}.parquet"
        if path.exists():
            con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{path.as_posix()}')")
    return con


def _sql_list_str(values: Sequence[str]) -> str:
    escaped = [v.replace("'", "''") for v in values]
    return ", ".join(f"'{v}'" for v in escaped)


def _sql_list_int(values: Sequence[int]) -> str:
    return ", ".join(str(int(v)) for v in values)


def build_filter_metadata() -> dict:
    """Return all available filter options from app_data/."""
    con = connect_app_data()
    cities = [r[0] for r in con.execute("SELECT DISTINCT city FROM fact ORDER BY 1").fetchall()]
    stores_df = con.execute(
        "SELECT DISTINCT store_id, city FROM fact ORDER BY city, store_id"
    ).fetchdf()
    hours = [int(r[0]) for r in con.execute("SELECT DISTINCT hr FROM fact ORDER BY 1").fetchall()]
    groups = [
        r[0]
        for r in con.execute("SELECT DISTINCT experiment_group FROM assignment ORDER BY 1").fetchall()
    ]
    con.close()
    return {
        "cities": cities,
        "stores_df": stores_df,
        "hours": hours,
        "groups": groups,
        "weeks": list(range(1, 17)),
    }


def _where_clauses(
    con: duckdb.DuckDBPyConnection,
    cities: Sequence[str] | None = None,
    stores: Sequence[str] | None = None,
    week_range: tuple[int, int] = (1, 16),
    period: str = "All",
    hours: Sequence[int] | None = None,
    groups: Sequence[str] | None = None,
    since_launch_only: bool = False,
) -> tuple[list[str], bool]:
    """Build SQL WHERE clauses for fact and return (clauses, uses_allocated_store_cost)."""
    clauses = []
    # Empty multiselect means user explicitly deselected everything -> 0 rows
    if cities is not None:
        if len(cities) == 0:
            clauses.append("1 = 0")
        else:
            clauses.append(f"city IN ({_sql_list_str(cities)})")
    if stores is not None:
        if len(stores) == 0:
            clauses.append("1 = 0")
        else:
            clauses.append(f"store_id IN ({_sql_list_str(stores)})")

    w_lo, w_hi = int(week_range[0]), int(week_range[1])
    clauses.append(
        f"(CAST(floor(datediff('day', DATE '{WEEK1_START}', CAST(ts AS DATE)) / 7) + 1 AS INT) BETWEEN {w_lo} AND {w_hi})"
    )

    if since_launch_only:
        clauses.append("since_launch")

    if period == "Night":
        clauses.append("is_night")
    elif period == "Day":
        clauses.append("NOT is_night")

    uses_allocated = False
    if hours is not None:
        if len(hours) == 0:
            clauses.append("1 = 0")
        else:
            available_hours = {int(r[0]) for r in con.execute("SELECT DISTINCT hr FROM fact").fetchall()}
            if set(int(h) for h in hours) < available_hours:
                clauses.append(f"hr IN ({_sql_list_int(hours)})")
                uses_allocated = True

    if groups is not None:
        if len(groups) == 0:
            clauses.append("1 = 0")
        else:
            available_groups = {
                r[0] for r in con.execute("SELECT DISTINCT experiment_group FROM assignment").fetchall()
            }
            if set(groups) < available_groups:
                clauses.append(f"experiment_group IN ({_sql_list_str(groups)})")
                uses_allocated = True

    return clauses, uses_allocated


def _matching_store_nights_cost(
    con: duckdb.DuckDBPyConnection,
    cities: Sequence[str] | None,
    stores: Sequence[str] | None,
    week_range: tuple[int, int],
) -> tuple[int, float]:
    """Count matching store-nights from the full grid and multiply by ₹2,300."""
    sn_clauses = []
    if cities is not None:
        if len(cities) == 0:
            return 0, 0.0
        sn_clauses.append(f"city IN ({_sql_list_str(cities)})")
    if stores is not None:
        if len(stores) == 0:
            return 0, 0.0
        sn_clauses.append(f"store_id IN ({_sql_list_str(stores)})")
    w_lo, w_hi = int(week_range[0]), int(week_range[1])
    sn_clauses.append(
        f"(CAST(floor(datediff('day', DATE '{WEEK1_START}', night) / 7) + 1 AS INT) BETWEEN {w_lo} AND {w_hi})"
    )
    where_sql = " AND ".join(sn_clauses) if sn_clauses else "1 = 1"
    fixed_rate = float(
        con.execute("SELECT night_store_cost_per_store_per_night_inr FROM cost").fetchone()[0]
    )
    n_sn = int(con.execute(f"SELECT count(*) FROM store_nights WHERE {where_sql}").fetchone()[0])
    return n_sn, n_sn * fixed_rate


def query_overview(
    cities: Sequence[str] | None = None,
    stores: Sequence[str] | None = None,
    week_range: tuple[int, int] = (1, 16),
    period: str = "All",
    hours: Sequence[int] | None = None,
    groups: Sequence[str] | None = None,
) -> dict:
    """Query Overview KPIs and weekly order trend from app_data/."""
    con = connect_app_data()
    clauses_all, uses_alloc = _where_clauses(
        con, cities, stores, week_range, period, hours, groups, since_launch_only=False
    )
    where_all = " AND ".join(clauses_all) if clauses_all else "1 = 1"

    total_orders = int(con.execute(f"SELECT count(*) FROM fact WHERE {where_all}").fetchone()[0])
    weekly_df = con.execute(
        f"""
        SELECT
            CAST(floor(datediff('day', DATE '{WEEK1_START}', CAST(ts AS DATE)) / 7) + 1 AS INT) AS week,
            CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS band,
            CASE
                WHEN CAST(floor(datediff('day', DATE '{WEEK1_START}', CAST(ts AS DATE)) / 7) + 1 AS INT) <= 8
                THEN 'Pre-launch (W1–W8)'
                ELSE 'Post-launch (W9–W16)'
            END AS phase,
            count(*)::BIGINT AS orders
        FROM fact
        WHERE {where_all}
        GROUP BY 1, 2, 3
        ORDER BY 1, 2
        """
    ).fetchdf()

    # Since-launch metrics (matching answers.md definitions when unfiltered)
    clauses_sl, _ = _where_clauses(
        con, cities, stores, week_range, period, hours, groups, since_launch_only=True
    )
    where_sl = " AND ".join(clauses_sl) if clauses_sl else "1 = 1"
    sl_row = con.execute(
        f"""
        SELECT
            count(*)::BIGINT AS sl_orders,
            sum(gmv - refund_gmv) AS net_gmv,
            sum(gmv) AS gmv,
            sum(refund_gmv) AS refund_gmv,
            avg(is_night::INT) AS night_share,
            avg((delivered_minutes <= promised_minutes)::INT) AS on_time,
            sum(net_revenue - rider_cost - packaging_cost) AS var_c,
            sum(store_cost) AS alloc_store_cost
        FROM fact
        WHERE {where_sl}
        """
    ).fetchone()

    sl_orders = int(sl_row[0] or 0)
    if sl_orders == 0:
        con.close()
        return {
            "total_orders": total_orders,
            "sl_orders": 0,
            "net_gmv": 0.0,
            "night_share_pct": None,
            "aov": None,
            "on_time_pct": None,
            "refund_rate_pct": None,
            "store_cost": 0.0,
            "cm_per_order": None,
            "store_cost_mode": "allocated" if uses_alloc else "grid",
            "weekly_df": weekly_df,
        }

    if uses_alloc or period == "Day":
        store_cost = float(sl_row[7] or 0.0)
        mode = "allocated"
    else:
        _, store_cost = _matching_store_nights_cost(con, cities, stores, week_range)
        mode = "grid"

    var_c = float(sl_row[6] or 0.0)
    con.close()
    return {
        "total_orders": total_orders,
        "sl_orders": sl_orders,
        "net_gmv": round(float(sl_row[1] or 0.0), 2),
        "night_share_pct": round(100.0 * float(sl_row[4] or 0.0), 2),
        "aov": round(float(sl_row[2] or 0.0) / sl_orders, 2),
        "on_time_pct": round(100.0 * float(sl_row[5] or 0.0), 2),
        "refund_rate_pct": round(100.0 * float(sl_row[3] or 0.0) / float(sl_row[2] or 1.0), 2),
        "store_cost": round(store_cost, 2),
        "cm_per_order": round((var_c - store_cost) / sl_orders, 2),
        "store_cost_mode": mode,
        "weekly_df": weekly_df,
    }


def query_economics(
    cities: Sequence[str] | None = None,
    stores: Sequence[str] | None = None,
    week_range: tuple[int, int] = (1, 16),
    period: str = "All",
    hours: Sequence[int] | None = None,
    groups: Sequence[str] | None = None,
) -> dict:
    """Query filtered Economics waterfall, hourly, city, and store tables."""
    con = connect_app_data()
    clauses, uses_alloc = _where_clauses(
        con, cities, stores, week_range, period, hours, groups, since_launch_only=True
    )
    where_sql = " AND ".join(clauses) if clauses else "1 = 1"
    fixed_rate = float(
        con.execute("SELECT night_store_cost_per_store_per_night_inr FROM cost").fetchone()[0]
    )

    wf_df = con.execute(
        f"""
        SELECT
            is_night,
            CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
            count(*)::BIGINT AS orders,
            sum(net_revenue) AS net_revenue,
            sum(rider_cost) AS rider_cost,
            sum(packaging_cost) AS packaging_cost,
            sum(net_revenue - rider_cost - packaging_cost) AS variable_contribution,
            sum(store_cost) AS alloc_store_cost
        FROM fact
        WHERE {where_sql}
        GROUP BY 1, 2
        ORDER BY 1
        """
    ).fetchdf()

    if wf_df.empty:
        con.close()
        return {"empty": True, "store_cost_mode": "allocated" if uses_alloc else "grid"}

    n_sn_grid, grid_store_cost = _matching_store_nights_cost(con, cities, stores, week_range)

    # Apply exact store_cost rule: never recompute per-order store_cost!
    store_costs = []
    for _, row in wf_df.iterrows():
        if not row["is_night"]:
            store_costs.append(0.0)
        elif uses_alloc:
            store_costs.append(float(row["alloc_store_cost"]))
        else:
            store_costs.append(grid_store_cost)
    wf_df["store_cost"] = store_costs
    wf_df["total_margin"] = wf_df["variable_contribution"] - wf_df["store_cost"]
    wf_df["cm_per_order"] = wf_df["total_margin"] / wf_df["orders"]

    # Hourly table (always uses precomputed store_cost allocation per hour)
    hourly_df = con.execute(
        f"""
        SELECT
            hr,
            CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS band,
            count(*)::BIGINT AS orders,
            round(sum(net_revenue - rider_cost - packaging_cost - store_cost), 2) AS total_margin,
            round(avg(net_revenue - rider_cost - packaging_cost - store_cost), 2) AS cm_per_order
        FROM fact
        WHERE {where_sql}
        GROUP BY 1, 2
        ORDER BY 1
        """
    ).fetchdf()

    # City table (night vs day; night grid cost when no hour/group filter)
    city_df = con.execute(
        f"""
        SELECT
            city,
            is_night,
            CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS band,
            count(*)::BIGINT AS orders,
            sum(net_revenue - rider_cost - packaging_cost) AS var_c,
            sum(store_cost) AS alloc_store_cost
        FROM fact
        WHERE {where_sql}
        GROUP BY 1, 2, 3
        ORDER BY is_night DESC, city
        """
    ).fetchdf()

    city_sc = []
    for _, row in city_df.iterrows():
        if not row["is_night"]:
            city_sc.append(0.0)
        elif uses_alloc:
            city_sc.append(float(row["alloc_store_cost"]))
        else:
            _, sc = _matching_store_nights_cost(con, [row["city"]], stores, week_range)
            city_sc.append(sc)
    city_df["store_cost"] = city_sc
    city_df["total_margin"] = city_df["var_c"] - city_df["store_cost"]
    city_df["cm_per_order"] = (city_df["total_margin"] / city_df["orders"]).round(2)

    # Store-level night table (use DuckDB rounding & unrounded var_c/order to match economics.py)
    store_df = con.execute(
        f"""
        SELECT
            store_id,
            city,
            count(*)::BIGINT AS orders,
            sum(net_revenue - rider_cost - packaging_cost) AS var_c,
            sum(store_cost) AS alloc_store_cost
        FROM fact
        WHERE {where_sql} AND is_night
        GROUP BY 1, 2
        ORDER BY city, store_id
        """
    ).fetchdf()

    if not store_df.empty:
        rows_out = []
        for _, row in store_df.iterrows():
            n_sn_s, sc_s = _matching_store_nights_cost(
                con, [row["city"]], [row["store_id"]], week_range
            )
            sc_use = float(row["alloc_store_cost"]) if uses_alloc else sc_s
            orders_s = int(row["orders"])
            var_c_s = float(row["var_c"])
            rounded = con.execute(
                """
                SELECT
                    round(? * 1.0 / nullif(?, 0), 2),
                    round(? / nullif(?, 0), 2),
                    round(? / nullif(? / nullif(?, 0), 0), 2),
                    round(? - ?, 2),
                    round((? - ?) / nullif(?, 0), 2)
                """,
                [
                    orders_s, n_sn_s,
                    var_c_s, orders_s,
                    fixed_rate, var_c_s, orders_s,
                    var_c_s, sc_use,
                    var_c_s, sc_use, orders_s,
                ],
            ).fetchone()
            rows_out.append(
                {
                    "store_id": row["store_id"],
                    "city": row["city"],
                    "store_nights": n_sn_s,
                    "orders": orders_s,
                    "var_c": var_c_s,
                    "alloc_store_cost": float(row["alloc_store_cost"]),
                    "store_cost": round(sc_use, 2),
                    "orders_per_store_night": float(rounded[0]) if rounded[0] is not None else None,
                    "var_c_per_order": float(rounded[1]) if rounded[1] is not None else None,
                    "break_even_per_night": float(rounded[2]) if rounded[2] is not None else None,
                    "total_margin": float(rounded[3]),
                    "cm_per_order": float(rounded[4]) if rounded[4] is not None else None,
                }
            )
        store_df = pd.DataFrame(rows_out)

    con.close()
    return {
        "empty": False,
        "store_cost_mode": "allocated" if uses_alloc else "grid",
        "store_nights_count": n_sn_grid,
        "fixed_rate": fixed_rate,
        "waterfall_df": wf_df,
        "hourly_df": hourly_df,
        "city_df": city_df,
        "store_df": store_df,
    }


def query_customers(
    cities: Sequence[str] | None = None,
    stores: Sequence[str] | None = None,
    week_range: tuple[int, int] = (1, 16),
    period: str = "All",
    hours: Sequence[int] | None = None,
    groups: Sequence[str] | None = None,
) -> dict:
    """Query descriptive customer repeat and frequency metrics."""
    con = connect_app_data()
    clauses, _ = _where_clauses(
        con, cities, stores, week_range, period, hours, groups, since_launch_only=True
    )
    where_sql = " AND ".join(clauses) if clauses else "1 = 1"

    freq_df = con.execute(
        f"""
        SELECT customer_id, count(*)::BIGINT AS orders
        FROM fact
        WHERE {where_sql}
        GROUP BY 1
        """
    ).fetchdf()

    # Descriptive night repeat rate (matching Q8 when unfiltered since launch)
    night_repeat_df = con.execute(
        f"""
        SELECT customer_id, count(*)::BIGINT AS n
        FROM fact
        WHERE {where_sql} AND is_night
        GROUP BY 1
        """
    ).fetchdf()

    # Tenure distribution from customers.parquet (filtered by customer city if set)
    ten_clauses = []
    if cities is not None:
        if len(cities) == 0:
            ten_clauses.append("1 = 0")
        else:
            ten_clauses.append(f"city IN ({_sql_list_str(cities)})")
    ten_where = " AND ".join(ten_clauses) if ten_clauses else "1 = 1"
    tenure_df = con.execute(
        f"SELECT tenure_days FROM customers WHERE {ten_where}"
    ).fetchdf()
    con.close()

    night_repeat_pct = (
        round(100.0 * float((night_repeat_df["n"] >= 2).mean()), 2)
        if not night_repeat_df.empty
        else None
    )
    return {
        "active_customers": int(len(freq_df)),
        "night_customers": int(len(night_repeat_df)),
        "night_repeat_pct": night_repeat_pct,
        "freq_df": freq_df,
        "tenure_df": tenure_df,
    }


def load_static_outputs() -> dict:
    """Load precomputed JSON/CSV/MD outputs for Experiment, Economics sensitivity, and Data Quality."""
    return {
        "economics": json.loads((OUTPUTS_DIR / "economics.json").read_text(encoding="utf-8")),
        "experiment": json.loads((OUTPUTS_DIR / "experiment.json").read_text(encoding="utf-8")),
        "robustness": json.loads((OUTPUTS_DIR / "robustness.json").read_text(encoding="utf-8")),
        "weekly_df": pd.read_csv(OUTPUTS_DIR / "weekly.csv"),
        "sensitivity_df": pd.read_csv(OUTPUTS_DIR / "sensitivity.csv"),
        "data_quality_md": (OUTPUTS_DIR / "data_quality.md").read_text(encoding="utf-8"),
        "answers_md": (OUTPUTS_DIR / "answers.md").read_text(encoding="utf-8"),
    }


MAX_OBSERVED_STORE_NIGHT_LOAD = 66
NIGHTS_POST_LAUNCH = 56
FIXED_COST_PER_STORE_NIGHT = 2300.0


def simulate_consolidation(
    econ_static: dict,
    stores_kept: dict[str, int],
    demand_retained_pct: float = 100.0,
    extra_rider_cost: float = 0.0,
) -> dict:
    """Compute store-consolidation scenario table by city (scenarios, not forecasts)."""
    retained = float(demand_retained_pct) / 100.0
    extra = float(extra_rider_cost)

    city_order = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]
    by_city_night = {
        r["city"]: r for r in econ_static["by_city"] if r["is_night"]
    }

    rows = []
    untested_cities = []
    total_today = 0.0
    total_scenario = 0.0
    total_orders = 0.0
    total_store_nights = 0

    for city in city_order:
        base = by_city_night[city]
        k = int(stores_kept.get(city, 4))
        cur_orders = float(base["orders"])
        var_c = float(base["variable_contribution"])
        today_margin = float(base["total_margin"])
        total_today += today_margin

        if k <= 0:
            margin = 0.0
            ord_per_sn = 0.0
            min_ret_pct = None
            untested = False
            sc_orders = 0.0
            sc_sn = 0
        else:
            sc_orders = retained * cur_orders
            sc_sn = NIGHTS_POST_LAUNCH * k
            adj_var_c = var_c - extra * cur_orders
            fixed = sc_sn * FIXED_COST_PER_STORE_NIGHT
            margin = retained * adj_var_c - fixed
            ord_per_sn = sc_orders / sc_sn
            min_ret_pct = (fixed / adj_var_c) * 100.0 if adj_var_c > 0 else None
            untested = ord_per_sn > MAX_OBSERVED_STORE_NIGHT_LOAD
            if untested:
                untested_cities.append(f"{city} ({ord_per_sn:.2f})")

        total_scenario += margin
        total_orders += sc_orders
        total_store_nights += sc_sn

        rows.append(
            {
                "city": city,
                "stores_kept": k,
                "orders_per_store_night": round(ord_per_sn, 2) if k > 0 else 0.0,
                "margin": round(margin, 2),
                "change_from_today": round(margin - today_margin, 2),
                "min_retention_needed_pct": round(min_ret_pct, 2) if min_ret_pct is not None else None,
                "untested_load": untested,
            }
        )

    return {
        "rows": rows,
        "total_today_margin": round(total_today, 2),
        "total_scenario_margin": round(total_scenario, 2),
        "total_change_from_today": round(total_scenario - total_today, 2),
        "total_orders_per_store_night": round(total_orders / total_store_nights, 2)
        if total_store_nights > 0
        else 0.0,
        "untested_cities": untested_cities,
        "max_observed_load": MAX_OBSERVED_STORE_NIGHT_LOAD,
    }
