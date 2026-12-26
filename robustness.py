"""Phase 4.5: Robustness checks, balance, HC2 OLS, break-even sensitivity, city interaction, and Holm correction."""

import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy import stats
import statsmodels.formula.api as smf
from statsmodels.stats.multitest import multipletests

PROJECT_ROOT = Path(__file__).resolve().parent
APP_DATA_DIR = PROJECT_ROOT / "app_data"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"

BOOTSTRAP_SEED = 42
BOOTSTRAP_ITERS = 2000


def _welch(free: np.ndarray, ctrl: np.ndarray) -> dict:
    m_f, m_c = float(np.mean(free)), float(np.mean(ctrl))
    v_f, v_c = float(np.var(free, ddof=1)), float(np.var(ctrl, ddof=1))
    n_f, n_c = len(free), len(ctrl)
    diff = m_f - m_c
    se = float(np.sqrt(v_f / n_f + v_c / n_c))
    df = (v_f / n_f + v_c / n_c) ** 2 / (
        ((v_f / n_f) ** 2) / (n_f - 1) + ((v_c / n_c) ** 2) / (n_c - 1)
    )
    t_crit = float(stats.t.ppf(0.975, df))
    t_res = stats.ttest_ind(free, ctrl, equal_var=False)
    return {
        "n_free": n_f,
        "n_control": n_c,
        "free_mean": round(m_f, 4),
        "control_mean": round(m_c, 4),
        "diff": round(diff, 4),
        "se": round(se, 4),
        "ci_low": round(diff - t_crit * se, 4),
        "ci_high": round(diff + t_crit * se, 4),
        "p_value": float(t_res.pvalue),
    }


def _bootstrap_aov_pvalue(
    gmv_free: np.ndarray,
    ord_free: np.ndarray,
    gmv_ctrl: np.ndarray,
    ord_ctrl: np.ndarray,
    seed: int = BOOTSTRAP_SEED,
    n_boot: int = BOOTSTRAP_ITERS,
) -> dict:
    """Two-sided p-value and 95% CI for ratio-of-totals AOV using customer-cluster bootstrap."""
    rng = np.random.default_rng(seed)
    n_f, n_c = len(gmv_free), len(gmv_ctrl)
    obs_diff = float(gmv_free.sum() / ord_free.sum() - gmv_ctrl.sum() / ord_ctrl.sum())
    boot_diffs = np.empty(n_boot, dtype=np.float64)
    for b in range(n_boot):
        idx_f = rng.integers(0, n_f, size=n_f)
        idx_c = rng.integers(0, n_c, size=n_c)
        boot_diffs[b] = gmv_free[idx_f].sum() / ord_free[idx_f].sum() - gmv_ctrl[idx_c].sum() / ord_ctrl[idx_c].sum()
    ci_low, ci_high = np.percentile(boot_diffs, [2.5, 97.5])
    # Center bootstrap distribution under H0 to compute two-sided p-value
    centered = boot_diffs - boot_diffs.mean()
    p_val = float(np.mean(np.abs(centered) >= abs(obs_diff)))
    return {
        "diff": round(obs_diff, 4),
        "ci_low": round(float(ci_low), 4),
        "ci_high": round(float(ci_high), 4),
        "p_value": p_val,
        "seed": seed,
        "iterations": n_boot,
    }


def run_robustness() -> dict:
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(":memory:")
    for name in ("fact", "store_nights", "cost", "experiment_customers", "customers"):
        path = (APP_DATA_DIR / f"{name}.parquet").as_posix()
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{path}')")

    # Join experiment customer table with customer city and tenure
    df = con.execute(
        """
        SELECT
            ec.*,
            c.city,
            c.signup_date,
            c.assigned_at,
            c.tenure_days,
            CASE WHEN ec.experiment_group = 'free_delivery' THEN 1 ELSE 0 END AS treatment
        FROM experiment_customers ec
        JOIN customers c USING (customer_id)
        """
    ).fetchdf()

    free = df[df["treatment"] == 1]
    ctrl = df[df["treatment"] == 0]

    # 1. Tenure and city balance checks
    tenure_balance = _welch(free["tenure_days"].to_numpy(), ctrl["tenure_days"].to_numpy())
    city_ct = pd.crosstab(df["experiment_group"], df["city"])
    chi2, p_city, dof, _ = stats.chi2_contingency(city_ct)
    city_balance = {
        "chi2": round(float(chi2), 4),
        "dof": int(dof),
        "p_value": round(float(p_city), 4),
        "counts": city_ct.to_dict(orient="index"),
        "shares_pct": (city_ct.div(city_ct.sum(axis=1), axis=0) * 100).round(2).to_dict(orient="index"),
    }

    # 2. Tenure-adjusted OLS with HC2 robust standard errors
    ols_results = {}
    for outcome, label in [
        ("night_orders", "night_orders_per_user"),
        ("total_var_c", "var_c_per_user"),
    ]:
        model = smf.ols(f"{outcome} ~ treatment + tenure_days", data=df).fit(cov_type="HC2")
        ci = model.conf_int().loc["treatment"]
        ols_results[label] = {
            "formula": f"{outcome} ~ treatment + tenure_days",
            "cov_type": "HC2",
            "coef": round(float(model.params["treatment"]), 4),
            "se": round(float(model.bse["treatment"]), 4),
            "ci_low": round(float(ci[0]), 4),
            "ci_high": round(float(ci[1]), 4),
            "t_stat": round(float(model.tvalues["treatment"]), 4),
            "p_value": float(model.pvalues["treatment"]),
            "tenure_coef": round(float(model.params["tenure_days"]), 6),
            "tenure_p_value": float(model.pvalues["tenure_days"]),
        }

    # 3. Economics gates confirmation (app_data vs economics.json)
    econ_json = json.loads((OUTPUTS_DIR / "economics.json").read_text(encoding="utf-8"))
    night_orders, net_rev, rider_cost, pkg_cost = con.execute(
        """
        SELECT count(*)::DOUBLE, sum(net_revenue), sum(rider_cost), sum(packaging_cost)
        FROM fact WHERE since_launch AND is_night
        """
    ).fetchone()
    fixed_rate = float(
        con.execute("SELECT night_store_cost_per_store_per_night_inr FROM cost").fetchone()[0]
    )
    total_sn = int(con.execute("SELECT count(*) FROM store_nights").fetchone()[0])
    total_store_cost = total_sn * fixed_rate
    var_c = net_rev - rider_cost - pkg_cost
    var_c_per_order = var_c / night_orders
    stores_losing = int(
        con.execute(
            f"SELECT count(*) FROM read_parquet('{(APP_DATA_DIR / 'economics_stores.parquet').as_posix()}') WHERE total_margin < 0"
        ).fetchone()[0]
    )
    stores_total = int(
        con.execute(
            f"SELECT count(*) FROM read_parquet('{(APP_DATA_DIR / 'economics_stores.parquet').as_posix()}')"
        ).fetchone()[0]
    )
    econ_check = {
        "break_even_orders_per_store_night": round(fixed_rate / var_c_per_order, 2),
        "actual_orders_per_store_night": round(night_orders / total_sn, 2),
        "stores_losing_money": stores_losing,
        "stores_total": stores_total,
        "matches_economics_json": (
            round(fixed_rate / var_c_per_order, 2) == econ_json["break_even_orders_per_store_night"]
            and round(night_orders / total_sn, 2) == econ_json["actual_orders_per_store_night"]
        ),
    }

    # 4. Break-even sensitivity (-20%, -10%, 0%, +10%, +20%, one factor at a time)
    sensitivity_rows = []
    for pct in (-20, -10, 0, 10, 20):
        m = 1.0 + pct / 100.0
        # Store cost varied
        cm_store = (var_c - m * total_store_cost) / night_orders
        # Rider cost varied
        cm_rider = (net_rev - m * rider_cost - pkg_cost - total_store_cost) / night_orders
        # Night volume varied (holding per-order economics fixed)
        cm_vol = var_c_per_order - total_store_cost / (m * night_orders)
        sensitivity_rows.append(
            {
                "change_pct": pct,
                "store_cost_cm_per_order": round(cm_store, 2),
                "rider_cost_cm_per_order": round(cm_rider, 2),
                "night_volume_cm_per_order": round(cm_vol, 2),
            }
        )
    sens_df = pd.DataFrame(sensitivity_rows)
    sens_df.to_csv(OUTPUTS_DIR / "sensitivity.csv", index=False)

    # 5. Experiment effect by city (EXPLORATORY) + treatment x city interaction test
    city_effects = []
    for city_name in sorted(df["city"].unique()):
        sub = df[df["city"] == city_name]
        f_sub = sub[sub["treatment"] == 1]
        c_sub = sub[sub["treatment"] == 0]
        city_effects.append(
            {
                "city": city_name,
                "label": "exploratory",
                "n_free": int(len(f_sub)),
                "n_control": int(len(c_sub)),
                "night_orders": _welch(f_sub["night_orders"].to_numpy(), c_sub["night_orders"].to_numpy()),
                "var_c_per_user": _welch(f_sub["total_var_c"].to_numpy(), c_sub["total_var_c"].to_numpy()),
            }
        )

    interactions = {}
    for outcome, label in [
        ("night_orders", "night_orders_per_user"),
        ("total_var_c", "var_c_per_user"),
    ]:
        m_int = smf.ols(f"{outcome} ~ treatment * C(city)", data=df).fit(cov_type="HC2")
        int_terms = [t for t in m_int.params.index if t.startswith("treatment:C(city)")]
        hypothesis = " = 0, ".join(int_terms) + " = 0"
        wald = m_int.wald_test(hypothesis, scalar=True)
        interactions[label] = {
            "formula": f"{outcome} ~ treatment * C(city)",
            "cov_type": "HC2",
            "terms": int_terms,
            "chi2_stat": round(float(np.asarray(wald.statistic).item()), 4),
            "df": len(int_terms),
            "p_value": round(float(np.asarray(wald.pvalue).item()), 4),
        }

    # 6. Holm-Bonferroni correction across 6 main outcomes
    aov_boot = _bootstrap_aov_pvalue(
        free["total_gmv"].to_numpy(),
        free["total_orders"].to_numpy(),
        ctrl["total_gmv"].to_numpy(),
        ctrl["total_orders"].to_numpy(),
    )
    outcomes_raw = [
        ("night_orders", _welch(free["night_orders"].to_numpy(), ctrl["night_orders"].to_numpy())),
        ("all_orders", _welch(free["total_orders"].to_numpy(), ctrl["total_orders"].to_numpy())),
        ("night_conversion", _welch(free["night_converted"].to_numpy(), ctrl["night_converted"].to_numpy())),
        ("overall_conversion", _welch(free["overall_converted"].to_numpy(), ctrl["overall_converted"].to_numpy())),
        ("overall_aov", aov_boot),
        ("var_c_per_user", _welch(free["total_var_c"].to_numpy(), ctrl["total_var_c"].to_numpy())),
    ]
    raw_pvals = [item[1]["p_value"] for item in outcomes_raw]
    reject, adj_pvals, _, _ = multipletests(raw_pvals, alpha=0.05, method="holm")

    holm_rows = []
    for (name, stats_dict), p_raw, p_adj, rej in zip(outcomes_raw, raw_pvals, adj_pvals, reject):
        holm_rows.append(
            {
                "outcome": name,
                "diff": stats_dict["diff"],
                "ci_low": stats_dict["ci_low"],
                "ci_high": stats_dict["ci_high"],
                "raw_p_value": float(p_raw),
                "holm_p_value": float(p_adj),
                "significant_at_0_05": bool(rej),
            }
        )

    con.close()

    result = {
        "balance": {
            "tenure_days": tenure_balance,
            "city": city_balance,
        },
        "tenure_adjusted_ols_hc2": ols_results,
        "economics_gates": econ_check,
        "breakeven_sensitivity": {
            "note": "Night volume scenarios hold per-order variable economics fixed.",
            "rows": sensitivity_rows,
        },
        "city_effects_exploratory": city_effects,
        "city_interaction_tests": interactions,
        "holm_correction": holm_rows,
    }
    (OUTPUTS_DIR / "robustness.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    _write_markdown(result)
    return result


def _write_markdown(res: dict) -> None:
    tb = res["balance"]["tenure_days"]
    cb = res["balance"]["city"]
    eg = res["economics_gates"]
    lines = [
        "# Zippto Night Owl — Phase 4.5 Robustness Checks",
        "",
        "## 1. Balance Checks (Tenure & City)",
        "",
        f"- **Tenure at launch (`assigned_at - signup_date`, days):** Free `{tb['free_mean']:.2f}` vs Control `{tb['control_mean']:.2f}` (diff `{tb['diff']:+.2f}`, 95% CI `{tb['ci_low']:.2f}` to `{tb['ci_high']:.2f}`, Welch `p = {tb['p_value']:.4f}`).",
        f"- **City distribution (chi-square):** `chi2 = {cb['chi2']:.4f}`, `df = {cb['dof']}`, `p = {cb['p_value']:.4f}`.",
        "",
        "| Group | Bengaluru | Gurugram | Hyderabad | Mumbai |",
        "|---|---:|---:|---:|---:|",
    ]
    for grp in ("control", "free_delivery"):
        c = cb["counts"][grp]
        s = cb["shares_pct"][grp]
        lines.append(
            f"| {grp} | {c['Bengaluru']:,} ({s['Bengaluru']:.2f}%) | {c['Gurugram']:,} ({s['Gurugram']:.2f}%) | "
            f"{c['Hyderabad']:,} ({s['Hyderabad']:.2f}%) | {c['Mumbai']:,} ({s['Mumbai']:.2f}%) |"
        )

    lines += [
        "",
        "## 2. Tenure-Adjusted OLS Estimates (HC2 Robust SEs)",
        "",
        "| Outcome | Coef (`treatment`) | HC2 SE | 95% CI | p-value |",
        "|---|---:|---:|---:|---:|",
    ]
    for k, v in res["tenure_adjusted_ols_hc2"].items():
        lines.append(
            f"| {k} | {v['coef']:+.4f} | {v['se']:.4f} | [{v['ci_low']:.4f}, {v['ci_high']:.4f}] | {v['p_value']:.6g} |"
        )

    lines += [
        "",
        "## 3. Economics Gates Check",
        "",
        f"- **Break-even orders / store-night:** `{eg['break_even_orders_per_store_night']:.2f}`",
        f"- **Actual orders / store-night:** `{eg['actual_orders_per_store_night']:.2f}`",
        f"- **Night stores losing money:** `{eg['stores_losing_money']} / {eg['stores_total']}`",
        f"- **Matches `outputs/economics.json`:** `{eg['matches_economics_json']}`",
        "",
        "## 4. Break-Even Sensitivity (Night Margin / Order, INR)",
        "",
        f"*{res['breakeven_sensitivity']['note']}*",
        "",
        "| Change | Store Cost Varied (₹) | Rider Cost Varied (₹) | Night Volume Varied (₹) |",
        "|---:|---:|---:|---:|",
    ]
    for r in res["breakeven_sensitivity"]["rows"]:
        lines.append(
            f"| {r['change_pct']:+d}% | {r['store_cost_cm_per_order']:.2f} | {r['rider_cost_cm_per_order']:.2f} | {r['night_volume_cm_per_order']:.2f} |"
        )

    lines += [
        "",
        "## 5. Experiment Effect by City (Exploratory) & Interaction Tests",
        "",
        "*Exploratory subgroup breakdown using the customer's city (`customers.city`).*",
        "",
        "| City | n (free / ctrl) | Night Orders / User Diff (95% CI) | Var Contrib / User Diff (95% CI) |",
        "|---|---:|---:|---:|",
    ]
    for r in res["city_effects_exploratory"]:
        nf = r["night_orders"]
        vc = r["var_c_per_user"]
        lines.append(
            f"| {r['city']} | {r['n_free']:,} / {r['n_control']:,} | "
            f"{nf['diff']:+.4f} [{nf['ci_low']:.4f}, {nf['ci_high']:.4f}] | "
            f"₹{vc['diff']:+.2f} [₹{vc['ci_low']:.2f}, ₹{vc['ci_high']:.2f}] |"
        )

    lines += [
        "",
        "**Joint `treatment × city` interaction tests (OLS, HC2):**",
    ]
    for k, v in res["city_interaction_tests"].items():
        lines.append(
            f"- `{k}`: `Wald chi2 = {v['chi2_stat']:.4f}`, `df = {v['df']}`, `p = {v['p_value']:.4f}`"
        )

    lines += [
        "",
        "## 6. Holm–Bonferroni Correction (6 Main Experiment Outcomes)",
        "",
        "| Outcome | Diff | 95% CI | Raw p-value | Holm-adjusted p-value | Significant (α=0.05) |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for r in res["holm_correction"]:
        lines.append(
            f"| {r['outcome']} | {r['diff']:+.4f} | [{r['ci_low']:.4f}, {r['ci_high']:.4f}] | "
            f"{r['raw_p_value']:.6g} | {r['holm_p_value']:.6g} | {'Yes' if r['significant_at_0_05'] else 'No'} |"
        )

    (OUTPUTS_DIR / "robustness.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    out = run_robustness()
    print("=== BALANCE ===")
    print("Tenure:", out["balance"]["tenure_days"])
    print("City chi2/p:", out["balance"]["city"]["chi2"], out["balance"]["city"]["p_value"])
    print("=== TENURE-ADJUSTED OLS (HC2) ===")
    print(out["tenure_adjusted_ols_hc2"])
    print("=== ECONOMICS GATES ===")
    print(out["economics_gates"])
    print("=== SENSITIVITY ===")
    for r in out["breakeven_sensitivity"]["rows"]:
        print(r)
    print("=== INTERACTION TESTS ===")
    print(out["city_interaction_tests"])
    print("=== HOLM ===")
    for r in out["holm_correction"]:
        print(r)
