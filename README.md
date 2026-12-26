# Zippto Night Owl Analysis

- **What it does:** Evaluates Zippto's 00:00–04:00 IST night delivery launch and free night delivery experiment to decide whether to continue, change, or stop the service.
- **How it works:** DuckDB SQL (`sql/clean.sql`, `sql/questions.sql`) cleans the raw data once and exports derived parquet tables (`app_data/`) that power the unit economics, experiment, robustness checks, interactive Streamlit dashboard, and PDF reports.
- **What comes next:** Run a 6-week, time-limited trial of consolidated night stores with blanket free delivery turned off and a pre-agreed break-even stop rule before scaling or shutting down any city.

## Live Link

- **Dashboard (Streamlit Community Cloud):** `<ADD_STREAMLIT_CLOUD_URL>` *(deploy `tanmay-b-patil07/zippto-night-delivery`, branch `main`, main file `app.py` via https://share.streamlit.io and paste the public URL here)*
- **Report:** [`reports/report.pdf`](reports/report.pdf)
- **CFO Memo (1 page):** [`reports/cfo_memo.pdf`](reports/cfo_memo.pdf)
- **AI Note:** [`reports/ai_note.md`](reports/ai_note.md)

## Key Definitions

- **Night:** Orders placed between **00:00 and 04:00 IST** (`hour(ts) < 4`). Everything else is **day**.
- **Since launch:** Orders placed on or after **28 Sep 2026, 00:00 IST** (weeks 9–16; weeks 1–8 are pre-launch).
- **Cleaned orders:** Delivered, non-test orders after deduplication (preferring `app`), city-name standardization, UTC (`Z`) → IST (+05:30) conversion, and refund linkage (`refund_gmv`).
- **Contribution margin (not net profit):** `gross_margin_on_goods * (GMV - refund_gmv - discount) + delivery_fee - rider_cost - packaging_cost - store_cost`, where `store_cost` is ₹2,300 per night-enabled store per night across the 896 store-night grid (`2026-09-28` to `2026-11-22`).
- **Experiment unit:** All **42,000** assigned customers (zeros included). Primary money metric is variable contribution per assigned user (shared store cost is not caused by one arm).

## How to Run

```powershell
# 1. Create environment and install pinned dependencies
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

# 2. Rebuild derived parquet files (requires raw data folder locally)
.venv\Scripts\python.exe build.py

# 3. Run analysis scripts
.venv\Scripts\python.exe economics.py
.venv\Scripts\python.exe experiment.py
.venv\Scripts\python.exe robustness.py

# 4. Run all 26 verification gates (including Streamlit AppTest)
.venv\Scripts\python.exe -m pytest -v

# 5. Launch the dashboard locally
.venv\Scripts\streamlit.exe run app.py
```

## Project Layout

- `sql/` — `clean.sql` and `questions.sql` (unchanged single source of truth)
- `build.py` — exports derived parquet tables to `app_data/`
- `economics.py`, `experiment.py`, `robustness.py` — analysis scripts saving to `outputs/` and `app_data/`
- `dashboard_data.py`, `app.py` — 5-page Streamlit dashboard (`Overview`, `Economics`, `Customers`, `Experiment`, `Data Quality`)
- `outputs/` — JSON, CSV, and Markdown outputs powering reports and tests
- `reports/` — `report.pdf`, `cfo_memo.pdf`, and `ai_note.md`
- `tests/test_numbers.py` — 26 automated gate tests
