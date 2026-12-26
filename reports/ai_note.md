# AI Usage Note

Summary of AI-assisted development for **Zippto Night Owl**, grounded in [`AI_LOG.md`](../AI_LOG.md).

## Workflow

AI assistance (Antigravity) was used phase-by-phase following `PLAN.md`. `sql/clean.sql` and `sql/questions.sql` remained unchanged as the single source of truth for all metrics. Every phase was gated by automated `pytest` assertions computed directly from the data (`tests/test_numbers.py`, currently 26 passing tests) and reviewed before pushing to GitHub.

## Real Mistakes That Happened (and How Each Was Caught & Fixed)

1. **False "allocated" filter banner while all unit tests passed (Phase 5 → Phase 5.1)**
   - *What happened:* `dashboard_data._where_clauses()` checked `len(hours) < 24` to decide whether the user had filtered by hour. Because `fact.parquet` contains only **22** distinct hours (there are no 04:00 or 05:00 orders), the default sidebar selection (`len(hours) == 22`) wrongly triggered `allocated` mode and displayed the allocation warning banner on the unfiltered Economics page.
   - *Why tests missed it initially:* Phase 5 tested `dd.query_economics()` with `hours=None`, not the actual default widget list passed by the Streamlit sidebar.
   - *Fix:* Compared selected `hours` and `groups` against the distinct values actually available in `fact` / `assignment`, and added a Streamlit **`AppTest`** test (`test_phase5_1_apptest_defaults_and_reset`) that loads `app.py` with its default widgets, checks `grid` mode + `32.75` + no allocation banner, filters to one group, and verifies **Reset filters** restores the clean state.

2. **Initial balance check missed customer tenure (Phase 4 → Phase 4.5)**
   - *What happened:* Phase 4 checked SRM (`p = 0.3389`), `pre_orders` (`p = 0.8257`), and `pre_gmv` (`p = 0.5337`), all balanced, but did not check customer tenure (`assigned_at - signup_date`) or city balance from `customers.csv`.
   - *What the follow-up found:* Adding tenure and city balance checks in Phase 4.5 uncovered a small but statistically significant tenure imbalance: free delivery averages `253.62` days vs control `256.57` days (diff `-2.95` days, `p = 0.0088`). City balance passed (`p = 0.4925`).
   - *Impact:* Re-running treatment effects with tenure-adjusted OLS and HC2 robust standard errors barely moved the estimates (`+0.0969` vs `+0.0966` night orders/user; `-₹7.81` vs `-₹7.75` variable contribution/user), so conclusions did not change.

3. **`Decimal` JSON serialization crash in `economics.py` (Phase 3)**
   - *What happened:* DuckDB returned `Decimal` objects for `round(sum(...), 2)` columns. The first run of `economics.py` crashed at `json.dumps(...)` with `TypeError: Object of type Decimal is not JSON serializable`.
   - *Fix:* Passed `default=float` to `json.dumps(...)` and reran `economics.py`.

4. **Phase 3 parquet files landed in the Phase 2 commit**
   - *What happened:* Because `economics.py` wrote `app_data/economics_{waterfall,hourly,city,stores}.parquet` right before crashing at `json.dumps`, running `git add app_data/` while committing Phase 2 (`f2bc532`) swept those four Phase 3 parquet files into the Phase 2 commit instead of the Phase 3 commit (`b73c2bb`).
   - *How it was handled:* Left history untouched (no force-push/rewrite), logged it transparently in `AI_LOG.md`, and verified `app_data/` matches `outputs/economics.json`.

## Other Environment Issues Seen

- Default `python` on Windows PATH pointed to the Microsoft Store alias (`os error 1920`); resolved by creating `.venv` with CPython `3.12.15` via `uv`.
- Inline PowerShell `python -c` snippets hit quoting errors; switched to standalone scripts.
- Package installs (`duckdb`, `pytest`, `streamlit`, `scipy`, `statsmodels`, `reportlab`, `pymupdf`) and `git push` required running outside the sandbox for network access.
- Initial headless Streamlit health check stalled trying to create `credentials.toml`; fixed with `STREAMLIT_BROWSER_GATHER_USAGE_STATS=false`, `stdin=subprocess.DEVNULL`, and a temporary `HOME`/`USERPROFILE`.

## Verification Summary

- All 26 tests in `tests/test_numbers.py` pass against `sql/clean.sql`, `sql/questions.sql`, `economics.py`, `experiment.py`, `robustness.py`, `dashboard_data.py`, and Streamlit `AppTest`.
- Every number in `outputs/`, the dashboard, `reports/report.pdf`, and `reports/cfo_memo.pdf` traces back to the unchanged SQL in `sql/`.
