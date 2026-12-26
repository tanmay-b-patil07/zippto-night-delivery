# AI Usage Log

Chronological log of AI-assisted work, verification steps, and any issues encountered.

## Phase 1 — Repo Setup & Data Quality (2026-12-26)

- **Asked:** Set up `c:\Users\admin\Desktop\zippto\` as the git root, move `PLAN.md` and `sql/` there, configure `.gitignore` to exclude raw data, create a Python 3.12 `.venv` with `duckdb` and `pytest`, run `sql/clean.sql` unchanged, write `outputs/data_quality.md`, add `tests/test_numbers.py` computing every gate from the data, and inspect `git status` before committing.
- **Returned:** Created `.gitignore`, `requirements.txt` (`duckdb==2.0.1`, `pytest==9.2.0`), `outputs/data_quality.md`, `tests/test_numbers.py`, `README.md`, and this `AI_LOG.md`.
- **Checks / Issues seen:**
  - Default `python` on PATH pointed to the Windows Store alias (`os error 1920`). Used Python 3.14.7's `uv` module to create `.venv` with the already-installed CPython `3.12.15`.
  - First `uv pip install` failed inside the sandbox due to no network access (DNS error to `pypi.org`); reran only that install step with network access.
  - Inline PowerShell `python -c` audit snippet hit a PowerShell quoting parser error on single quotes inside escaped double quotes; switched to a standalone audit script in the conversation scratch directory.
  - Confirmed trap from `PLAN.md`: refund timestamps extend to `2026-11-23 05:03:47` IST while the last delivered non-test order is `2026-11-22 23:59:33` IST, so basing `store_nights` on delivered orders correctly gives `896` store-nights.
  - Confirmed duplicate trap: `1,547` of the `3,702` duplicated order IDs have mixed `source_system` values.

## Phase 2 — Answers & Deploy Skeleton (2026-12-26)

- **Asked:** Run `sql/questions.sql`, write `outputs/answers.md` with each answer beside its query, build `app_data/*.parquet` via `build.py`, and create a minimal `app.py` showing four KPIs from `app_data/`.
- **Returned:** Created `outputs/answers.md`, `build.py`, `app_data/*.parquet`, and minimal `app.py` (reads only `app_data/`). Added Phase 2 gate assertions to `tests/test_numbers.py`.
- **Checks:** All 12 answers reproduced the Phase 2 gates exactly. Installed `streamlit` into `.venv` and pinned it in `requirements.txt`.

## Phase 3 — Unit Economics (2026-12-26)

- **Asked:** Build `economics.py` for the margin waterfall (day vs night), hourly/city/store tables, break-even (`2300 / variable contribution per order`), and refund sensitivity. Save outputs to `outputs/` and `app_data/`.
- **Returned:** Created `economics.py`, `outputs/economics.json`, `outputs/economics.md`, and `app_data/economics_{waterfall,hourly,city,stores}.parquet`. Added `test_phase3_economics_gates()` to `tests/test_numbers.py`.
- **Checks / Issues seen:** Initial `json.dumps` failed with `TypeError: Object of type Decimal is not JSON serializable` on DuckDB `round(sum(...), 2)` results; fixed with `default=float`. Note: `app_data/economics_*.parquet` had been generated just before that crash and were swept into the Phase 2 commit (`f2bc532`) by `git add app_data/`. All Phase 3 numbers matched `PLAN.md` exactly (break-even `50.14` vs `32.75` actual).

## Phase 4 — Experiment Analysis (2026-12-26)

- **Asked:** Build `experiment.py` at the customer level (all 42,000 assigned users, zeros included) with SRM, pre-launch balance, night/day/total frequency, night & overall conversion, fixed-seed customer-cluster bootstrap AOV, variable contribution per user, Welch 95% CIs, weekly lift, and treatment × week trend test with week fixed effects clustered by customer.
- **Returned:** Installed and pinned `scipy==1.18.1` and `statsmodels==0.15.0`. Created `experiment.py`, `outputs/experiment.json`, `outputs/weekly.csv`, `app_data/experiment_customers.parquet`, `app_data/experiment_weekly.parquet`. Added `test_phase4_experiment_gates()` to `tests/test_numbers.py`.
- **Checks / Issues seen:** Every Phase 4 gate matched `PLAN.md` exactly (SRM `p=0.3389`, night diff `0.0966`, var contrib `-₹7.75`, weekly slope `-0.0034`, overall conversion `p=0.89`, night conversion `p=0.38`). `uv pip install scipy statsmodels` required network access outside the sandbox.

## Phase 4.5 — Robustness Checks & Sensitivity (2026-12-26)

- **Asked:** Add tenure and city balance checks, tenure-adjusted OLS (HC2) for night orders and variable contribution per user, verify economics gates and `app_data` match, add one-at-a-time break-even sensitivity (-20%/-10%/+10%/+20%), exploratory city experiment effects with `treatment × city` interaction tests, and Holm correction across 6 main outcomes.
- **Returned:** Updated `build.py` to export `app_data/customers.parquet` (`tenure_days`, `city`), created `robustness.py`, `outputs/robustness.json`, `outputs/robustness.md`, `outputs/sensitivity.csv`, and added `test_phase4_5_robustness_gates()` to `tests/test_numbers.py`.
- **Checks / Issues seen:** Tenure showed a small imbalance (`-2.95` days, `p=0.0088`), but HC2 tenure-adjusted OLS barely changed effects (`+0.0969` night orders, `-₹7.81` var contrib). Under 6-outcome Holm correction, `var_c_per_user` moved from raw `p=0.0140` to adjusted `p=0.0559` (borderline / non-significant at α=0.05). City interaction tests were not significant (`p=0.3209` night orders, `p=0.0557` var contrib). All single-lever ±20% scenarios remained negative.

## Phase 5 — Full Streamlit Dashboard (2026-12-26)

- **Asked:** Build the 5-page Streamlit dashboard (`Overview`, `Economics`, `Customers`, `Experiment`, `Data Quality`) reading only `app_data/`, with active/disabled filter handling, safe `store_cost` allocation rules, scenario sliders, pre-launch labels, empty-selection safety, and contribution margin disclaimer.
- **Returned:** Created `dashboard_data.py` (pure DuckDB query layer), expanded `app.py` to all 5 pages with Altair charts (keeping `load_kpis()` intact), and added `test_phase5_dashboard_unfiltered_and_filter_rules()` to `tests/test_numbers.py`.
- **Checks:** Verified unfiltered dashboard numbers match `answers.md`, city-only filter subtracts matching `store_nights` grid, group filter uses precomputed `store_cost` allocation, and empty selections return cleanly.

## Phase 5.1 — Filter Bug Fix, UI Polish & AppTest (2026-12-26)

- **Bug found:** With default sidebar values, `dashboard_data._where_clauses()` compared `len(hours) < 24`, but `fact.parquet` only has 22 hours (no 04:00 or 05:00 orders), so default Economics wrongly triggered `allocated` mode.
- **Fix:** Compare selected `hours` and `groups` against the distinct values actually available in `fact` / `assignment`. Added `_fmt_inr()` for `-₹` formatting, removed arrows/green badges from the Experiment p-value metric and zero scenario delta (`-0.00`), moved the weekly launch line to `x = 8.5` (between W8 and W9), and dropped `is_night` from the Refund Sensitivity table.
- **Checks:** Added `test_phase5_1_apptest_defaults_and_reset()` (Streamlit `AppTest` verifying default grid mode, `32.75`, no allocation banner, and Reset restoring it) and `test_phase5_1_scenario_minus_20_store_and_rider()` (confirming about `+₹1.3` per order).

## Phase 7 — Submission Documents (2026-12-27)

- **Asked:** Generate `reports/report.pdf`, one-page `reports/cfo_memo.pdf`, `reports/ai_note.md`, and updated `README.md` using only numbers from `outputs/`; render both PDFs as PNGs and visually inspect for clipped text, broken `₹` symbols, and memo overflow; commit and push.
- **Returned:** Installed and pinned `reportlab==5.2.0` and `pymupdf==2.3`. Created `generate_reports.py`, `reports/report.pdf` (4 pages), `reports/cfo_memo.pdf` (1 page), `reports/ai_note.md`, and updated `README.md`.
- **Visual inspection fixes:**
  - Embedded Windows Segoe UI TTF fonts so all `₹` symbols render cleanly (verified on every page).
  - First pass of `cfo_memo.pdf` showed literal backticks around ``cost_sheet.json`` / ``cost_rider_by_hour.csv`` and missing `₹` prefix on `45.87/order` → fixed.
  - First pass of `report.pdf` page 3 wrapped `₹1,010,681.00` inside `Pkg` column; widened `Pkg` and then `Period` so neither wraps awkwardly.
  - Cleaned up Week 1/2/8 p-values and `-0.0000` diff on `report.pdf` page 4 (`<0.0001`, `+0.0000`).

## Final Fixes (2026-12-27)

- Replaced `"end blanket free night delivery"` with `"end the free night delivery offer (given to the test group) and do not roll it out"` across memo, report, and `README.md`.
- Updated Proposal 1 wording, added Mumbai (`~4.5%`) and Bengaluru (`~17%`) 3-store demand-loss tolerances, added the `₹7.15 lakh` loss-avoidance note, and changed `"Only combining"` to `"Of the scenarios tested, combining"`.
- Fixed 7 minor pandas-vs-DuckDB rounding differences in `dashboard_data.py` so every store value matches `outputs/economics.json` and `reports/report.pdf` identically; added `test_store_values_match_between_report_and_dashboard()`.
- Added City Day/Night and Hourly margin tables to `reports/report.pdf` (now 5 pages) and live Streamlit URL to both `README.md` and `report.pdf`.
- Updated `reports/ai_note.md` (credited Claude for `PLAN.md` and initial SQL, logged 912 vs 896 and "blanket" outline mistakes, replaced SQL provenance line with "metrics come from SQL; statistics come from Python", removed environment issues).
