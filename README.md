# Credit risk decision system

This project estimates the chance that a loan will not be repaid, then recommends approve, reject or manual review. It was built on 306,462 LendingClub loans from 2012 to 2014 and tested once on 283,026 loans from 2015.

**Try it: [credit-risk-analyzer-loan.streamlit.app](https://credit-risk-analyzer-loan.streamlit.app/).** Press an example button to see a decision. If the page is asleep, wake it and wait a minute.

It is a learning project. **Do not use it for real lending.**

## Results on 2015 loans

**In short:** at the same approval rate, the model earned clearly more than random picking, a little more than LendingClub's own grades, and barely more than a much simpler model.

Each rule approves the 70% of loans it likes best. That share was fixed before any 2015 loan was read. *Grade* is LendingClub's own A to G rating. *XGBoost* combines many small decision trees, and *logistic regression* is the simpler, standard method. The last four columns measure how well defaults were predicted and are explained below.

| Rule | Profit per $100 lent | Total profit | ROC-AUC | PR-AUC | KS | Brier |
|---|---|---|---|---|---|---|
| **XGBoost (used by the app)** | **$7.11** | $187.8M | 0.6577 | 0.2371 | 0.2276 | 0.1220 |
| Logistic regression | $7.05 | $187.4M | 0.6532 | 0.2342 | 0.2196 | 0.1224 |
| LendingClub grade | $6.94 | $180.0M | 0.6675 | 0.2308 | - | - |
| Random approval | $6.35 | $161.2M | - | - | - | - |

How far ahead XGBoost finished, with 95% intervals:

| XGBoost against | Per $100 lent | In total |
|---|---|---|
| Logistic regression | $0.06 (0.01 to 0.11) | $0.4M (-1.0 to 1.8) |
| LendingClub grade | $0.17 (0.10 to 0.24) | $7.8M (5.9 to 9.7) |
| Random approval | $0.75 (0.68 to 0.82) | $26.6M (24.8 to 28.4) |

- Profit is simulated and covers the whole three years. It is not a yearly return.
- The intervals treat loans as independent. If whole months go badly together, the true intervals are wider.
- ROC-AUC, PR-AUC and KS measure how well a rule puts bad loans below good ones. Higher is better. Brier measures the error of the probabilities, and lower is better. Grade has no probabilities, so it has no Brier score, and KS was not worked out for it.
- 147 loans from 2015 had no final outcome and were left out. Counting them all as defaults leaves XGBoost at $7.11 per $100 and its ROC-AUC at 0.6577.

Every figure in this section comes from [`results/final_2015.json`](results/final_2015.json), the record of the single 2015 run.

## What didn't work

- **LendingClub's grade ranks defaults better.** Its ROC-AUC is 0.6675, against 0.6577 for XGBoost. XGBoost still earns more because it finds the safer loans inside each grade, where borrowers pay similar interest. Among grade C loans in 2015, its picks earned $7.37 per $100 and the ones it passed over earned $4.70. The same held in all seven grades ([`results/grade_picks_2015.csv`](results/grade_picks_2015.csv), worked out after the test).
- **LendingClub's 35 sub-grades are a tougher rival than its 7 grades.** The final test used the grades. Checked afterwards, sub-grades beat XGBoost at ranking defaults on both measures (ROC-AUC 0.679, PR-AUC 0.251). XGBoost's profit lead shrinks to $0.13 per $100 (0.05 to 0.21). See [`results/subgrade.csv`](results/subgrade.csv).
- **XGBoost barely beats logistic regression.** The lead is 6 cents per $100. The lead in total dollars could be zero or negative, and logistic regression earned more in 5 of the 12 months.
- **At the app's own cutoff, the lead over grade per $100 is not clear.** That cutoff lets 86.1% of 2015 loans through. The lead there is $0.03, with an interval from -0.03 to 0.09. The lead in total is $3.4M (1.5 to 5.2).
- **Manual review could cancel the gain.** If every loan sent to review at that cutoff earned nothing, XGBoost would make $5.2M less than grade in total, and $6.7M less than logistic regression.
- **Expected profit runs far too high.** The model predicted a 10.4% return on all 2015 loans. They returned 6.4%. Use it to compare loans, not to forecast money.
- **The drift check gave no warning.** The population stability index (PSI) compares new loans with the training loans. No input reached 0.1, the level that means "watch". Meanwhile, returns fell from 10.3% in early 2014 to 5.8% in late 2015. PSI only sees inputs, so outcomes need their own check.

## The test was not perfectly blind

- **The rule changed after the 2014 results were seen, but before any 2015 loan was read.** There were three changes: approve 85% instead of 99.6%, rank loans by chance of repayment instead of expected return, and lead with profit per $100. [The spec](docs/SPEC.md#changes-made-after-seeing-2014-results-before-any-2015-loan-was-read) gives the reasons. The 2014 figures therefore flatter the rule, and only 2015 tests it.
- **One 2015 figure had been seen.** Research turned up a published default rate of about 14.9%. It was not used for any choice. The rate in this data is also 14.9%.
- **The model, cutoffs and code were hashed and committed before the run**, in [`models/frozen.json`](models/frozen.json). The script refuses a second run.

## How it fits together

```mermaid
flowchart TD
    csv[LendingClub CSV] --> split[Split by issue year]
    split -->|2012 to 2014| sql[(PostgreSQL: clean tables)]
    split -->|2015, locked away| final[Single final test]
    sql --> train[Train on 2012-13: logistic regression and XGBoost]
    train --> tune[Tune, calibrate and set the cutoff on 2014]
    tune --> bundle[Frozen model file]
    bundle --> final
    bundle --> api[FastAPI: decision, expected profit, top reasons]
    api --> page[Streamlit demo page]
    sql --> drift[Drift check]
    final --> reports[Results, fairness table, Power BI data]
```

## Try it

Both parts are online, on free plans:

- The page: [credit-risk-analyzer-loan.streamlit.app](https://credit-risk-analyzer-loan.streamlit.app/), on Streamlit Community Cloud
- The API: [credit-risk-analyzer-seven.vercel.app](https://credit-risk-analyzer-seven.vercel.app/docs), on Vercel, with a filled-in request to try

You can also run both on your computer. They need the model file, which is in this repo. They do not need the dataset or a database.

### With Python 3.12

From the project folder, in Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r api/requirements.txt -r app/requirements.txt -c requirements.lock
.venv\Scripts\python.exe -m uvicorn api.main:app
```

Leave that running. Open a second window in the same folder:

```powershell
$env:API_URL = "http://127.0.0.1:8000"
.venv\Scripts\python.exe -m streamlit run app/main.py --server.address localhost
```

On Mac or Linux, use `python3.12 -m venv .venv` and `.venv/bin/python` instead, and `export API_URL=http://127.0.0.1:8000`. Without `API_URL`, the page uses the online API.

- The page: http://localhost:8501. Press an example button to see a decision.
- The API, with a filled-in request to try: http://localhost:8000/docs

### With Docker

```
docker compose up --build api app
```

The addresses are the same. Name `api` and `app` as shown. A bare `docker compose up` also tries to start the database, which needs a password.

### What the API returns

`POST /predict` with this body:

```json
{"loan_amnt": 12000, "annual_inc": 65000, "dti": 18.5, "fico": 692, "emp_length_yrs": 4,
 "home_ownership": "RENT", "purpose": "debt_consolidation", "inq_last_6mths": 1,
 "revol_util": 54.3, "credit_history_months": 162}
```

gives this answer (numbers rounded):

```json
{"default_probability": 0.134, "decision": "approve", "expected_profit": 1375.80,
 "top_reasons": [{"feature": "home_ownership", "value": "RENT", "effect": 0.099},
                 {"feature": "fico_mid", "value": 692.0, "effect": 0.060},
                 {"feature": "inq_last_6mths", "value": 1.0, "effect": 0.036}],
 "model_version": "2012-2013-v2"}
```

[docs/deploy-free.md](docs/deploy-free.md) explains how it is hosted for free. [docs/deploy-aws.md](docs/deploy-aws.md) is an untested guide to running the containers on a paid server instead.

## Key decisions

- **Split by time, not at random.** Train on 2012-13, choose on 2014, test on 2015. A random split would let the model learn from loans issued after the ones it is tested on.
- **Only 36-month loans.** They had time to finish before the file ends.
- **An allowlist of 11 inputs known when the loan was issued.** Everything else stays out, including LendingClub's grade and interest rate. Payment columns sit in a separate table.
- **Rank by the chance of repayment and approve about 85%.** The cutoff that maximised profit approved 99.6%, because it treats money as free.
- **Send doubtful loans to a person.** These are loans close to the cutoff and loans unlike the training data. In 2015 the rule approved 81.2%, sent 9.6% to review and rejected 9.1%.

[docs/decisions.md](docs/decisions.md) gives the reasons and the known weak points.

## Limitations

- **Approved loans only.** LendingClub had already accepted every loan here. How rejected applicants would have done is unknown.
- **US loans from 2012 to 2015.** Other countries and later years would need new data and a new test.
- **Profit is simulated.** It leaves out the lender's cost of borrowing money and of running the business.
- **An out-of-time test, not a simulation of real use.** Many of the training defaults were not known until 2015 or later, so no lender could have trained this model in January 2015.
- **Reasons are not causes.** They show what raised the score, based on patterns in past loans.

### Fairness

The data has no age, sex, race or other protected characteristic, so discrimination could not be tested. This table shows how the rule treats some groups in 2015. The last column asks: of the people who did repay, how many would have been approved?

| Group | Default rate | Approved | Approved, among those who repaid |
|---|---|---|---|
| Income under $30k | 21.6% | 42.6% | 45.7% |
| Income $120k and over | 10.7% | 96.9% | 97.5% |
| Renting | 17.7% | 71.6% | 74.6% |
| Owns outright | 15.8% | 79.6% | 81.9% |
| Owns with a mortgage | 12.1% | 90.6% | 91.9% |

- **People on low incomes who repay are often not approved.** Among people who repaid, the rule approved 45.7% of those earning under $30k and 97.5% of those earning $120k or more. The rest were rejected or sent to review.
- **State approval rates ran from 73.7% (Hawaii) to 87.4% (Washington, DC).** Among people who repaid, the range was 76.0% to 89.0%. States with under 300 loans are left out.
- **Income and home ownership are model inputs. State is not.** Any of them can stand in for a protected characteristic.

The full table is [`results/fairness_2015.csv`](results/fairness_2015.csv).

## Run the tests

The tests need every pinned package:

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.lock
.venv\Scripts\python.exe -m pytest --ignore=tests/test_data.py --ignore=tests/test_final_eval.py
.venv\Scripts\python.exe -m ruff check .
```

The two ignored files need PostgreSQL. Set up the database as below, then run `python -m pytest` for all of them. They create and delete their own test databases. The lock file was made on Windows. On Linux, install it the way [`.github/workflows/ci.yml`](.github/workflows/ci.yml) does.

That workflow runs the linter and all the tests, then builds both images and sends the API a request.

## Rebuild from the raw data

You need this only to retrain the model. Use a separate copy of the repo, because these steps overwrite files in `models/` and `results/`.

1. Install the pinned packages as above. You also need the `psql` program, which comes with PostgreSQL.
2. Download `accepted_2007_to_2018Q4.csv.gz` from the Kaggle dataset [All Lending Club loan data](https://www.kaggle.com/datasets/wordsforthewise/lending-club). Put it in `data/raw/`.
3. Create a file called `.env` in the project folder. Git ignores it. Choose your own password:

   ```
   PGHOST=localhost
   PGPORT=5434
   PGUSER=credit
   PGDATABASE=credit
   PGPASSWORD=choose-your-own
   ```

4. Start the database with `docker compose up -d db`. Or use your own PostgreSQL 17 and put its details in `.env`.
5. Run these in order:

   ```powershell
   .venv\Scripts\python.exe -m src.split_holdout   # locks 2015 and the raw file in data/holdout
   .venv\Scripts\python.exe -m src.build_db        # clean tables
   .venv\Scripts\python.exe -m src.train           # both models, logged in MLflow
   .venv\Scripts\python.exe -m src.evaluate        # accuracy on late 2014
   .venv\Scripts\python.exe -m src.decide          # cutoffs, profit tables, models/bundle.joblib
   .venv\Scripts\python.exe -m src.approval_rate   # how many loans to approve
   .venv\Scripts\python.exe -m src.explain         # which inputs matter most
   ```

The 2015 test is not part of a rebuild. `src.final_eval` stops if a 2015 result exists or a frozen file has changed. `src.drift` and `src.fairness` read the 2015 tables that the test creates, so in a new database they stop with an error.

## Repo map

| Path | What is in it |
|---|---|
| `sql/` | Load, clean, and [nine business questions](docs/sql_findings.md) |
| `src/` | Features, training, profit rule, final test, drift and fairness checks |
| `api/`, `app/` | The API and the demo page, each with a Dockerfile |
| `models/` | The frozen model file and its hashes |
| `results/` | Every figure quoted here, as CSV, JSON or charts |
| `dashboard/` | Summary data and a build guide for a Power BI page |
| `tests/` | The tests, which use invented loans |
| `docs/` | [Spec](docs/SPEC.md), [decisions](docs/decisions.md), [SQL findings](docs/sql_findings.md), [free hosting](docs/deploy-free.md), [AWS guide](docs/deploy-aws.md) |
