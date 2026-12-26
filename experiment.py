"""Phase 4: Free night delivery experiment analysis.

Uses customer (all 42,000 assigned users, zeros included) as the unit of analysis,
built from app_data/ parquet tables exported by build.py.
"""

import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy import stats
import statsmodels.formula.api as smf

PROJECT_ROOT = Path(__file__).resolve().parent
APP_DATA_DIR = PROJECT_ROOT / "app_data"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"

BOOTSTRAP_SEED = 42
BOOTSTRAP_ITERS = 2000


def _connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    for name in ("fact", "store_nights", "assignment", "cost"):
        path = (APP_DATA_DIR / f"{name}.parquet").as_posix()
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{path}')")
    return con


def _welch(free: np.ndarray, ctrl: np.ndarray) -> dict:
    """Two-sample Welch t-test (free_delivery - control) with 95% CI."""
    m_f, m_c = float(np.mean(free)), float(np.mean(ctrl))
    v_f, v_c = float(np.var(free, ddof=1)), float(np.var(ctrl, ddof=1))
    n_f, n_c = len(free), len(ctrl)
    diff = m_f - m_c
    se = float(np.sqrt(v_f / n_f + v_c / n_c))
    # Welch-Satterthwaite degrees of freedom
    df = (v_f / n_f + v_c / n_c) ** 2 / (
        ((v_f / n_f) ** 2) / (n_f - 1) + ((v_c / n_c) ** 2) / (n_c - 1)
    )
    t_crit = float(stats.t.ppf(0.975, df))
    t_res = stats.ttest_ind(free, ctrl, equal_var=False)
    lift_pct = (m_f / m_c - 1.0) * 100.0 if m_c != 0 else None
    return {
        "free_mean": round(m_f, 4),
        "control_mean": round(m_c, 4),
        "diff": round(diff, 4),
        "se": round(se, 4),
        "ci_low": round(diff - t_crit * se, 4),
        "ci_high": round(diff + t_crit * se, 4),
        "t_stat": round(float(t_res.statistic), 4),
        "p_value": round(float(t_res.pvalue), 6),
        "lift_pct": round(lift_pct, 2) if lift_pct is not None else None,
    }


def _bootstrap_aov(
    gmv_free: np.ndarray,
    ord_free: np.ndarray,
    gmv_ctrl: np.ndarray,
    ord_ctrl: np.ndarray,
    seed: int = BOOTSTRAP_SEED,
    n_boot: int = BOOTSTRAP_ITERS,
) -> dict:
    """Customer-cluster bootstrap (fixed seed) for ratio-of-totals AOV."""
    rng = np.random.default_rng(seed)
    n_f, n_c = len(gmv_free), len(gmv_ctrl)

    aov_f = float(gmv_free.sum() / ord_free.sum())
    aov_c = float(gmv_ctrl.sum() / ord_ctrl.sum())
    obs_diff = aov_f - aov_c

    boot_diffs = np.empty(n_boot, dtype=np.float64)
    for b in range(n_boot):
        idx_f = rng.integers(0, n_f, size=n_f)
        idx_c = rng.integers(0, n_c, size=n_c)
        bf = gmv_free[idx_f].sum() / ord_free[idx_f].sum()
        bc = gmv_ctrl[idx_c].sum() / ord_ctrl[idx_c].sum()
        boot_diffs[b] = bf - bc

    ci_low, ci_high = np.percentile(boot_diffs, [2.5, 97.5])
    return {
        "free_aov": round(aov_f, 2),
        "control_aov": round(aov_c, 2),
        "diff": round(obs_diff, 2),
        "ci_low": round(float(ci_low), 2),
        "ci_high": round(float(ci_high), 2),
        "seed": seed,
        "iterations": n_boot,
    }


def run_experiment() -> dict:
    """Compute all Phase 4 experiment diagnostics, metrics, weekly lift, and trend test."""
    con = _connect()
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)

    # 1. One row per assigned customer (all 42,000, zeros included)
    cust_sql = """
        WITH pre AS (
            SELECT
                customer_id,
                count(*)::BIGINT AS pre_orders,
                sum(gmv) AS pre_gmv
            FROM fact
            WHERE NOT since_launch
            GROUP BY customer_id
        ),
        post AS (
            SELECT
                customer_id,
                count(*) FILTER (WHERE is_night)::BIGINT AS night_orders,
                count(*) FILTER (WHERE NOT is_night)::BIGINT AS day_orders,
                count(*)::BIGINT AS total_orders,
                coalesce(sum(gmv) FILTER (WHERE is_night), 0.0) AS night_gmv,
                coalesce(sum(gmv), 0.0) AS total_gmv,
                coalesce(sum(net_revenue - rider_cost - packaging_cost), 0.0) AS total_var_c,
                coalesce(sum(net_revenue - rider_cost - packaging_cost) FILTER (WHERE is_night), 0.0) AS night_var_c
            FROM fact
            WHERE since_launch
            GROUP BY customer_id
        )
        SELECT
            a.customer_id,
            a.experiment_group,
            coalesce(pre.pre_orders, 0)::BIGINT AS pre_orders,
            coalesce(pre.pre_gmv, 0.0) AS pre_gmv,
            coalesce(post.night_orders, 0)::BIGINT AS night_orders,
            coalesce(post.day_orders, 0)::BIGINT AS day_orders,
            coalesce(post.total_orders, 0)::BIGINT AS total_orders,
            CASE WHEN coalesce(post.night_orders, 0) > 0 THEN 1 ELSE 0 END AS night_converted,
            CASE WHEN coalesce(post.total_orders, 0) > 0 THEN 1 ELSE 0 END AS overall_converted,
            coalesce(post.night_gmv, 0.0) AS night_gmv,
            coalesce(post.total_gmv, 0.0) AS total_gmv,
            coalesce(post.total_var_c, 0.0) AS total_var_c,
            coalesce(post.night_var_c, 0.0) AS night_var_c
        FROM assignment a
        LEFT JOIN pre USING (customer_id)
        LEFT JOIN post USING (customer_id)
    """
    cust = con.execute(cust_sql).fetchdf()
    cust.to_parquet(APP_DATA_DIR / "experiment_customers.parquet", index=False)

    free_df = cust[cust["experiment_group"] == "free_delivery"]
    ctrl_df = cust[cust["experiment_group"] == "control"]

    # 2. Sample Ratio Mismatch (SRM) test vs 50/50 split
    n_free = int(len(free_df))
    n_ctrl = int(len(ctrl_df))
    n_total = n_free + n_ctrl
    srm_res = stats.chisquare([n_free, n_ctrl], [n_total / 2.0, n_total / 2.0])
    srm = {
        "n_free": n_free,
        "n_control": n_ctrl,
        "n_total": n_total,
        "free_share_pct": round(100.0 * n_free / n_total, 4),
        "chi2": round(float(srm_res.statistic), 4),
        "p_value": round(float(srm_res.pvalue), 4),
    }

    # 3. Welch tests for balance, frequency, conversion, and contribution
    pre_balance = {
        "pre_orders": _welch(free_df["pre_orders"].to_numpy(), ctrl_df["pre_orders"].to_numpy()),
        "pre_gmv": _welch(free_df["pre_gmv"].to_numpy(), ctrl_df["pre_gmv"].to_numpy()),
    }
    metrics = {
        "night_orders_per_user": _welch(free_df["night_orders"].to_numpy(), ctrl_df["night_orders"].to_numpy()),
        "day_orders_per_user": _welch(free_df["day_orders"].to_numpy(), ctrl_df["day_orders"].to_numpy()),
        "total_orders_per_user": _welch(free_df["total_orders"].to_numpy(), ctrl_df["total_orders"].to_numpy()),
        "night_conversion": _welch(free_df["night_converted"].to_numpy(), ctrl_df["night_converted"].to_numpy()),
        "overall_conversion": _welch(free_df["overall_converted"].to_numpy(), ctrl_df["overall_converted"].to_numpy()),
        "var_c_per_user": _welch(free_df["total_var_c"].to_numpy(), ctrl_df["total_var_c"].to_numpy()),
        "night_var_c_per_user": _welch(free_df["night_var_c"].to_numpy(), ctrl_df["night_var_c"].to_numpy()),
    }

    # 4. Customer-cluster bootstrap for AOV (fixed seed)
    aov_bootstrap = {
        "night_aov": _bootstrap_aov(
            free_df["night_gmv"].to_numpy(),
            free_df["night_orders"].to_numpy(),
            ctrl_df["night_gmv"].to_numpy(),
            ctrl_df["night_orders"].to_numpy(),
        ),
        "overall_aov": _bootstrap_aov(
            free_df["total_gmv"].to_numpy(),
            free_df["total_orders"].to_numpy(),
            ctrl_df["total_gmv"].to_numpy(),
            ctrl_df["total_orders"].to_numpy(),
        ),
    }

    # 5. Customer-week panel (42,000 x 8 = 336,000 rows, zeros included)
    panel_sql = """
        WITH weeks AS (
            SELECT unnest(range(1, 9)) AS week_num
        ),
        wk_orders AS (
            SELECT
                customer_id,
                CAST(floor(datediff('day', DATE '2026-09-28', CAST(ts AS DATE)) / 7) + 1 AS INT) AS week_num,
                count(*)::BIGINT AS night_orders
            FROM fact
            WHERE since_launch AND is_night
            GROUP BY 1, 2
        )
        SELECT
            a.customer_id,
            CASE WHEN a.experiment_group = 'free_delivery' THEN 1 ELSE 0 END AS treatment,
            a.experiment_group,
            w.week_num,
            coalesce(o.night_orders, 0)::DOUBLE AS night_orders
        FROM assignment a
        CROSS JOIN weeks w
        LEFT JOIN wk_orders o
          ON o.customer_id = a.customer_id AND o.week_num = w.week_num
    """
    panel = con.execute(panel_sql).fetchdf()
    con.close()

    weekly_rows = []
    for wk in range(1, 9):
        sub = panel[panel["week_num"] == wk]
        f_vals = sub.loc[sub["treatment"] == 1, "night_orders"].to_numpy()
        c_vals = sub.loc[sub["treatment"] == 0, "night_orders"].to_numpy()
        w = _welch(f_vals, c_vals)
        weekly_rows.append(
            {
                "week": wk,
                "free_per_user": w["free_mean"],
                "control_per_user": w["control_mean"],
                "diff": w["diff"],
                "ci_low": w["ci_low"],
                "ci_high": w["ci_high"],
                "p_value": w["p_value"],
                "lift_pct": w["lift_pct"],
            }
        )
    weekly_df = pd.DataFrame(weekly_rows)
    weekly_df.to_csv(OUTPUTS_DIR / "weekly.csv", index=False)
    weekly_df.to_parquet(APP_DATA_DIR / "experiment_weekly.parquet", index=False)

    # 6. Trend test: treatment x week with week fixed effects, SE clustered by customer
    panel["week_idx"] = panel["week_num"] - 1
    model = smf.ols(
        "night_orders ~ treatment + treatment:week_idx + C(week_num)",
        data=panel,
    ).fit(cov_type="cluster", cov_kwds={"groups": panel["customer_id"]})

    slope_key = "treatment:week_idx"
    ci = model.conf_int().loc[slope_key]
    trend = {
        "formula": "night_orders ~ treatment + treatment:week_idx + C(week_num)",
        "cluster": "customer_id",
        "n_obs": int(model.nobs),
        "n_clusters": int(panel["customer_id"].nunique()),
        "slope": round(float(model.params[slope_key]), 4),
        "se": round(float(model.bse[slope_key]), 4),
        "ci_low": round(float(ci[0]), 4),
        "ci_high": round(float(ci[1]), 4),
        "t_stat": round(float(model.tvalues[slope_key]), 4),
        "p_value": float(model.pvalues[slope_key]),
    }

    result = {
        "srm": srm,
        "pre_balance": pre_balance,
        "metrics": metrics,
        "aov_bootstrap": aov_bootstrap,
        "weekly": weekly_rows,
        "trend": trend,
    }
    (OUTPUTS_DIR / "experiment.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    res = run_experiment()
    print(f"SRM: free={res['srm']['n_free']}, control={res['srm']['n_control']}, p={res['srm']['p_value']}")
    nf = res["metrics"]["night_orders_per_user"]
    print(f"Night orders/user diff: {nf['diff']} (CI {nf['ci_low']} to {nf['ci_high']}, lift {nf['lift_pct']}%)")
    vc = res["metrics"]["var_c_per_user"]
    print(f"Var contrib/user diff:  {vc['diff']} (CI {vc['ci_low']} to {vc['ci_high']}, p={vc['p_value']})")
    dy = res["metrics"]["day_orders_per_user"]
    print(f"Day orders/user diff:   {dy['diff']} (CI {dy['ci_low']} to {dy['ci_high']}, p={dy['p_value']})")
    oc = res["metrics"]["overall_conversion"]
    nc = res["metrics"]["night_conversion"]
    print(f"Conversion p-values:    overall p={oc['p_value']}, night p={nc['p_value']}")
    print(f"Weekly slope:           {res['trend']['slope']} (p={res['trend']['p_value']:.3e})")
    print(f"Week 1 lift: {res['weekly'][0]['lift_pct']}%, Week 8 lift: {res['weekly'][-1]['lift_pct']}%")
