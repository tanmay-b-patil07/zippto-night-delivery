"""Build app_data/*.parquet from raw files using sql/clean.sql."""

import os
from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parent
RAW_DATA_DIR = PROJECT_ROOT / "1797833337810-zippto_night_owl_v1.1"
CLEAN_SQL_PATH = PROJECT_ROOT / "sql" / "clean.sql"
APP_DATA_DIR = PROJECT_ROOT / "app_data"


def build() -> None:
    """Run sql/clean.sql from the raw-file folder and export derived parquet tables."""
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    clean_sql = CLEAN_SQL_PATH.read_text(encoding="utf-8")

    con = duckdb.connect(":memory:")
    prev_cwd = Path.cwd()
    try:
        os.chdir(RAW_DATA_DIR)
        con.execute(clean_sql)
    finally:
        os.chdir(prev_cwd)

    fact_out = (APP_DATA_DIR / "fact.parquet").as_posix()
    store_nights_out = (APP_DATA_DIR / "store_nights.parquet").as_posix()
    assignment_out = (APP_DATA_DIR / "assignment.parquet").as_posix()
    cost_out = (APP_DATA_DIR / "cost.parquet").as_posix()
    customers_out = (APP_DATA_DIR / "customers.parquet").as_posix()

    con.execute(
        f"""
        COPY (
            SELECT
                ts,
                city,
                store_id,
                hr,
                is_night,
                since_launch,
                experiment_group,
                customer_id,
                gmv,
                refund_gmv,
                discount,
                delivery_fee,
                net_revenue,
                rider_cost,
                packaging_cost,
                store_cost,
                delivered_minutes,
                promised_minutes
            FROM fact
        ) TO '{fact_out}' (FORMAT PARQUET)
        """
    )
    con.execute(
        f"COPY (SELECT store_id, city, night FROM store_nights) TO '{store_nights_out}' (FORMAT PARQUET)"
    )
    con.execute(
        f"COPY (SELECT customer_id, experiment_group FROM assignment) TO '{assignment_out}' (FORMAT PARQUET)"
    )
    con.execute(
        f"COPY (SELECT * FROM cost) TO '{cost_out}' (FORMAT PARQUET)"
    )
    customers_csv = (RAW_DATA_DIR / "customers.csv").as_posix()
    con.execute(
        f"""
        COPY (
            SELECT
                c.customer_id,
                c.city,
                CAST(c.signup_date AS DATE) AS signup_date,
                CAST(a.assigned_at AS DATE) AS assigned_at,
                datediff('day', CAST(c.signup_date AS DATE), CAST(a.assigned_at AS DATE)) AS tenure_days
            FROM read_csv('{customers_csv}', header=true) c
            JOIN assignment a USING (customer_id)
        ) TO '{customers_out}' (FORMAT PARQUET)
        """
    )

    con.close()

    for name in (
        "fact.parquet",
        "store_nights.parquet",
        "assignment.parquet",
        "cost.parquet",
        "customers.parquet",
    ):
        p = APP_DATA_DIR / name
        print(f"Wrote {p.relative_to(PROJECT_ROOT)} ({p.stat().st_size:,} bytes)")


if __name__ == "__main__":
    build()
