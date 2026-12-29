# Spec

The rules every file follows. Several AI agents wrote parts of this project at the same time, so names, formulas and limits were fixed here first.

## Environment

- Run Python as `.venv\Scripts\python.exe` from the repo root. Modules run as `python -m src.train`.
- Connection settings are in `.env` (`PGHOST`, `PGPORT`=5433, `PGUSER`, `PGDATABASE`, `PGPASSWORD`). `src/db.py` loads them. The scripts never print the password. 5433 was the original machine's database. The Docker one uses 5434.
- `psql` is at `C:\Program Files\PostgreSQL\17\bin\psql.exe`.
- `data/holdout/` stays closed except for the final run.

## Population and target

- 36-month loans with a numeric `id`, issued 2012-01 to 2014-12 in the database. 2015 is held out.
- `default_flag`: 1 = `Charged Off` or `Default`, 0 = `Fully Paid`. Any other status is dropped and counted.

## Blocks (by `issue_d`)

| Block | From | To (inclusive) | Only use |
|---|---|---|---|
| `train` | 2012-01-01 | 2013-12-31 | Fit models, imputers, economics table |
| `val_a` | 2014-01-01 | 2014-04-30 | Tuning, early stopping |
| `val_b` | 2014-05-01 | 2014-08-31 | Calibration |
| `val_c` | 2014-09-01 | 2014-12-31 | Comparison, cutoff, review band |
| `test` | 2015-01-01 | 2015-12-31 | One final run |

No refit on 2014. No class weights, no resampling.

## Tables

- `raw_loans`: every CSV column as `text`, names from the CSV header.
- `loans_clean`: `id bigint primary key, issue_d date, block text, default_flag smallint`, then the 11 features.
- `loans_payments`: `id, funded_amnt, total_pymnt, total_rec_prncp, total_rec_int, total_rec_late_fee, recoveries, collection_recovery_fee, actual_profit` (money as `numeric`).
- `loans_benchmark`: `id, grade, sub_grade, int_rate, installment, addr_state`.
- `loans_dropped`: `issue_month, loan_status, n` for unresolved 36-month loans.

The last four share the same ids, except `loans_dropped`.

## Features (allowlist, in this order)

| Name | Definition |
|---|---|
| `loan_amnt` | as given |
| `annual_inc` | as given |
| `dti` | as given; negative or 999 becomes null |
| `fico_mid` | mean of `fico_range_low`, `fico_range_high` (never `last_fico_*`) |
| `emp_length_yrs` | `< 1 year` = 0, `10+ years` = 10, `n/a` or blank = null |
| `home_ownership` | upper case; `ANY`, `NONE`, `OTHER` become `OTHER` |
| `purpose` | as given |
| `inq_last_6mths` | as given |
| `revol_util` | percent as a number |
| `credit_history_months` | whole months from `earliest_cr_line` to `issue_d` |
| `loan_to_income` | `loan_amnt / annual_inc`; null when income is 0 or null |

Categorical: `home_ownership`, `purpose`. All others numeric. Nothing else may enter a model.

## Python interfaces

`src/features.py`: `FEATURES`, `CATEGORICAL`, `NUMERIC`, `BLOCKS` (name -> (start, end)), `load_block(name) -> DataFrame` (features plus `id, issue_d, default_flag, funded_amnt, actual_profit, grade`). `load_block("test")` raises.

`src/train.py`: `python -m src.train` fits both models and writes `models/candidate.joblib`:

```
{"features": [...],
 "models": {"xgb": M, "lr": M},
 "oof": {"xgb": DataFrame, "lr": DataFrame}}   # id, p (calibrated), default_flag, actual_profit, funded_amnt on train
M = {"pipeline": fitted sklearn Pipeline, "calibrator": {"a": float, "b": float}}
```

`predict_pd(M, df) -> ndarray`: calibrated p = sigmoid(a * logit(raw p) + b). Out-of-fold p on `train`: 5 folds, chosen hyperparameters, then the same calibrator.

`src/evaluate.py`: `metrics(y, p) -> dict` with `roc_auc, pr_auc, ks, brier`.

`src/profit.py`:

- `fit_economics(p, default_flag, profit, funded) -> {"p_mid", "g", "l"}` (lists, 5 bands)
- `expected_return(p, econ) -> ndarray`
- `choose_cutoff(score, profit) -> float`, where a higher score is better
- `review_limits(score, cutoff, share=0.10) -> (lo, hi)`
- `decide(score, cutoff, lo, hi) -> array of "approve" | "review" | "reject"`
- `weights_top_k(score, ids, k)`, `weights_grade(grade, k)`, `weights_random(n, k)`
- `compare(weights: dict, profit, funded, reference="xgb") -> DataFrame`

## Profit rule

- `actual_profit = total_pymnt - funded_amnt - collection_recovery_fee`
- Bands: quintiles of calibrated out-of-fold p on `train`, one table per model. `p_mid` is the band's median p.
- `g` = sum(profit)/sum(funded) over repaid loans in the band. `l` = -(sum(profit)/sum(funded)) over defaults in the band.
- A band with under 200 defaults uses the all-train `g` and `l`.
- Interpolate `g` and `l` linearly between `p_mid` values, constant beyond the ends.
- `ER = (1-p)*g(p) - p*l(p)`. `expected_profit = ER * loan_amnt`.
- **Ranking: by the chance of repayment, `1 - p`.** ER is reported, not used to rank.
- Cutoff: the chance of repayment that approves the best 85% of `val_c` loans.
- Review: the 10% of `val_c` loans nearest the cutoff, stored as limits. Loans unlike the training data also go to review: FICO under 660, `dti` over 40, or a blank `dti`, `inq_last_6mths`, `revol_util` or `annual_inc`.

### Changes made after seeing 2014 results, before any 2015 loan was read

1. **85% approval instead of the profit-maximising cutoff.** That cutoff approved 99.6%, because it treats money as free. Several shares were compared instead. 85% is a judgement: profit per $100 falls towards the riskiest loans in every 2014 block and is lowest in the last 5%. With a 5% yearly funding cost the best share was 99.6%, 95.2% and 86.3% in the three blocks (`src/approval_rate.py`).
2. **Ranking by `1 - p` instead of ER.** ER is built from five bands and dips near p = 0.058. That sent 2,493 safe `val_c` loans to review, and let a better FICO score turn an approval into a review. At 70%, ranking by p earned $1.80M, $2.17M and $2.48M more in the three blocks. Part of that is larger loans: per $100 it gained only on `val_c` (8.11 to 8.29) and barely moved on the others.
3. **Profit per $100 leads the comparison.** At a fixed number of loans, total profit rewards picking large ones. Choosing the largest 70% of `val_c` earns more in total ($47.8M) than any rule here.

The 2014 figures therefore flatter the final rule. Only 2015 tests it. One published 2015 figure, a default rate near 14.9%, was seen during research and not used.

## Benchmark comparison

- **Headline: profit per $100 at K = 70% of N.** Second table: K = number of loans above the app's cutoff (85% of `val_c`; on 2015 it is whatever share clears the frozen cutoff). That cutoff was chosen on XGBoost's own results, so it favours XGBoost.
- `val_c` profit is in-sample for the cutoff. Label it so.
- Weights sum to K. `xgb` and `lr`: top K by own `1 - p`, ties broken by a hash of the id. Grade: A to G, the marginal grade shares the remaining places equally. Random: K/N each.
- Report profit, dollars funded, profit per $100 funded, and the difference from the reference with a 95% interval: `d_i = (w_ref_i - w_i) * profit_i`, `sum(d) +/- 1.96 * sqrt(N) * sd(d)`. The gap per $100 uses the linear approximation of a ratio. Both treat loans as independent, so they are too narrow if whole months go well or badly together.
- Headline assumes reviewers follow the cutoff. Second figure: review loans earn zero, which is pessimistic for the rule that owns the band.
- Report mean predicted and actual return per block. `expected_profit` is a ranking estimate, not an unbiased dollar forecast.

## Final 2015 run (rules fixed before any 2015 outcome is read)

- Same SQL as `02_clean.sql`, with the year range as a parameter and a separate table set. No second copy of the feature logic.
- Freeze first: `models/frozen.json` records SHA-256 of the bundle, cutoff and limits, and is committed before the run.
- The run refuses to start if the hash differs or `results/final_2015.json` exists. That file is created before any 2015 row is read.
- Unresolved 2015 loans: drop them from the headline, report the count by month, and repeat profit and ROC-AUC with all of them counted as defaults.
- Loans unlike training (blank or out of range) stay in the headline. Their number is reported, and every table is repeated without them.
- A crash before any metric is written may be fixed and rerun, and is reported with the result. After a metric is seen, there is no rerun.
- `data/` is in `.gitignore` and `.dockerignore`.

## Frozen bundle and decision (`src/decide.py`)

`python -m src.decide` reads `models/candidate.joblib` and `val_c`, and writes `models/bundle.joblib`:

```
{"model_version": str,                      # e.g. "2012-2013-v2"
 "features": [...],
 "models": {"xgb": M, "lr": M},             # M gains "economics": {"p_mid", "g", "l"}
 "policy": {"model": "xgb", "cutoff": float, "review_lo": float, "review_hi": float}}
```

- `score(M, df) -> DataFrame` with columns `p` and `er`: the only path from features to an expected return. The API, the 2014 tables and the final run all call it.
- `decide_loans(bundle, df) -> DataFrame` with `p`, `er`, `expected_profit`, `decision`.
- Only `bundle.joblib` is committed. `candidate.joblib` is not (it holds one row per training loan).

## API

- `POST /predict` takes `loan_amnt, annual_inc, dti, fico, emp_length_yrs, home_ownership, purpose, inq_last_6mths, revol_util, credit_history_months`. The server computes `loan_to_income` and maps `fico` to `fico_mid`.
- Only `emp_length_yrs` and `revol_util` may be null or omitted. No training loan lacked `dti` or `inq_last_6mths`, so the model cannot judge a blank there: blanking inquiries alone changed 41% of decisions in a sample of `val_c`.
- Response: `default_probability, decision, expected_profit, top_reasons, model_version`. `top_reasons` is up to 3 of `{"feature", "value", "effect"}`, risk-raising drivers only, largest first.
- `GET /health`: `{"status": "ok", "model_version": ...}`.
- Services: `db` (host port 5434 in Compose, as 5433 is the development database), `api` 8000, `app` 8501 with `API_URL=http://api:8000`.
- `src/explain.py`: `top_reasons(M, row_df, n=3)` from XGBoost's own SHAP values (`pred_contribs`), with one-hot columns summed back to their feature.
