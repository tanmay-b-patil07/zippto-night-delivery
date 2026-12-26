"""Phase 1 data-quality gate tests computed directly from sql/clean.sql."""

from pathlib import Path
import os

import duckdb
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DATA_DIR = PROJECT_ROOT / "1797833337810-zippto_night_owl_v1.1"
CLEAN_SQL_PATH = PROJECT_ROOT / "sql" / "clean.sql"


@pytest.fixture(scope="module")
def db():
    """Run sql/clean.sql in an in-memory DuckDB instance from the raw data folder."""
    sql = CLEAN_SQL_PATH.read_text(encoding="utf-8")
    con = duckdb.connect(":memory:")
    prev_cwd = Path.cwd()
    try:
        os.chdir(RAW_DATA_DIR)
        con.execute(sql)
    finally:
        os.chdir(prev_cwd)
    yield con
    con.close()


def test_raw_row_count(db):
    actual = db.execute("SELECT count(*) FROM raw_orders").fetchone()[0]
    assert actual == 340_249


def test_unique_order_ids(db):
    actual = db.execute("SELECT count(DISTINCT order_id) FROM raw_orders").fetchone()[0]
    assert actual == 336_547


def test_duplicates_removed(db):
    actual = db.execute(
        "SELECT count(*) - count(DISTINCT order_id) FROM raw_orders"
    ).fetchone()[0]
    assert actual == 3_702


def test_utc_rows(db):
    actual = db.execute(
        "SELECT count(*) FROM raw_orders WHERE ends_with(created_at, 'Z')"
    ).fetchone()[0]
    assert actual == 102_224


def test_city_variants(db):
    actual = db.execute(
        """
        SELECT count(*) FROM raw_orders
        WHERE city NOT IN ('Bengaluru', 'Mumbai', 'Gurugram', 'Hyderabad')
        """
    ).fetchone()[0]
    assert actual == 102_359
    null_after = db.execute(
        "SELECT count(*) FROM orders_typed WHERE city IS NULL"
    ).fetchone()[0]
    assert null_after == 0


def test_test_orders_unique(db):
    actual = db.execute(
        "SELECT count(*) FROM orders_dedup WHERE is_test"
    ).fetchone()[0]
    assert actual == 900


def test_clean_delivered(db):
    actual = db.execute("SELECT count(*) FROM fact").fetchone()[0]
    assert actual == 316_981


def test_store_nights(db):
    actual = db.execute("SELECT count(*) FROM store_nights").fetchone()[0]
    assert actual == 896


def test_store_cost(db):
    grid_cost = db.execute(
        """
        SELECT count(*) * (SELECT night_store_cost_per_store_per_night_inr FROM cost)
        FROM store_nights
        """
    ).fetchone()[0]
    fact_cost = db.execute("SELECT round(sum(store_cost), 2) FROM fact").fetchone()[0]
    assert grid_cost == 2_060_800
    assert fact_cost == 2_060_800


def test_no_orphan_refunds(db):
    actual = db.execute(
        """
        SELECT count(*) FROM refunds r
        LEFT JOIN (
            SELECT order_id FROM orders_dedup
            WHERE status = 'DELIVERED' AND NOT is_test
        ) d USING (order_id)
        WHERE d.order_id IS NULL
        """
    ).fetchone()[0]
    assert actual == 0


# ---------------------------------------------------------------------------
# Phase 2 gates (computed directly from sql/clean.sql + sql/questions.sql)
# ---------------------------------------------------------------------------


def test_q2_net_gmv_by_city(db):
    rows = db.execute(
        """
        SELECT city, round(sum(gmv - refund_gmv), 2) AS net_gmv
        FROM fact WHERE since_launch GROUP BY 1 ORDER BY 2 DESC
        """
    ).fetchall()
    assert rows == [
        ("Bengaluru", 32_123_771.74),
        ("Mumbai", 29_164_027.49),
        ("Gurugram", 17_017_372.66),
        ("Hyderabad", 16_815_852.52),
    ]


def test_q3_night_share(db):
    actual = db.execute(
        "SELECT round(100 * avg(is_night::INT), 2) FROM fact WHERE since_launch"
    ).fetchone()[0]
    assert actual == 16.89


def test_q4_q5_aov_and_on_time(db):
    rows = db.execute(
        """
        SELECT is_night, round(avg(gmv), 2) AS aov,
               round(100 * avg((delivered_minutes <= promised_minutes)::INT), 2) AS on_time
        FROM fact WHERE since_launch GROUP BY 1 ORDER BY 1
        """
    ).fetchall()
    assert rows == [
        (False, 575.30, 66.58),
        (True, 475.08, 80.31),
    ]


def test_q6_contribution_margin_per_order(db):
    rows = db.execute(
        """
        WITH v AS (
            SELECT is_night, sum(net_revenue - rider_cost - packaging_cost) AS var_c, count(*) AS n
            FROM fact WHERE since_launch GROUP BY 1
        )
        SELECT is_night, round((var_c - CASE WHEN is_night THEN
                 (SELECT count(*) FROM store_nights)
                 * (SELECT night_store_cost_per_store_per_night_inr FROM cost)
                 ELSE 0 END) / n, 2) AS cm_per_order
        FROM v ORDER BY 1
        """
    ).fetchall()
    assert rows == [
        (False, 94.88),
        (True, -24.36),
    ]


def test_q7_city_night_margin(db):
    rows = db.execute(
        """
        WITH v AS (
            SELECT city, sum(net_revenue - rider_cost - packaging_cost) AS var_c, count(*) AS n
            FROM fact WHERE since_launch AND is_night GROUP BY 1
        ),
        f AS (SELECT city, count(*) * 2300.0 AS fixed FROM store_nights GROUP BY 1)
        SELECT city, round((var_c - fixed) / n, 2) AS cm
        FROM v JOIN f USING (city) ORDER BY cm
        """
    ).fetchall()
    assert rows[0] == ("Hyderabad", -54.67)
    assert rows == [
        ("Hyderabad", -54.67),
        ("Gurugram", -53.49),
        ("Mumbai", -12.34),
        ("Bengaluru", -4.69),
    ]


def test_q8_night_repeat_rate(db):
    actual = db.execute(
        """
        SELECT round(100 * avg((n >= 2)::INT), 2) FROM (
            SELECT customer_id, count(*) AS n
            FROM fact WHERE since_launch AND is_night GROUP BY 1
        )
        """
    ).fetchone()[0]
    assert actual == 85.72


def test_q9_refund_rate(db):
    rows = db.execute(
        """
        SELECT is_night, round(100 * sum(refund_gmv) / sum(gmv), 2)
        FROM fact WHERE since_launch GROUP BY 1 ORDER BY 1
        """
    ).fetchall()
    assert rows == [
        (False, 1.81),
        (True, 2.72),
    ]


def test_q12_experiment_night_orders_per_user(db):
    row = db.execute(
        """
        WITH n AS (
            SELECT customer_id, count(*) AS k
            FROM fact WHERE since_launch AND is_night GROUP BY 1
        ),
        g AS (
            SELECT experiment_group, sum(coalesce(k, 0)) * 1.0 / count(*) AS per_user
            FROM assignment LEFT JOIN n USING (customer_id) GROUP BY 1
        )
        SELECT round(f.per_user, 4) AS free, round(c.per_user, 4) AS control,
               round(100 * (f.per_user / c.per_user - 1), 2) AS lift_pct
        FROM g f, g c
        WHERE f.experiment_group = 'free_delivery' AND c.experiment_group = 'control'
        """
    ).fetchone()
    assert row == (0.7467, 0.6501, 14.85)


def test_app_data_parquet_matches_fact():
    app_data = PROJECT_ROOT / "app_data"
    con = duckdb.connect(":memory:")
    fact_count = con.execute(
        f"SELECT count(*) FROM read_parquet('{(app_data / 'fact.parquet').as_posix()}')"
    ).fetchone()[0]
    sn_count = con.execute(
        f"SELECT count(*) FROM read_parquet('{(app_data / 'store_nights.parquet').as_posix()}')"
    ).fetchone()[0]
    asg_count = con.execute(
        f"SELECT count(*) FROM read_parquet('{(app_data / 'assignment.parquet').as_posix()}')"
    ).fetchone()[0]
    con.close()
    assert fact_count == 316_981
    assert sn_count == 896
    assert asg_count == 42_000


def test_app_load_kpis():
    import sys

    sys.path.insert(0, str(PROJECT_ROOT))
    import app

    kpis = app.load_kpis()
    assert kpis == {
        "delivered_orders": 316_981,
        "night_share_pct": 16.89,
        "night_cm_per_order": -24.36,
        "lift_pct": 14.85,
    }


# ---------------------------------------------------------------------------
# Phase 3 gates (computed directly from economics.py / app_data/)
# ---------------------------------------------------------------------------


def test_phase3_economics_gates():
    import sys

    sys.path.insert(0, str(PROJECT_ROOT))
    import economics

    econ = economics.compute_economics()

    assert econ["night_orders"] == 29_343
    assert econ["total_store_nights"] == 896
    assert econ["total_night_fixed_cost_inr"] == 2_060_800.0
    assert abs(econ["night_variable_contribution_inr"] - 1_345_906.95) < 0.01
    assert abs(econ["night_total_margin_inr"] - (-714_893.05)) < 0.01

    # Break-even ~50 orders/store-night vs 32.75 actual
    assert round(econ["break_even_orders_per_store_night"], 2) == 50.14
    assert econ["actual_orders_per_store_night"] == 32.75

    # All 16 night-enabled stores lose money
    assert len(econ["stores"]) == 16
    assert all(s["total_margin"] < 0 for s in econ["stores"])
    assert econ["stores"][0]["store_id"] == "SBEN01"
    assert round(econ["stores"][0]["total_margin"]) == -6_753
    assert econ["stores"][-1]["store_id"] == "SGUR00"
    assert round(econ["stores"][-1]["total_margin"]) == -70_873

    # Refund sensitivity matches PLAN.md section 3
    sens = {r["period"]: r for r in econ["refund_sensitivity"]}
    assert sens["Night"]["cm_with_refunds_subtracted"] == -24.36
    assert sens["Night"]["cm_literal_no_refunds"] == -21.52
    assert sens["Day"]["cm_with_refunds_subtracted"] == 94.88
    assert sens["Day"]["cm_literal_no_refunds"] == 97.17

    # Waived fees and day order check from PLAN.md section 2
    assert abs(econ["waived_fees_per_night_order_inr"] - 13.42) < 0.01
    assert round(econ["day_orders_pre_post"]["pre_launch_weekly_avg"]) == 17_907
    assert round(econ["day_orders_pre_post"]["post_launch_weekly_avg"]) == 18_048


# ---------------------------------------------------------------------------
# Phase 4 gates (computed directly from experiment.py / app_data/)
# ---------------------------------------------------------------------------


def test_phase4_experiment_gates():
    import json

    exp_path = PROJECT_ROOT / "outputs" / "experiment.json"
    assert exp_path.exists(), "Run experiment.py before running Phase 4 tests"
    res = json.loads(exp_path.read_text(encoding="utf-8"))

    # Unit is all 42,000 assigned customers
    assert res["srm"]["n_total"] == 42_000
    assert round(res["srm"]["p_value"], 3) == 0.339

    # Pre-launch balance (no significant pre-treatment difference)
    assert res["pre_balance"]["pre_orders"]["p_value"] > 0.05
    assert res["pre_balance"]["pre_gmv"]["p_value"] > 0.05

    # Night frequency lift: 0.0966 (CI 0.067 to 0.126)
    nf = res["metrics"]["night_orders_per_user"]
    assert nf["diff"] == 0.0966
    assert round(nf["ci_low"], 3) == 0.067
    assert round(nf["ci_high"], 3) == 0.126
    assert nf["lift_pct"] == 14.85

    # Day orders not measurably changed: +0.033 (CI -0.026 to +0.091)
    dy = res["metrics"]["day_orders_per_user"]
    assert round(dy["diff"], 3) == 0.033
    assert round(dy["ci_low"], 3) == -0.026
    assert round(dy["ci_high"], 3) == 0.091

    # Variable contribution per user: -7.75 (CI -13.93 to -1.57)
    vc = res["metrics"]["var_c_per_user"]
    assert round(vc["diff"], 2) == -7.75
    assert round(vc["ci_low"], 2) == -13.93
    assert round(vc["ci_high"], 2) == -1.57

    # Conversion not significant (p=0.89 overall, 0.38 night)
    assert round(res["metrics"]["overall_conversion"]["p_value"], 2) == 0.89
    assert round(res["metrics"]["night_conversion"]["p_value"], 2) == 0.38

    # Fixed-seed customer bootstrap recorded for AOV
    assert res["aov_bootstrap"]["night_aov"]["seed"] == 42
    assert res["aov_bootstrap"]["overall_aov"]["seed"] == 42

    # Weekly trend slope clustered by customer: -0.0034
    assert res["trend"]["n_obs"] == 336_000
    assert res["trend"]["n_clusters"] == 42_000
    assert res["trend"]["slope"] == -0.0034

    # Saved parquet tables exist with expected shapes
    app_data = PROJECT_ROOT / "app_data"
    con = duckdb.connect(":memory:")
    cust_n = con.execute(
        f"SELECT count(*) FROM read_parquet('{(app_data / 'experiment_customers.parquet').as_posix()}')"
    ).fetchone()[0]
    wk_n = con.execute(
        f"SELECT count(*) FROM read_parquet('{(app_data / 'experiment_weekly.parquet').as_posix()}')"
    ).fetchone()[0]
    con.close()
    assert cust_n == 42_000
    assert wk_n == 8


# ---------------------------------------------------------------------------
# Phase 4.5 robustness gates (computed from robustness.py / outputs/)
# ---------------------------------------------------------------------------


def test_phase4_5_robustness_gates():
    import json

    rob_path = PROJECT_ROOT / "outputs" / "robustness.json"
    sens_path = PROJECT_ROOT / "outputs" / "sensitivity.csv"
    assert rob_path.exists(), "Run robustness.py before running Phase 4.5 tests"
    assert sens_path.exists(), "sensitivity.csv missing"
    res = json.loads(rob_path.read_text(encoding="utf-8"))

    # City balance check (chi-square) and tenure balance check (Welch)
    assert res["balance"]["city"]["dof"] == 3
    assert res["balance"]["city"]["p_value"] > 0.05
    assert res["balance"]["tenure_days"]["n_free"] + res["balance"]["tenure_days"]["n_control"] == 42_000

    # Tenure-adjusted OLS (HC2) stays close to unadjusted estimates
    ols_nf = res["tenure_adjusted_ols_hc2"]["night_orders_per_user"]
    ols_vc = res["tenure_adjusted_ols_hc2"]["var_c_per_user"]
    assert ols_nf["cov_type"] == "HC2"
    assert ols_vc["cov_type"] == "HC2"
    assert abs(ols_nf["coef"] - 0.0966) < 0.005
    assert abs(ols_vc["coef"] - (-7.7527)) < 0.50

    # Economics gates match economics.json and app_data/
    eg = res["economics_gates"]
    assert eg["break_even_orders_per_store_night"] == 50.14
    assert eg["actual_orders_per_store_night"] == 32.75
    assert eg["stores_losing_money"] == 16
    assert eg["stores_total"] == 16
    assert eg["matches_economics_json"] is True

    # Break-even sensitivity covers -20, -10, 0, +10, +20; baseline matches -24.36
    sens_rows = res["breakeven_sensitivity"]["rows"]
    assert [r["change_pct"] for r in sens_rows] == [-20, -10, 0, 10, 20]
    base = next(r for r in sens_rows if r["change_pct"] == 0)
    assert base["store_cost_cm_per_order"] == -24.36
    assert base["rider_cost_cm_per_order"] == -24.36
    assert base["night_volume_cm_per_order"] == -24.36
    # All single-lever 20% scenarios stay negative
    for r in sens_rows:
        assert r["store_cost_cm_per_order"] < 0
        assert r["rider_cost_cm_per_order"] < 0
        assert r["night_volume_cm_per_order"] < 0

    # Exploratory city effects (4 cities) + HC2 interaction tests
    assert len(res["city_effects_exploratory"]) == 4
    assert all(c["label"] == "exploratory" for c in res["city_effects_exploratory"])
    assert res["city_interaction_tests"]["night_orders_per_user"]["df"] == 3
    assert res["city_interaction_tests"]["var_c_per_user"]["df"] == 3

    # Holm correction covers all 6 main outcomes; adjusted p >= raw p
    holm = res["holm_correction"]
    assert len(holm) == 6
    assert {h["outcome"] for h in holm} == {
        "night_orders",
        "all_orders",
        "night_conversion",
        "overall_conversion",
        "overall_aov",
        "var_c_per_user",
    }
    for h in holm:
        assert 0.0 <= h["raw_p_value"] <= h["holm_p_value"] <= 1.0


# ---------------------------------------------------------------------------
# Phase 5 dashboard data gates (dashboard_data.py)
# ---------------------------------------------------------------------------


def test_phase5_dashboard_unfiltered_and_filter_rules():
    import sys

    sys.path.insert(0, str(PROJECT_ROOT))
    import dashboard_data as dd

    # Unfiltered Overview matches answers.md
    ov = dd.query_overview()
    assert ov["total_orders"] == 316_981
    assert ov["night_share_pct"] == 16.89
    assert ov["store_cost_mode"] == "grid"

    # Unfiltered Economics matches Q6 & Q7
    ec = dd.query_economics()
    assert ec["empty"] is False
    assert ec["store_cost_mode"] == "grid"
    wf = {r["period"]: r for _, r in ec["waterfall_df"].iterrows()}
    assert round(wf["Night"]["cm_per_order"], 2) == -24.36
    assert round(wf["Day"]["cm_per_order"], 2) == 94.88

    city_night = {
        r["city"]: r["cm_per_order"]
        for _, r in ec["city_df"].iterrows()
        if r["is_night"]
    }
    assert city_night == {
        "Hyderabad": -54.67,
        "Gurugram": -53.49,
        "Mumbai": -12.34,
        "Bengaluru": -4.69,
    }

    # City-only filter uses matching store_nights grid (224 * 2300 = 515,200)
    ec_hyd = dd.query_economics(cities=["Hyderabad"])
    assert ec_hyd["store_cost_mode"] == "grid"
    assert ec_hyd["store_nights_count"] == 224
    hyd_night = ec_hyd["waterfall_df"][ec_hyd["waterfall_df"]["is_night"]].iloc[0]
    assert hyd_night["store_cost"] == 515_200.0
    assert round(hyd_night["cm_per_order"], 2) == -54.67

    # Experiment-group filter uses precomputed allocated store_cost (never full 2,060,800)
    ec_free = dd.query_economics(groups=["free_delivery"])
    assert ec_free["store_cost_mode"] == "allocated"
    free_night = ec_free["waterfall_df"][ec_free["waterfall_df"]["is_night"]].iloc[0]
    assert 0 < free_night["store_cost"] < 2_060_800.0

    # Empty selections handled without errors
    ov_empty = dd.query_overview(cities=[])
    assert ov_empty["total_orders"] == 0
    ec_empty = dd.query_economics(cities=[])
    assert ec_empty["empty"] is True
    cu_empty = dd.query_customers(cities=[])
    assert cu_empty["active_customers"] == 0
    assert cu_empty["night_repeat_pct"] is None

    # Unfiltered Customers matches Q8
    cu = dd.query_customers()
    assert cu["night_repeat_pct"] == 85.72


# ---------------------------------------------------------------------------
# Phase 5.1 AppTest & scenario checks
# ---------------------------------------------------------------------------


def test_phase5_1_apptest_defaults_and_reset():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=30)
    at.run()
    assert not at.exception

    # Switch to Economics page with default sidebar filters (all 22 available hours)
    page_radio = next(r for r in at.sidebar.radio if r.label == "Page")
    page_radio.set_value("Economics").run()
    assert not at.exception

    # Must use grid mode, show 32.75 actual orders/store-night, and show NO allocation banner
    assert all("allocated" not in i.value.lower() for i in at.info)
    metric_map = {m.label: m.value for m in at.metric}
    assert "Night Store Cost (grid)" in metric_map
    assert metric_map["Actual Orders / Store-night"] == "32.75"
    assert metric_map["Scenario Night CM / Order"] == "-₹24.36"
    # No -0.00 delta badge on scenario metric
    scen_metric = next(m for m in at.metric if m.label == "Scenario Night CM / Order")
    assert scen_metric.delta == ""

    # Refund sensitivity table must not include is_night column
    refund_df = at.dataframe[-1].value
    assert "is_night" not in refund_df.columns

    # Filter to one experiment group -> should switch to allocated mode with banner
    grp_ms = next(ms for ms in at.sidebar.multiselect if ms.label == "Experiment group")
    grp_ms.set_value(["free_delivery"]).run()
    assert not at.exception
    assert any("allocated" in i.value.lower() for i in at.info)

    # Click Reset filters -> must restore grid mode, 32.75, and no allocation banner
    reset_btn = next(b for b in at.sidebar.button if b.label == "Reset filters")
    reset_btn.click().run()
    assert not at.exception
    assert all("allocated" not in i.value.lower() for i in at.info)
    metric_map_after = {m.label: m.value for m in at.metric}
    assert "Night Store Cost (grid)" in metric_map_after
    assert metric_map_after["Actual Orders / Store-night"] == "32.75"


def test_phase5_1_scenario_minus_20_store_and_rider():
    import json

    econ = json.loads((PROJECT_ROOT / "outputs" / "economics.json").read_text(encoding="utf-8"))
    night = next(r for r in econ["waterfall"] if r["is_night"])
    base_ord = night["orders"]
    per_ord_var = (night["net_revenue"] - night["rider_cost"] * 0.8 - night["packaging_cost"]) / base_ord
    scen_store = night["store_cost"] * 0.8
    scen_cm = (base_ord * per_ord_var - scen_store) / base_ord
    # Confirm about +₹1.3 per order
    assert abs(scen_cm - 1.3) < 0.05


def test_store_values_match_between_report_and_dashboard():
    import json
    import sys

    sys.path.insert(0, str(PROJECT_ROOT))
    import dashboard_data as dd

    econ = json.loads((PROJECT_ROOT / "outputs" / "economics.json").read_text(encoding="utf-8"))
    ec = dd.query_economics()
    df = ec["store_df"]
    for r in econ["stores"]:
        row = df[df["store_id"] == r["store_id"]].iloc[0]
        assert r["orders"] == row["orders"]
        assert r["orders_per_store_night"] == row["orders_per_store_night"]
        assert r["var_c_per_order"] == row["var_c_per_order"]
        assert r["break_even_orders_per_store_night"] == row["break_even_per_night"]
        assert r["total_margin"] == row["total_margin"]
        assert r["cm_per_order"] == row["cm_per_order"]


# ---------------------------------------------------------------------------
# Scenarios page tests (simulator math + Streamlit AppTest)
# ---------------------------------------------------------------------------


def test_scenarios_consolidation_math():
    import json
    import sys

    sys.path.insert(0, str(PROJECT_ROOT))
    import dashboard_data as dd

    econ = json.loads((PROJECT_ROOT / "outputs" / "economics.json").read_text(encoding="utf-8"))

    # Today (4 each, 100%, Rs 0) reproduces total night margin -714,893.05
    today = dd.simulate_consolidation(
        econ,
        {"Bengaluru": 4, "Mumbai": 4, "Gurugram": 4, "Hyderabad": 4},
        demand_retained_pct=100,
        extra_rider_cost=0,
    )
    assert today["total_scenario_margin"] == -714_893.05
    assert today["total_change_from_today"] == 0.0
    assert today["untested_cities"] == []

    # 0 stores kept gives exactly 0 margin
    closed = dd.simulate_consolidation(
        econ,
        {"Bengaluru": 0, "Mumbai": 0, "Gurugram": 0, "Hyderabad": 0},
        demand_retained_pct=100,
        extra_rider_cost=0,
    )
    assert closed["total_scenario_margin"] == 0.0
    assert all(r["margin"] == 0.0 for r in closed["rows"])
    assert closed["total_change_from_today"] == 714_893.05

    # Proposal preset (3, 3, 1, 1) flags Gurugram and Hyderabad as untested load (>66)
    prop = dd.simulate_consolidation(
        econ,
        {"Bengaluru": 3, "Mumbai": 3, "Gurugram": 1, "Hyderabad": 1},
        demand_retained_pct=100,
        extra_rider_cost=0,
    )
    untested_names = [u.split()[0] for u in prop["untested_cities"]]
    assert untested_names == ["Gurugram", "Hyderabad"]


def test_scenarios_apptest_presets_warning_and_spillover():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=30)
    at.run()
    assert not at.exception

    page_radio = next(r for r in at.sidebar.radio if r.label == "Page")
    page_radio.set_value("Scenarios").run()
    assert not at.exception

    # Default (Today) shows -₹714,893.05 and no untested load warning
    metric_map = {m.label: m.value for m in at.metric}
    assert metric_map["Scenario 8-Week Night Margin"] == "-₹714,893.05"
    assert all("untested load" not in w.value.lower() for w in at.warning)

    # Spillover copy checks and column rename check
    all_captions = " ".join(c.value.lower() for c in at.caption)
    assert "no detectable effect" in all_captions
    assert "before/after comparison, not proof" in all_captions
    assert "above **100%**" in all_captions
    assert "Demand needed to break even (% of current)" in at.dataframe[0].value.columns

    # Click Proposal -> warns about untested load in Gurugram and Hyderabad
    prop_btn = next(b for b in at.button if b.label == "Proposal")
    prop_btn.click().run()
    assert not at.exception
    warn_text = " ".join(w.value for w in at.warning)
    assert "Untested load" in warn_text
    assert "Gurugram" in warn_text
    assert "Hyderabad" in warn_text

    # Click Reset -> back to Today defaults, no untested load warning
    reset_btn = next(b for b in at.button if b.label == "Reset")
    reset_btn.click().run()
    assert not at.exception
    metric_map_after = {m.label: m.value for m in at.metric}
    assert metric_map_after["Scenario 8-Week Night Margin"] == "-₹714,893.05"
    assert all("untested load" not in w.value.lower() for w in at.warning)
