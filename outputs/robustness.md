# Zippto Night Owl — Phase 4.5 Robustness Checks

## 1. Balance Checks (Tenure & City)

- **Tenure at launch (`assigned_at - signup_date`, days):** Free `253.62` vs Control `256.57` (diff `-2.95`, 95% CI `-5.16` to `-0.74`, Welch `p = 0.0088`).
- **City distribution (chi-square):** `chi2 = 2.4062`, `df = 3`, `p = 0.4925`.

| Group | Bengaluru | Gurugram | Hyderabad | Mumbai |
|---|---:|---:|---:|---:|
| control | 7,119 (34.06%) | 3,798 (18.17%) | 3,731 (17.85%) | 6,254 (29.92%) |
| free_delivery | 7,255 (34.39%) | 3,729 (17.67%) | 3,727 (17.67%) | 6,387 (30.27%) |

## 2. Tenure-Adjusted OLS Estimates (HC2 Robust SEs)

| Outcome | Coef (`treatment`) | HC2 SE | 95% CI | p-value |
|---|---:|---:|---:|---:|
| night_orders_per_user | +0.0969 | 0.0151 | [0.0673, 0.1265] | 1.44363e-10 |
| var_c_per_user | -7.8097 | 3.1542 | [-13.9918, -1.6276] | 0.0132878 |

## 3. Economics Gates Check

- **Break-even orders / store-night:** `50.14`
- **Actual orders / store-night:** `32.75`
- **Night stores losing money:** `16 / 16`
- **Matches `outputs/economics.json`:** `True`

## 4. Break-Even Sensitivity (Night Margin / Order, INR)

*Night volume scenarios hold per-order variable economics fixed.*

| Change | Store Cost Varied (₹) | Rider Cost Varied (₹) | Night Volume Varied (₹) |
|---:|---:|---:|---:|
| -20% | -10.32 | -12.76 | -41.92 |
| -10% | -17.34 | -18.56 | -32.17 |
| +0% | -24.36 | -24.36 | -24.36 |
| +10% | -31.39 | -30.16 | -17.98 |
| +20% | -38.41 | -35.96 | -12.66 |

## 5. Experiment Effect by City (Exploratory) & Interaction Tests

*Exploratory subgroup breakdown using the customer's city (`customers.city`).*

| City | n (free / ctrl) | Night Orders / User Diff (95% CI) | Var Contrib / User Diff (95% CI) |
|---|---:|---:|---:|
| Bengaluru | 7,255 / 7,119 | +0.0713 [0.0208, 0.1219] | ₹+1.35 [₹-9.08, ₹11.78] |
| Gurugram | 3,729 / 3,798 | +0.1374 [0.0665, 0.2083] | ₹-5.52 [₹-20.00, ₹8.96] |
| Hyderabad | 3,727 / 3,731 | +0.0675 [-0.0017, 0.1367] | ₹-23.34 [₹-37.95, ₹-8.73] |
| Mumbai | 6,387 / 6,254 | +0.1178 [0.0636, 0.1720] | ₹-10.27 [₹-21.78, ₹1.24] |

**Joint `treatment × city` interaction tests (OLS, HC2):**
- `night_orders_per_user`: `Wald chi2 = 3.4990`, `df = 3`, `p = 0.3209`
- `var_c_per_user`: `Wald chi2 = 7.5730`, `df = 3`, `p = 0.0557`

## 6. Holm–Bonferroni Correction (6 Main Experiment Outcomes)

| Outcome | Diff | 95% CI | Raw p-value | Holm-adjusted p-value | Significant (α=0.05) |
|---|---:|---:|---:|---:|---|
| night_orders | +0.0966 | [0.0670, 0.1262] | 1.66098e-10 | 9.96585e-10 | Yes |
| all_orders | +0.1292 | [0.0635, 0.1949] | 0.000115484 | 0.000577419 | Yes |
| night_conversion | +0.0035 | [-0.0043, 0.0114] | 0.377278 | 1 | No |
| overall_conversion | +0.0004 | [-0.0055, 0.0063] | 0.890895 | 1 | No |
| overall_aov | +0.4405 | [-2.0952, 2.8867] | 0.743 | 1 | No |
| var_c_per_user | -7.7527 | [-13.9342, -1.5712] | 0.0139666 | 0.0558663 | No |
