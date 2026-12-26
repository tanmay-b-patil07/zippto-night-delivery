"""Minimal Zippto Night Owl dashboard (Phase 2 deploy skeleton).

Reads only derived parquet files in app_data/.
"""

from pathlib import Path

import duckdb
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent
APP_DATA_DIR = PROJECT_ROOT / "app_data"

st.set_page_config(page_title="Zippto Night Owl", layout="wide")


@st.cache_data
def load_kpis() -> dict[str, float | int]:
    """Compute the four headline KPIs directly from app_data/ parquet files."""
    fact_path = (APP_DATA_DIR / "fact.parquet").as_posix()
    store_nights_path = (APP_DATA_DIR / "store_nights.parquet").as_posix()
    assignment_path = (APP_DATA_DIR / "assignment.parquet").as_posix()
    cost_path = (APP_DATA_DIR / "cost.parquet").as_posix()

    con = duckdb.connect(":memory:")
    con.execute(f"CREATE VIEW fact AS SELECT * FROM read_parquet('{fact_path}')")
    con.execute(f"CREATE VIEW store_nights AS SELECT * FROM read_parquet('{store_nights_path}')")
    con.execute(f"CREATE VIEW assignment AS SELECT * FROM read_parquet('{assignment_path}')")
    con.execute(f"CREATE VIEW cost AS SELECT * FROM read_parquet('{cost_path}')")

    delivered_orders = con.execute("SELECT count(*) FROM fact").fetchone()[0]
    night_share_pct = con.execute(
        "SELECT round(100 * avg(is_night::INT), 2) FROM fact WHERE since_launch"
    ).fetchone()[0]
    night_cm_per_order = con.execute(
        """
        SELECT round(
            (
                sum(net_revenue - rider_cost - packaging_cost)
                - (SELECT count(*) FROM store_nights)
                  * (SELECT night_store_cost_per_store_per_night_inr FROM cost)
            ) / count(*),
            2
        )
        FROM fact
        WHERE since_launch AND is_night
        """
    ).fetchone()[0]
    lift_pct = con.execute(
        """
        WITH n AS (
            SELECT customer_id, count(*) AS k
            FROM fact
            WHERE since_launch AND is_night
            GROUP BY 1
        ),
        g AS (
            SELECT experiment_group, sum(coalesce(k, 0)) * 1.0 / count(*) AS per_user
            FROM assignment
            LEFT JOIN n USING (customer_id)
            GROUP BY 1
        )
        SELECT round(100 * (f.per_user / c.per_user - 1), 2)
        FROM g f, g c
        WHERE f.experiment_group = 'free_delivery' AND c.experiment_group = 'control'
        """
    ).fetchone()[0]
    con.close()

    return {
        "delivered_orders": delivered_orders,
        "night_share_pct": night_share_pct,
        "night_cm_per_order": night_cm_per_order,
        "lift_pct": lift_pct,
    }


st.title("Zippto Night Owl")
st.caption("Night delivery (00:00–04:00 IST) launched 28 Sep 2026 across 4 cities.")

kpis = load_kpis()

c1, c2, c3, c4 = st.columns(4)
c1.metric("Clean Delivered Orders (16w)", f"{kpis['delivered_orders']:,}")
c2.metric("Night Order Share (since launch)", f"{kpis['night_share_pct']:.2f}%")
c3.metric("Night Margin / Order", f"₹{kpis['night_cm_per_order']:.2f}")
c4.metric("Free-Delivery Night Order Lift", f"+{kpis['lift_pct']:.2f}%")

st.info("Phase 2 skeleton deployed from derived parquet tables in `app_data/`.")
