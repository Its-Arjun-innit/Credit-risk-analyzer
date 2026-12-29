# Decision notes

Short reasons for the choices an interviewer is likely to push on. Numbers come from the 2012-2014 data unless a line says 2015.

## Data and SQL (`sql/02_clean.sql`)

- **36-month loans only.** The file ends in early 2019, so 2012-2014 loans had time to finish. All 306,462 did: none were dropped as unresolved.
- **An allowlist of 11 features, not a list of banned columns.** A banned list fails silently when you miss one. `installment` is an example: with amount and term it gives back the interest rate.
- **Four tables.** `loans_clean` is what was known at issue. `loans_payments` is what happened later. `loans_benchmark` is LendingClub's own opinion. Keeping them apart makes a leak a visible join, not an accident.
- **`fico_range_*`, never `last_fico_*`.** The second is updated after issue. On the training years it ranks defaults with an AUC of 0.886, against 0.596 for the score at application. That gap is what a leak looks like.
- **Profit = `total_pymnt - funded_amnt - collection_recovery_fee`.** `total_pymnt` equals principal + interest + late fees + recoveries on every loan, to within a cent. Without recoveries, 33,994 loans no longer add up.
- **`funded_amnt`, not `loan_amnt`, for profit.** They differ on 23 loans. Profit depends on the money actually lent.
- **Strict casts.** A bad value stops the build instead of quietly becoming null.
- **Late-starting bureau columns left out.** They are blank for early 2012 because of the calendar, so a model would learn the date from them.

## Date split

- **Split by time, not at random.** A random split lets the model learn from loans issued after the ones it is tested on.
- **2014 cut into three.** Tuning, calibration and the cutoff each get loans that the earlier steps have not seen.

| Block | Loans | Default rate |
|---|---|---|
| Train, 2012-2013 | 143,892 | 12.7% |
| 2014-A, Jan-Apr | 47,339 | 13.0% |
| 2014-B, May-Aug | 57,840 | 13.6% |
| 2014-C, Sep-Dec | 57,391 | 14.5% |

- **An out-of-time test, not a simulation of real use.** 36% of training defaults had their last payment in 2015 or later, so no lender could have trained this model in January 2015.

## Decision rule

- **Loans are ranked by the chance of repayment.** The first version ranked by expected return, which is built from five bands and dips for very safe loans. That sent 2,493 of the safest 2014-C loans to manual review, and a better FICO score could turn an approval into a review. A review of the 2014 results caught it before any 2015 loan was read.
- **85% approval is a judgement.** The profit-maximising cutoff approved 99.6%, because it treats money as free. Loans earn the least at the risky end in every 2014 block. With a 5% yearly funding cost, the best share was 99.6%, 95.2% and 86.3% in the three blocks.
- **Profit per $100 lent leads the comparison.** At a fixed number of loans, total profit rewards picking large ones.
- **The headline is fixed at 70% approval.** It was chosen before 2015, so the cutoff could not be tuned to flatter the model.
- **Loans unlike the training data go to a person,** whatever the score: FICO under 660, `dti` over 40, or a blank `dti`, inquiries, card usage or income. So a risky applicant with FICO 659 goes to a person, while the same applicant at 660 is rejected. This is deliberate: the model has no data below 660, so it should not decide there.
- **`dti` and inquiries are required by the API.** No training loan lacked them, and blanking inquiries alone changed 41% of decisions.

## The single 2015 run

- Model, cutoffs and code were hashed in `models/frozen.json` and committed before the run. The script refuses a second run or a changed file.
- **What held up:** ROC-AUC 0.658 on 283,026 loans, the same as on 2014-C. At 70% approval XGBoost earned $7.11 per $100, against $6.94 for LendingClub's grade and $6.35 for random approval. It beat grade in all 12 months.
- **What didn't:** the grade alone ranks defaults better (ROC-AUC 0.668). XGBoost's lead over logistic regression is small ($0.06 per $100), and its lead in total dollars is not clear. At the app's own cutoff, its lead over grade per $100 is not clear either.
- **Expected return ran far too high:** 10.4% predicted, 6.4% actual. Use it to compare loans, not to forecast money.
- **PSI missed it.** No input moved past 0.1 in any quarter, while returns fell from 10.3% in early 2014 to 5.8% in late 2015. PSI watches inputs, so outcomes need their own check.

## Two questions asked after the 2015 run

- **Is the grade a fair rival? The 35 sub-grades are a tougher one.** The final run used the 7 letters. Checked afterwards, sub-grade ranks 2015 defaults better than XGBoost on both measures (ROC-AUC 0.679 against 0.658, PR-AUC 0.251 against 0.237). XGBoost still earned $0.13 more per $100 at 70% approval (0.05 to 0.21). Nothing was changed because of it (`src/subgrade.py`).
- **How can a worse ranking earn more?** LendingClub already used the grade to set the interest rate, so a riskier grade also pays more. Profit comes from finding loans that are safer than their rate suggests. In 2015, XGBoost's picks defaulted less and earned more than the loans it passed over in all seven grades. For grade C that was $7.37 against $4.70 per $100.

## Known weak points

- Repaid loans earned 17.3% of funded dollars in training but 14.8% in 2014-C, so expected profit will run high on later loans.
- About 0.4% of 2014 loans may belong to a borrower who is also in training. `member_id` is blank, so this cannot be confirmed.
- Research for this project showed one published 2015 figure, a default rate of about 14.9%. It was not used for any choice.
