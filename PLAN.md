# Zippto Night Owl: Implementation Plan

## 0. Deadline: check this first
The public rules page (https://acciojob.com/aiopen/rules) says **26 Dec 2026, 11:59 PM IST** and that late submissions are not scored. The research report says 27 Dec. Open your portal now. **Unless it clearly shows 27 Dec, submit tonight.**

Latest-by checkpoints (IST). If you are behind, cut from the bottom of the priority list in section 6.

| By | Must exist |
|---|---|
| 18:00 | Public repo, cleaning SQL, 12 answers |
| 19:00 | Skeleton dashboard already deployed and opening logged out |
| 20:30 | Economics and experiment analysis |
| 21:30 | Dashboard filters, report, CFO memo |
| 22:30 | Submitted, all links tested in a private window |

## 1. The problem in plain words
- Zippto started delivering from 00:00 to 04:00 IST on 28 Sep 2026 in four cities.
- A random half of customers got free night delivery.
- **CFO:** "Nights lose money." This is a unit economics question.
- **Growth:** "Nights build a habit." This is an experiment and retention question.
- You must answer both and recommend one action.

## 2. Verified findings (recomputed from the raw ZIP)
- All 12 answers in the report reproduce. `sql/questions.sql` returns them.
- Night margin is **-₹24.36** per order, day is **+₹94.88**.
- Night variable contribution is +₹13.46 lakh. Night store cost is ₹20.61 lakh. The fixed cost causes the loss.
- **All 16 night stores lose money**, Bengaluru's included (best: SBEN01, -₹6,753 over 8 weeks; worst: SGUR00, -₹70,873).
- Night orders look mostly additive: day orders averaged 17,907 a week before launch and 18,048 after. This is a before/after comparison, not proof.
- Free delivery did not measurably change day orders: +0.033 per user (95% CI -0.026 to +0.091).
- Waived fees total ₹3.94 lakh (₹13.42 per night order). Adding them back, with volume held fixed, still leaves about -₹10.9. **Ending free delivery alone will not fix nights.**
- Night-order lift: +14.85% overall, about +37% in week 1, about 0% in week 8.

## 3. Decisions to state openly (and defend in the walkthrough)

| Decision | Choice | Why / alternative |
|---|---|---|
| Night window | hours 0 to 3 | 04:00 is day, matching the rider cost table |
| Refunds in margin | Subtract from GMV | Refunded money is not kept. The literal cost-sheet formula omits refunds and gives **-₹21.52 night / +₹97.17 day**. Same conclusion. Report both. |
| AOV | Gross GMV | Question 4 says GMV |
| Store-night grid | 28 Sep to 22 Nov, 896 store-nights | Ends at the last delivered order |
| Primary experiment money metric | Variable contribution per assigned user | Shared store cost is not caused by one group |
| Experiment unit | Customer (all 42,000) | It is the unit that was randomised |

## 4. Corrections and traps
1. **Duplicates are not identical.** 1,547 duplicated IDs have one `app` row and one `legacy_pos` row. After UTC conversion their other fields agree, which is good evidence the conversion is right. A check that compares `source_system` will fail.
2. **Refund rows run into 23 Nov.** Taking the grid end date from all rows gives 912 store-nights and -₹25.62. Correct: 896 and -₹24.36.
3. **Dashboard filters must not re-split the ₹2,300.** Allocate once in the fact table. If you filter first and then allocate, an experiment-group filter charges one group the whole store cost.
4. **Zero-order nights:** none exist here, but total margin must still subtract the store-night grid, not the sum of allocations.
5. **Experiment filter and city:** use the customer's city for denominators. Disable the store filter on the experiment page.
6. **Habit is not tested.** The incentive was never removed, so say "early frequency lift that faded", not "no habit can form".
7. **Repeat rate 85.72%** is descriptive. It has no control group or pre-launch night comparison.

## 5. Architecture
One source of truth: **DuckDB SQL** cleans and answers. Python only does statistics and the UI. This is simpler than the report's layout of six modules plus notebooks, and easier to explain.

```
raw files (gitignored)
  -> sql/clean.sql       -> fact, store_nights, assignment
  -> sql/questions.sql   -> outputs/answers.md
  -> experiment.py       -> outputs/experiment.json, weekly.csv
  -> build.py            -> app_data/*.parquet (committed)
  -> app.py (Streamlit)  -> reads only app_data/
```

- `build.py` runs from the raw-file folder and exports only the columns the app needs: order time, city, store, hour, group, money fields, minutes, and `customer_id` (needed for repeat rate). Check whether the competition terms allow publishing this derived data. Never commit API keys.
- Files: `sql/`, `build.py`, `experiment.py`, `app.py`, `tests/test_numbers.py`, `requirements.txt` (pinned), `README.md`, `reports/`.
- Performance: DuckDB handles 340k rows easily. Cache parquet loads with `st.cache_data`.

## 6. Priority order
1. M1 data quality (12) and M3 questions (20)
2. M2 unit economics (18) and M4 experiment (20)
3. M5 dashboard (12), M6 memo (10), M7 AI note (8)
4. Bonus only after everything above works. The day-order check in section 2 is nearly free. Skip the chat box and forecast tonight.

Point values come from the research report. I could not confirm them on the public rules page.

## 7. Prompts for Antigravity
Put `PLAN.md`, `sql/` and the raw files in the project folder. Run one phase at a time, read the diff, pass the gate, then commit. The rules say commit history is reviewed.

**Standing instruction (paste first)**
> Read PLAN.md. Use the SQL in sql/ as the definition of every metric. Do not invent numbers, columns or definitions; ask me if something is unclear. Do not copy code from other repositories. After each phase, run the checks, show me the output, explain the code in plain language, and stop.

**Phase 1: repo and data quality**
> Create the structure in section 5 and .gitignore the raw files. Run sql/clean.sql. Write outputs/data_quality.md with each issue, affected rows and fix. Add tests/test_numbers.py asserting the gates below.

Gate: raw 340,249; unique 336,547; duplicates removed 3,702; UTC rows 102,224; city variants 102,359; test orders 900 unique; clean delivered 316,981; 896 store-nights; store cost 2,060,800; no orphan refunds.

**Phase 2: answers and deploy skeleton**
> Run sql/questions.sql and write outputs/answers.md with each answer beside its query. Then make a minimal app.py showing four KPIs from app_data/ so I can deploy now.

Gate: 316,981 / 16.89% / AOV 475.08 vs 575.30 / on-time 80.31 vs 66.58 / margin -24.36 vs 94.88 / Hyderabad -54.67 / repeat 85.72 / refunds 2.72 vs 1.81 / per user 0.7467 vs 0.6501, +14.85%.

**Phase 3: economics**
> Build the margin waterfall (net revenue, rider, packaging, store cost) for day and night, margin by hour and city, a store table with orders per store-night, and break-even = 2300 / variable contribution per order. Show the refund sensitivity from section 3.

Gate: break-even about 50 orders per store-night against 32.75 actual.

**Phase 4: experiment**
> One row per assigned customer, zeros included. Report sample ratio test, pre-launch balance, night frequency, night and overall conversion, AOV (customer bootstrap with fixed seed), variable contribution per user, Welch 95% CIs, and weekly lift. Test the trend with treatment x week and week fixed effects, clustered by customer.

Gate: SRM p=0.339; night difference 0.0966 (CI 0.067 to 0.126); variable contribution -₹7.75 (CI -13.93 to -1.57); weekly slope -0.0034; conversion not significant (p=0.89 overall, 0.38 night).

**Phase 5: dashboard**
> Pages: Overview, Economics, Experiment, Data quality. Filters: city, week, hour band, experiment group, with a reset button. Drill down city to store. Never recompute store_cost after filtering. Handle empty selections without errors.

Gate: unfiltered values equal answers.md; city night margins match; works logged out.

**Phase 6: report and memo**
> Draft reports/report.pdf (data quality, 12 answers with queries, economics, experiment, limits) and a one-page reports/cfo_memo.pdf using only numbers from outputs/.

Gate: memo fits one page and you agree with every sentence.

## 8. CFO memo skeleton
**Decision:** Stop blanket free delivery. Run night service only where a store can reach break-even, on a time-limited trial with a stop rule.

- **Money:** -₹24.36 per night order; -₹7.15 lakh over 8 weeks. At that run rate, about ₹46 lakh a year.
- **Scale needed:** about 50 orders per store-night; actual 32.75. No store gets there.
- **Incentive:** early lift that faded to zero; lower variable contribution per user.
- **Options to test:** consolidate to fewer night stores per city (start with Gurugram and Hyderabad), then a small night fee or basket minimum.
- **Stop rule (proposed):** close night service in a city if its stores are still below break-even after a 6-week trial.
- **Risks:** consolidation assumes demand moves to the remaining store and delivery times hold. Neither is in the data. Closing may lose customers. Only 8 weeks observed. Costs cover only what the cost sheet lists.

Arithmetic behind consolidation (night orders per night, split over fewer stores, against about 50 needed). Each city has 4 night stores today.

| City | Orders per night | Most stores that could reach break-even |
|---|---:|---:|
| Bengaluru | 180 | 3 |
| Mumbai | 160 | 3 |
| Gurugram | 94 | 1 |
| Hyderabad | 90 | 1 |

This holds only **if** no orders are lost. One store covering Gurugram or Hyderabad at night may be unrealistic for fast delivery, so suspending night service there is a real alternative.

## 9. AI note (M7) and walkthrough
Keep `AI_LOG.md` as you go: what you asked, what came back, how you checked it, what was wrong. Record only mistakes you actually saw. Trap 2 came up while this plan was prepared; mention it only as an AI-assisted check you reviewed and reproduced.

Be ready to answer without notes:
1. Why not shift every timestamp by 5:30? Only `Z` rows are UTC.
2. How does the ₹2,300 get into margin, and what about an empty night?
3. Why all assigned users as the denominator?
4. Could the experiment be wrong? Short window, shared stores between groups, many metrics tested, incentive never removed. The contribution result (p=0.014) is weaker than the frequency result.
5. Why is night positive before store cost but negative after?

## 10. Submit checklist
- [ ] Fresh public repo, created on or after 21 Dec, several real commits
- [ ] Dashboard and report open logged out
- [ ] Numbers identical across answers, dashboard, report and memo
- [ ] Three lines: what it does, how it works, what comes next
- [ ] Links re-tested right before submitting
- [ ] Live link stays up until 31 Jan (free hosting may sleep; open it now and then)
