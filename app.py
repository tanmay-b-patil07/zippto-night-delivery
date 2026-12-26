"""Zippto Night Owl — Full 5-page Streamlit Dashboard (Phase 5).

Reads ONLY derived parquet files in app_data/ and summaries in outputs/.
Never recomputes store_cost per order after filtering.
"""

from pathlib import Path

import altair as alt
import duckdb
import pandas as pd
import streamlit as st

import dashboard_data as dd

PROJECT_ROOT = Path(__file__).resolve().parent
APP_DATA_DIR = PROJECT_ROOT / "app_data"

st.set_page_config(page_title="Zippto Night Owl", layout="wide")


@st.cache_data
def load_kpis() -> dict[str, float | int]:
    """Compute the four headline unfiltered KPIs directly from app_data/ parquet files."""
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


@st.cache_data
def get_filter_meta() -> dict:
    return dd.build_filter_metadata()


@st.cache_data
def get_static() -> dict:
    return dd.load_static_outputs()


def _init_filter_state(meta: dict) -> None:
    stores_all = sorted(meta["stores_df"]["store_id"].tolist())
    defaults = {
        "f_cities": meta["cities"],
        "f_stores": stores_all,
        "f_weeks": (1, 16),
        "f_period": "All",
        "f_hours": meta["hours"],
        "f_groups": meta["groups"],
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _reset_filters(meta: dict) -> None:
    st.session_state["f_cities"] = meta["cities"]
    st.session_state["f_stores"] = sorted(meta["stores_df"]["store_id"].tolist())
    st.session_state["f_weeks"] = (1, 16)
    st.session_state["f_period"] = "All"
    st.session_state["f_hours"] = meta["hours"]
    st.session_state["f_groups"] = meta["groups"]


PAGE_ACTIVE_FILTERS = {
    "Overview": {"city", "store", "week", "period", "hour", "group"},
    "Economics": {"city", "store", "week", "period", "hour", "group"},
    "Customers": {"city", "store", "week", "period", "hour", "group"},
    "Experiment": {"city"},
    "Scenarios": set(),
    "Data Quality": set(),
}


def render_sidebar(meta: dict) -> tuple[str, dict]:
    _init_filter_state(meta)
    st.sidebar.title("Zippto Night Owl")
    page = st.sidebar.radio(
        "Page",
        ["Overview", "Economics", "Customers", "Experiment", "Scenarios", "Data Quality"],
    )
    active = PAGE_ACTIVE_FILTERS[page]
    st.sidebar.markdown("---")
    st.sidebar.subheader("Filters")
    if active:
        st.sidebar.caption(f"**Active on {page}:** " + ", ".join(sorted(active)))
    else:
        st.sidebar.caption(f"**Active on {page}:** None (full dataset audit)")

    st.sidebar.button(
        "Reset filters",
        on_click=_reset_filters,
        args=(meta,),
        use_container_width=True,
    )

    cities = st.sidebar.multiselect(
        "City",
        options=meta["cities"],
        key="f_cities",
        disabled="city" not in active,
    )

    # Narrow store options to selected cities when city filter is active
    stores_df = meta["stores_df"]
    if "city" in active and cities:
        avail_stores = sorted(stores_df[stores_df["city"].isin(cities)]["store_id"].tolist())
    else:
        avail_stores = sorted(stores_df["store_id"].tolist())

    if "store" in active:
        current_stores = [s for s in st.session_state["f_stores"] if s in avail_stores]
        if not current_stores and len(cities) == len(meta["cities"]):
            current_stores = avail_stores
        stores = st.sidebar.multiselect(
            "Store",
            options=avail_stores,
            default=current_stores,
            disabled=False,
        )
    else:
        stores = st.sidebar.multiselect(
            "Store (disabled on this page)",
            options=avail_stores,
            default=avail_stores,
            disabled=True,
        )

    week_range = st.sidebar.slider(
        "Week (1–8 pre-launch, 9–16 post-launch)",
        min_value=1,
        max_value=16,
        key="f_weeks",
        disabled="week" not in active,
    )

    period = st.sidebar.radio(
        "Day / Night",
        options=["All", "Day", "Night"],
        horizontal=True,
        key="f_period",
        disabled="period" not in active,
    )

    hours = st.sidebar.multiselect(
        "Hour (IST)",
        options=meta["hours"],
        key="f_hours",
        disabled="hour" not in active,
    )

    groups = st.sidebar.multiselect(
        "Experiment group",
        options=meta["groups"],
        key="f_groups",
        disabled="group" not in active,
    )

    st.sidebar.markdown("---")
    st.sidebar.caption(
        "Night = 00:00–04:00 IST. Launch = 28 Sep 2026 (Week 9). "
        "Contribution margin is **not** net profit."
    )

    filters = {
        "cities": cities if "city" in active else None,
        "stores": stores if "store" in active else None,
        "week_range": week_range if "week" in active else (1, 16),
        "period": period if "period" in active else "All",
        "hours": hours if "hour" in active else None,
        "groups": groups if "group" in active else None,
    }
    return page, filters


def _fmt_inr(value: float, decimals: int = 2) -> str:
    """Format INR values cleanly with negative sign before the rupee symbol (-₹)."""
    if abs(value) < 10 ** (-decimals) / 2:
        value = 0.0
    sign = "-" if value < 0 else ""
    return f"{sign}₹{abs(value):,.{decimals}f}"


def _cm_disclaimer() -> None:
    st.caption(
        "**Note:** Contribution margin is **not** net profit — it excludes overhead, tech, marketing, "
        "and other costs not listed in `cost_sheet.json`."
    )


def render_overview(filters: dict) -> None:
    st.title("Overview")
    st.caption("Pre-launch weeks: **W1–W8** (3 Aug–27 Sep 2026) | Post-launch weeks: **W9–W16** (28 Sep–22 Nov 2026).")
    data = dd.query_overview(**filters)

    if data["total_orders"] == 0:
        st.warning("No orders match the current filters. Adjust filters or click **Reset filters**.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Delivered Orders (selected weeks)", f"{data['total_orders']:,}")
    if data["sl_orders"] == 0:
        st.info("Selected weeks are entirely **pre-launch (W1–W8)**. Post-launch KPIs appear for W9–W16.")
    else:
        c2.metric("Night Share (since launch)", f"{data['night_share_pct']:.2f}%")
        c3.metric("Net GMV (since launch)", _fmt_inr(data["net_gmv"]))
        c4.metric(
            f"CM / Order ({'allocated' if data['store_cost_mode'] == 'allocated' else 'grid'})",
            _fmt_inr(data["cm_per_order"]),
        )
        c5, c6, c7, c8 = st.columns(4)
        c5.metric("AOV (since launch)", _fmt_inr(data["aov"]))
        c6.metric("On-time % (since launch)", f"{data['on_time_pct']:.2f}%")
        c7.metric("Refund Rate (since launch)", f"{data['refund_rate_pct']:.2f}%")
        c8.metric("Store Cost Subtracted", _fmt_inr(data["store_cost"], 0))
        if data["store_cost_mode"] == "allocated":
            st.info(
                "Hour or experiment-group filter is active: store cost uses the **precomputed allocation** "
                "per order and is **not** recomputed after filtering."
            )

    st.subheader("Weekly Orders (Pre-launch W1–W8 vs Post-launch W9–W16)")
    wk_df = data["weekly_df"]
    chart = (
        alt.Chart(wk_df)
        .mark_bar(size=22)
        .encode(
            x=alt.X(
                "week:Q",
                title="Week (1–8 pre-launch, 9–16 post-launch)",
                scale=alt.Scale(domain=[0.5, 16.5]),
                axis=alt.Axis(values=list(range(1, 17)), format="d"),
            ),
            y=alt.Y("orders:Q", title="Delivered orders"),
            color=alt.Color("band:N", title="Band"),
            tooltip=["week", "phase", "band", "orders"],
        )
        .properties(height=340)
    )
    rule = (
        alt.Chart(pd.DataFrame({"week": [8.5]}))
        .mark_rule(strokeDash=[4, 4], color="red", strokeWidth=2)
        .encode(x="week:Q")
    )
    st.altair_chart(chart + rule, use_container_width=True)
    _cm_disclaimer()


def render_economics(filters: dict, static: dict) -> None:
    st.title("Economics")
    st.caption("Post-launch unit economics (W9–W16). Night fixed store cost = ₹2,300 per store-night.")
    data = dd.query_economics(**filters)

    if data["empty"]:
        st.warning("No post-launch orders match the current filters. Select W9–W16 or click **Reset filters**.")
        return

    if data["store_cost_mode"] == "allocated":
        st.info(
            "Hour or experiment-group filter is active: store cost uses the **precomputed allocated** "
            "values from `fact.parquet` and is **not** recomputed after filtering."
        )
    else:
        st.caption(
            f"Store cost comes from the matching **`store_nights` grid** "
            f"({data['store_nights_count']} store-nights × ₹{data['fixed_rate']:,.0f})."
        )

    wf_df = data["waterfall_df"].copy()
    night_row = wf_df[wf_df["is_night"] == True]  # noqa: E712

    # Headline break-even comparison
    econ_static = static["economics"]
    if not night_row.empty:
        n_orders = int(night_row["orders"].iloc[0])
        n_vc = float(night_row["variable_contribution"].iloc[0])
        n_sc = float(night_row["store_cost"].iloc[0])
        n_vc_per_ord = n_vc / n_orders
        be_orders = data["fixed_rate"] / n_vc_per_ord if n_vc_per_ord > 0 else float("inf")
        actual_per_sn = (
            n_orders / data["store_nights_count"]
            if data["store_nights_count"] > 0 and data["store_cost_mode"] == "grid"
            else None
        )
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Night Variable Contrib", _fmt_inr(n_vc, 0))
        c2.metric(
            f"Night Store Cost ({data['store_cost_mode']})",
            _fmt_inr(n_sc, 0),
        )
        c3.metric("Break-even Orders / Store-night", f"{be_orders:.2f}")
        c4.metric(
            "Actual Orders / Store-night",
            f"{actual_per_sn:.2f}" if actual_per_sn is not None else "N/A (allocated)",
        )

    # 1. Margin waterfall
    st.subheader("Margin Waterfall (Day vs Night)")
    show_wf = wf_df[
        [
            "period",
            "orders",
            "net_revenue",
            "rider_cost",
            "packaging_cost",
            "variable_contribution",
            "store_cost",
            "total_margin",
            "cm_per_order",
        ]
    ].copy()
    for col in ["net_revenue", "rider_cost", "packaging_cost", "variable_contribution", "store_cost", "total_margin", "cm_per_order"]:
        show_wf[col] = show_wf[col].round(2)
    st.dataframe(show_wf, use_container_width=True, hide_index=True)

    # 2. Margin by hour and city
    col_l, col_r = st.columns(2)
    with col_l:
        st.subheader("Contribution Margin / Order by Hour (IST)")
        hr_chart = (
            alt.Chart(data["hourly_df"])
            .mark_bar()
            .encode(
                x=alt.X("hr:O", title="Hour (IST)"),
                y=alt.Y("cm_per_order:Q", title="CM / order (₹)"),
                color=alt.Color("band:N", title="Band"),
                tooltip=["hr", "band", "orders", "cm_per_order"],
            )
            .properties(height=300)
        )
        st.altair_chart(hr_chart, use_container_width=True)
        st.caption("Hourly view always uses precomputed allocated `store_cost` for hours 0–3.")

    with col_r:
        st.subheader("Contribution Margin / Order by City")
        city_chart = (
            alt.Chart(data["city_df"])
            .mark_bar()
            .encode(
                x=alt.X("city:N", title="City"),
                xOffset="band:N",
                y=alt.Y("cm_per_order:Q", title="CM / order (₹)"),
                color=alt.Color("band:N", title="Band"),
                tooltip=["city", "band", "orders", "total_margin", "cm_per_order"],
            )
            .properties(height=300)
        )
        st.altair_chart(city_chart, use_container_width=True)

    # 3. City-to-store drill-down (night stores)
    st.subheader("City-to-Store Drill-Down (Night Orders)")
    store_df = data["store_df"]
    if store_df.empty:
        st.info("No night orders in the current filter selection.")
    else:
        city_opts = ["All selected cities"] + sorted(store_df["city"].unique().tolist())
        drill_city = st.selectbox("Drill into city", options=city_opts)
        view_df = store_df if drill_city == "All selected cities" else store_df[store_df["city"] == drill_city]
        st.dataframe(
            view_df[
                [
                    "store_id",
                    "city",
                    "store_nights",
                    "orders",
                    "orders_per_store_night",
                    "var_c_per_order",
                    "break_even_per_night",
                    "total_margin",
                    "cm_per_order",
                ]
            ].sort_values("total_margin", ascending=False),
            use_container_width=True,
            hide_index=True,
        )

    # 4. Interactive scenario sliders (clearly labeled as scenarios, not forecasts)
    st.subheader("Night Margin Scenarios (Scenarios, Not Forecasts)")
    st.caption(
        "Adjust one or more levers relative to the **unfiltered post-launch night baseline** "
        f"(29,343 orders, 896 store-nights, {_fmt_inr(-24.36)} CM/order). "
        "**Night volume scenarios hold per-order variable economics fixed.**"
    )
    sc1, sc2, sc3 = st.columns(3)
    s_store = sc1.slider("Store cost change (%)", -30, 30, 0, step=5)
    s_rider = sc2.slider("Rider cost change (%)", -30, 30, 0, step=5)
    s_vol = sc3.slider("Night volume change (%)", -30, 30, 0, step=5)

    wf_static_night = next(r for r in econ_static["waterfall"] if r["is_night"])
    base_ord = wf_static_night["orders"]
    base_rev = wf_static_night["net_revenue"]
    base_rider = wf_static_night["rider_cost"]
    base_pkg = wf_static_night["packaging_cost"]
    base_store = wf_static_night["store_cost"]

    per_ord_var = (base_rev - base_rider * (1 + s_rider / 100.0) - base_pkg) / base_ord
    scen_orders = base_ord * (1 + s_vol / 100.0)
    scen_store = base_store * (1 + s_store / 100.0)
    scen_total_margin = scen_orders * per_ord_var - scen_store
    scen_cm = scen_total_margin / scen_orders
    scen_be = (scen_store / econ_static["total_store_nights"]) / per_ord_var if per_ord_var > 0 else float("inf")

    delta_cm = scen_cm - wf_static_night["cm_per_order"]
    m1, m2, m3 = st.columns(3)
    m1.metric(
        "Scenario Night CM / Order",
        _fmt_inr(scen_cm),
        delta=None if abs(delta_cm) < 0.005 else f"{delta_cm:+.2f}",
    )
    m2.metric("Scenario 8-Week Night Margin", _fmt_inr(scen_total_margin, 0))
    m3.metric("Scenario Break-even / Store-night", f"{scen_be:.2f}")

    # Refund sensitivity reference table (drop is_night column)
    st.subheader("Refund Sensitivity (Unfiltered Post-Launch)")
    sens_df = pd.DataFrame(econ_static["refund_sensitivity"]).drop(columns=["is_night"], errors="ignore")
    st.dataframe(sens_df, use_container_width=True, hide_index=True)
    _cm_disclaimer()


def render_customers(filters: dict) -> None:
    st.title("Customers")
    st.caption(
        "Descriptive customer metrics (post-launch W9–W16). "
        "Note: repeat rate has **no control group or pre-launch night baseline**."
    )
    data = dd.query_customers(**filters)
    if data["active_customers"] == 0:
        st.warning("No customers match the current filters. Adjust filters or click **Reset filters**.")
        return

    c1, c2, c3 = st.columns(3)
    c1.metric("Active Customers (filtered)", f"{data['active_customers']:,}")
    c2.metric("Night Customers (filtered)", f"{data['night_customers']:,}")
    c3.metric(
        "Night Repeat Rate (2+ night orders)",
        f"{data['night_repeat_pct']:.2f}%" if data["night_repeat_pct"] is not None else "N/A",
    )

    col_l, col_r = st.columns(2)
    with col_l:
        st.subheader("Order Count Distribution (Active Customers)")
        freq_binned = data["freq_df"]["orders"].clip(upper=15).value_counts().sort_index().reset_index()
        freq_binned.columns = ["orders_capped_15", "customers"]
        st.altair_chart(
            alt.Chart(freq_binned)
            .mark_bar()
            .encode(
                x=alt.X("orders_capped_15:O", title="Orders (15 = 15+)"),
                y=alt.Y("customers:Q", title="Customers"),
                tooltip=["orders_capped_15", "customers"],
            )
            .properties(height=280),
            use_container_width=True,
        )
    with col_r:
        st.subheader("Customer Tenure at Launch (Days)")
        st.altair_chart(
            alt.Chart(data["tenure_df"])
            .mark_bar()
            .encode(
                x=alt.X("tenure_days:Q", bin=alt.Bin(maxbins=25), title="Tenure (days)"),
                y=alt.Y("count():Q", title="Customers"),
            )
            .properties(height=280),
            use_container_width=True,
        )


def render_experiment(filters: dict, static: dict) -> None:
    st.title("Experiment: Free Night Delivery")
    st.info(
        "**All precomputed statistics on this page cover all 42,000 assigned customers (zeros included) "
        "and do NOT change with sidebar filters.** Only the **City** filter highlights cities in the exploratory table below."
    )

    exp = static["experiment"]
    rob = static["robustness"]
    srm = exp["srm"]
    nf = exp["metrics"]["night_orders_per_user"]
    vc = exp["metrics"]["var_c_per_user"]
    tr = exp["trend"]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Assigned Users", f"{srm['n_total']:,}")
    c2.metric("SRM p-value (50/50 check)", f"{srm['p_value']:.4f}")
    c3.metric("Night Orders / User Lift", f"+{nf['diff']:.4f}", delta=f"+{nf['lift_pct']:.2f}%")
    c4.metric("Var Contrib / User Diff", _fmt_inr(vc["diff"]))
    st.caption(
        f"Var contrib / user: raw Welch `p = {vc['p_value']:.4f}`, "
        f"6-outcome Holm-adjusted `p = {next(h['holm_p_value'] for h in rob['holm_correction'] if h['outcome'] == 'var_c_per_user'):.4f}`."
    )

    # Tenure imbalance note
    tb = rob["balance"]["tenure_days"]
    cb = rob["balance"]["city"]
    ols_nf = rob["tenure_adjusted_ols_hc2"]["night_orders_per_user"]
    ols_vc = rob["tenure_adjusted_ols_hc2"]["var_c_per_user"]
    st.warning(
        f"**Balance / Tenure note:** City balance passes (`p = {cb['p_value']:.4f}`). "
        f"Tenure shows a small imbalance: free delivery averages **{tb['free_mean']:.2f}** days vs control **{tb['control_mean']:.2f}** days "
        f"(diff `{tb['diff']:+.2f}` days, `p = {tb['p_value']:.4f}`). "
        f"Adjusting for tenure with HC2 OLS barely changes the estimates: night orders **`+{ols_nf['coef']:.4f}`** "
        f"and variable contribution **`{_fmt_inr(ols_vc['coef'])}`**."
    )

    # Main outcomes table with raw + Holm-adjusted p-values
    st.subheader("Main Outcomes (Raw & Holm–Bonferroni Adjusted p-values)")
    holm_df = pd.DataFrame(rob["holm_correction"])
    holm_df["95% CI"] = holm_df.apply(lambda r: f"[{r['ci_low']:.4f}, {r['ci_high']:.4f}]", axis=1)
    st.dataframe(
        holm_df[["outcome", "diff", "95% CI", "raw_p_value", "holm_p_value", "significant_at_0_05"]],
        use_container_width=True,
        hide_index=True,
    )
    st.caption(
        "Under 6-outcome Holm correction, **variable contribution per user** moves from raw `p = 0.0140` "
        "to adjusted `p = 0.0559` (borderline / weaker than the frequency lift)."
    )

    # Weekly lift chart
    st.subheader("Weekly Night-Order Lift (Post-launch Weeks 1–8)")
    wk_df = static["weekly_df"].copy()
    wk_chart = (
        alt.Chart(wk_df)
        .mark_line(point=True)
        .encode(
            x=alt.X("week:O", title="Post-launch week (1 = W9 overall, 8 = W16 overall)"),
            y=alt.Y("lift_pct:Q", title="Night-order lift (%)"),
            tooltip=["week", "free_per_user", "control_per_user", "diff", "lift_pct", "p_value"],
        )
        .properties(height=300)
    )
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(strokeDash=[4, 4], color="gray").encode(y="y:Q")
    st.altair_chart(wk_chart + zero, use_container_width=True)
    st.caption(
        f"Clustered trend test (`treatment × week` with week FE, clustered by `customer_id`): "
        f"slope = **`{tr['slope']:.4f}`** orders/user/week (95% CI `[{tr['ci_low']:.4f}, {tr['ci_high']:.4f}]`, `p = {tr['p_value']:.2e}`)."
    )

    # Exploratory city results
    st.subheader("Experiment Effect by City (Exploratory)")
    st.caption(
        "Uses **customer's city** (`customers.city`) as denominator. Labelled **exploratory** — "
        "joint `treatment × city` interaction tests (HC2) are **not** significant at α=0.05."
    )
    sel_cities = filters["cities"]
    city_rows = []
    for c in rob["city_effects_exploratory"]:
        if sel_cities is not None and len(sel_cities) == 0:
            continue
        if sel_cities is not None and c["city"] not in sel_cities:
            continue
        nf_c = c["night_orders"]
        vc_c = c["var_c_per_user"]
        city_rows.append(
            {
                "City": c["city"],
                "Label": "Exploratory",
                "n (free / ctrl)": f"{c['n_free']:,} / {c['n_control']:,}",
                "Night Orders Diff": nf_c["diff"],
                "Night Orders 95% CI": f"[{nf_c['ci_low']:.4f}, {nf_c['ci_high']:.4f}]",
                "Var Contrib Diff (₹)": round(vc_c["diff"], 2),
                "Var Contrib 95% CI": f"[{_fmt_inr(vc_c['ci_low'])}, {_fmt_inr(vc_c['ci_high'])}]",
            }
        )
    if city_rows:
        st.dataframe(pd.DataFrame(city_rows), use_container_width=True, hide_index=True)
    else:
        st.warning("No cities selected in the sidebar.")
    it_nf = rob["city_interaction_tests"]["night_orders_per_user"]
    it_vc = rob["city_interaction_tests"]["var_c_per_user"]
    st.caption(
        f"Joint `treatment × city` interaction (HC2): "
        f"night orders `chi2 = {it_nf['chi2_stat']:.3f}`, `p = {it_nf['p_value']:.4f}` | "
        f"var contrib `chi2 = {it_vc['chi2_stat']:.3f}`, `p = {it_vc['p_value']:.4f}`."
    )
    _cm_disclaimer()


def _init_scenario_state() -> None:
    defaults = {
        "sc_Bengaluru": 4,
        "sc_Mumbai": 4,
        "sc_Gurugram": 4,
        "sc_Hyderabad": 4,
        "sc_retained": 100,
        "sc_extra_rider": 0,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _apply_scenario_preset(preset: str) -> None:
    if preset == "Proposal":
        st.session_state["sc_Bengaluru"] = 3
        st.session_state["sc_Mumbai"] = 3
        st.session_state["sc_Gurugram"] = 1
        st.session_state["sc_Hyderabad"] = 1
    else:  # Today / Reset
        st.session_state["sc_Bengaluru"] = 4
        st.session_state["sc_Mumbai"] = 4
        st.session_state["sc_Gurugram"] = 4
        st.session_state["sc_Hyderabad"] = 4
        st.session_state["sc_retained"] = 100
        st.session_state["sc_extra_rider"] = 0


def render_scenarios(static: dict) -> None:
    st.title("Scenarios")
    st.info(
        "**These are scenarios, not forecasts.** The model has **no capacity or delivery-time limits**, "
        "so it always favours fewer stores. Sidebar filters do not apply to this page."
    )
    _init_scenario_state()

    econ_static = static["economics"]
    exp_static = static["experiment"]

    # ------------------------------------------------------------------
    # 1. Store consolidation simulator
    # ------------------------------------------------------------------
    st.subheader("1. Store Consolidation Simulator (8-week Post-Launch Window)")

    b1, b2, b3, _ = st.columns([1, 1, 1, 3])
    b1.button("Today", on_click=_apply_scenario_preset, args=("Today",), use_container_width=True)
    b2.button("Proposal", on_click=_apply_scenario_preset, args=("Proposal",), use_container_width=True)
    b3.button("Reset", on_click=_apply_scenario_preset, args=("Reset",), use_container_width=True)

    c1, c2, c3, c4 = st.columns(4)
    s_ben = c1.slider("Bengaluru stores kept", 0, 4, key="sc_Bengaluru")
    s_mum = c2.slider("Mumbai stores kept", 0, 4, key="sc_Mumbai")
    s_gur = c3.slider("Gurugram stores kept", 0, 4, key="sc_Gurugram")
    s_hyd = c4.slider("Hyderabad stores kept", 0, 4, key="sc_Hyderabad")

    p1, p2 = st.columns(2)
    retained_pct = p1.slider("Demand retained (%)", 50, 100, key="sc_retained")
    extra_rider = p2.slider("Extra rider cost per order (₹)", 0, 20, key="sc_extra_rider")

    sim = dd.simulate_consolidation(
        econ_static,
        stores_kept={
            "Bengaluru": s_ben,
            "Mumbai": s_mum,
            "Gurugram": s_gur,
            "Hyderabad": s_hyd,
        },
        demand_retained_pct=retained_pct,
        extra_rider_cost=extra_rider,
    )

    if sim["untested_cities"]:
        st.warning(
            f"**Untested load** (not capacity): average orders per store-night exceed "
            f"**{sim['max_observed_load']}** (the highest observed for any store on a single night) in: "
            + ", ".join(sim["untested_cities"])
            + ". Whether one store can sustain this load without hurting delivery times is **untested**."
        )

    m1, m2, m3 = st.columns(3)
    m1.metric("Scenario 8-Week Night Margin", _fmt_inr(sim["total_scenario_margin"]))
    m2.metric("Change vs Today", _fmt_inr(sim["total_change_from_today"]))
    m3.metric("Avg Orders / Store-night", f"{sim['total_orders_per_store_night']:.2f}")

    tbl_rows = []
    for r in sim["rows"]:
        if r["stores_kept"] == 0:
            ord_str = "—"
            ret_str = "— (0 stores)"
        else:
            ord_str = f"{r['orders_per_store_night']:.2f}" + (" (untested load)" if r["untested_load"] else "")
            ret_str = (
                f"{r['min_retention_needed_pct']:.1f}%"
                if r["min_retention_needed_pct"] is not None
                else "Unreachable"
            )
        tbl_rows.append(
            {
                "City": r["city"],
                "Stores Kept": r["stores_kept"],
                "Orders / Store-night": ord_str,
                "8w Margin": _fmt_inr(r["margin"]),
                "Change from Today": _fmt_inr(r["change_from_today"]),
                "Demand needed to break even (% of current)": ret_str,
            }
        )
    st.dataframe(pd.DataFrame(tbl_rows), use_container_width=True, hide_index=True)
    st.caption(
        "Formula per city: `margin = retained_share × (variable_contribution − extra_rider_cost × current_night_orders) − 56 × 2300 × stores_kept`. "
        "With 0 stores, margin is ₹0.00. Values above **100%** in *Demand needed to break even (% of current)* mean the city needs more demand than it has now. "
        "Contribution margin is **not** net profit."
    )

    # ------------------------------------------------------------------
    # 2. Day-order spillover card
    # ------------------------------------------------------------------
    st.markdown("---")
    st.subheader("2. Day-Order Spillover Card")
    day_exp = exp_static["metrics"]["day_orders_per_user"]
    sp1, sp2, sp3, sp4 = st.columns(4)
    sp1.metric("Free Delivery (day orders / user)", f"{day_exp['free_mean']:.4f}")
    sp2.metric("Control (day orders / user)", f"{day_exp['control_mean']:.4f}")
    sp3.metric("Difference (free − control)", f"{day_exp['diff']:+.4f}")
    sp4.metric("p-value (Welch)", f"{day_exp['p_value']:.4f}")
    st.caption(
        f"95% CI: **`[{day_exp['ci_low']:+.4f}, {day_exp['ci_high']:+.4f}]`** across all 42,000 assigned users — "
        "**no detectable effect** of free night delivery on day orders."
    )

    pre_post = econ_static["day_orders_pre_post"]
    st.markdown("**Weekly Day Orders — Pre-Launch vs Post-Launch (Before/After Comparison, Not Proof)**")
    pp1, pp2, pp3 = st.columns(3)
    pp1.metric("Pre-launch avg / week (W1–W8)", f"{pre_post['pre_launch_weekly_avg']:,.2f}")
    pp2.metric("Post-launch avg / week (W9–W16)", f"{pre_post['post_launch_weekly_avg']:,.2f}")
    pp3.metric(
        "Before/After Change",
        f"{pre_post['post_launch_weekly_avg'] - pre_post['pre_launch_weekly_avg']:+.2f}",
    )
    st.caption(
        "This is a descriptive **before/after comparison, not proof** of causality (seasonality or other trends could also move day orders)."
    )


def render_data_quality(static: dict) -> None:
    st.title("Data Quality & Definitions")
    st.markdown(static["data_quality_md"])
    with st.expander("View all 12 SQL answers (outputs/answers.md)"):
        st.markdown(static["answers_md"])


def main() -> None:
    meta = get_filter_meta()
    static = get_static()
    page, filters = render_sidebar(meta)

    if page == "Overview":
        render_overview(filters)
    elif page == "Economics":
        render_economics(filters, static)
    elif page == "Customers":
        render_customers(filters)
    elif page == "Experiment":
        render_experiment(filters, static)
    elif page == "Scenarios":
        render_scenarios(static)
    elif page == "Data Quality":
        render_data_quality(static)


if __name__ == "__main__":
    main()
