# Zippto Night Owl Analysis

Analysis of Zippto's 00:00–04:00 IST night delivery launch (28 Sep 2026) and free night delivery experiment.

## Layout

- `PLAN.md` — implementation plan, definitions, verified findings, and phase gates.
- `sql/clean.sql` — DuckDB SQL source of truth for data cleaning and the `fact` / `store_nights` tables.
- `sql/questions.sql` — DuckDB SQL queries for the 12 business questions.
- `outputs/` — generated markdown reports (`data_quality.md`, etc.).
- `tests/test_numbers.py` — automated pytest checks computed directly from `sql/clean.sql`.
- Raw data lives locally in `1797833337810-zippto_night_owl_v1.1/` (gitignored).

## Setup

```powershell
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

## Phase 1 Checks

```powershell
.venv\Scripts\python.exe -m pytest -v
```
