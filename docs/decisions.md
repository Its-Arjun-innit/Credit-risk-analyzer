# Decision notes

Short reasons for the choices an interviewer is likely to push on. Every number comes from the 2012-2014 data.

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

## Known weak points

- Repaid loans earned 17.3% of funded dollars in training but 14.8% in 2014-C, so expected profit will run high on later loans.
- Very few loans may have a negative expected return, so the profit-maximising cutoff may approve almost everyone. That is why the headline comparison is fixed at a 70% approval rate.
- About 0.4% of 2014 loans may belong to a borrower who is also in training. `member_id` is blank, so this cannot be confirmed.
- Research for this project showed one published 2015 figure, a default rate of about 14.9%. It was not used for any choice.
