# AI Usage Note

Summary of AI-assisted development for **Zippto Night Owl**, grounded in [`AI_LOG.md`](../AI_LOG.md).

## Workflow

`PLAN.md` and the initial SQL (`sql/clean.sql`, `sql/questions.sql`) were prepared with **Claude**. Antigravity was then used phase-by-phase to implement the Python analyses, Streamlit dashboard, tests, and PDF reports. `sql/clean.sql` and `sql/questions.sql` remained unchanged as the single source of truth for metric definitions, and every phase was gated by automated `pytest` assertions (`tests/test_numbers.py`).

## Real Mistakes That Happened (and How Each Was Caught & Fixed)

1. **Claude's first SQL draft gave 912 store-nights instead of 896**
   - *What happened:* Refund rows extend into 23 Nov 2026, one day past the last delivered non-test order (22 Nov 2026). Deriving the `store_nights` end date from all rows gave `912` store-nights (`-₹25.62` night margin per order) instead of `896` (`-₹24.36`).
   - *Fix:* Anchored `store_nights` to `max(ts)` for `status = 'DELIVERED' AND NOT is_test` (`2026-11-22`), giving `896` store-nights.

2. **Claude's memo outline wrongly said "blanket" free delivery**
   - *What happened:* Free night delivery was only given to the random **test group** (`free_delivery`, ~50% of users) during the experiment, not rolled out to all customers.
   - *Fix:* Replaced "end blanket free night delivery" across the memo, report, and README with *"end the free night delivery offer (given to the test group) and do not roll it out"*.

3. **False "allocated" filter banner while all unit tests passed (Phase 5 → Phase 5.1)**
   - *What happened:* `dashboard_data._where_clauses()` checked `len(hours) < 24` to decide whether the user had filtered by hour. Because `fact.parquet` contains only **22** distinct hours (there are no 04:00 or 05:00 orders), the default sidebar selection (`len(hours) == 22`) wrongly triggered `allocated` mode and displayed the allocation warning banner on the unfiltered Economics page.
   - *Why tests missed it initially:* Phase 5 tested `dd.query_economics()` with `hours=None`, not the actual default widget list passed by the Streamlit sidebar.
   - *Fix:* Compared selected `hours` and `groups` against the distinct values actually available in `fact` / `assignment`, and added a Streamlit **`AppTest`** test (`test_phase5_1_apptest_defaults_and_reset`) that loads `app.py` with its default widgets, checks `grid` mode + `32.75` + no allocation banner, filters to one group, and verifies **Reset filters** restores the clean state.

4. **Initial balance check missed customer tenure (Phase 4 → Phase 4.5)**
   - *What happened:* Phase 4 checked SRM (`p = 0.3389`), `pre_orders` (`p = 0.8257`), and `pre_gmv` (`p = 0.5337`), all balanced, but did not check customer tenure (`assigned_at - signup_date`) or city balance from `customers.csv`.
   - *What the follow-up found:* Adding tenure and city balance checks in Phase 4.5 uncovered a small but statistically significant tenure imbalance: free delivery averages `253.62` days vs control `256.57` days (diff `-2.95` days, `p = 0.0088`). City balance passed (`p = 0.4925`).
   - *Impact:* Re-running treatment effects with tenure-adjusted OLS and HC2 robust standard errors barely moved the estimates (`+0.0969` vs `+0.0966` night orders/user; `-₹7.81` vs `-₹7.75` variable contribution/user), so conclusions did not change.

5. **`Decimal` JSON serialization crash in `economics.py` (Phase 3)**
   - *What happened:* DuckDB returned `Decimal` objects for `round(sum(...), 2)` columns. The first run of `economics.py` crashed at `json.dumps(...)` with `TypeError: Object of type Decimal is not JSON serializable`.
   - *Fix:* Passed `default=float` to `json.dumps(...)` and reran `economics.py`.

6. **Phase 3 parquet files landed in the Phase 2 commit**
   - *What happened:* Because `economics.py` wrote `app_data/economics_{waterfall,hourly,city,stores}.parquet` right before crashing at `json.dumps`, running `git add app_data/` while committing Phase 2 (`f2bc532`) swept those four Phase 3 parquet files into the Phase 2 commit instead of the Phase 3 commit (`b73c2bb`).
   - *How it was handled:* Left history untouched (no force-push/rewrite), logged it transparently in `AI_LOG.md`, and verified `app_data/` matches `outputs/economics.json`.

## Verification Summary

- All automated checks in `tests/test_numbers.py` pass against `sql/clean.sql`, `sql/questions.sql`, `economics.py`, `experiment.py`, `robustness.py`, `dashboard_data.py`, and Streamlit `AppTest`.
- **Metrics come from SQL; statistics come from Python.**
