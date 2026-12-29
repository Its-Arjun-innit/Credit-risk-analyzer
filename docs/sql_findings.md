# SQL findings, 2012-2014 loans

Answers to the nine questions in `sql/03_analysis.sql`, on 306,462 finished 36-month loans. The tables are cut down from its output; run the file for the full versions.

**Reading the numbers**

- *Credit loss* is what defaulted loans lost after payments, recoveries and collection fees.
- *Profit per $100* is total profit divided by total dollars funded, over the whole life of the loans. It is not a yearly return, and leaves out the lender's own funding and servicing costs.
- *Margins (±)* are 95% intervals from a separate pandas check, not from the SQL file. They treat loans as independent.
- These are patterns among loans LendingClub approved. They do not show that a characteristic causes default, and they say nothing about applicants who were turned down.

## 1. Volume and default rate by quarter

Lending grew from 6,498 loans in the first quarter of 2012 to 50,020 in the last quarter of 2014. The default rate fell to 11.9% at the end of 2013, then rose through 2014 to 14.5%.

| Period | Loans | Funded ($M) | Default rate |
|---|---|---|---|
| 2012 | 43,470 | 507.7 | 13.6% |
| 2013 | 100,422 | 1,272.1 | 12.3% |
| 2014 | 162,570 | 2,046.0 | 13.7% |
| 2013 Q4 | 31,980 | 411.5 | 11.9% |
| 2014 Q4 | 50,020 | 621.9 | 14.5% |

## 2. Default rate by purpose

Small business loans default most often (22.2%) but supply only 2.0% of defaults. Debt consolidation defaults at close to the average rate, yet supplies 59.9% of defaults because it is 57.7% of loans.

| Purpose | Loans | Default rate | Share of loans | Share of defaults |
|---|---|---|---|---|
| small_business | 3,740 | 22.2% | 1.2% | 2.0% |
| moving | 2,078 | 18.7% | 0.7% | 1.0% |
| medical | 3,236 | 16.7% | 1.1% | 1.3% |
| debt_consolidation | 176,697 | 13.8% | 57.7% | 59.9% |
| credit_card | 75,344 | 11.2% | 24.6% | 20.8% |

Caveat: the borrower states the purpose. Renewable energy is hidden because it has under 500 loans.

## 3. Default rate by income

Yes, it falls at every step: 18.5% under $40k, 8.7% at $120k and over.

| Income | Loans | Share of loans | Default rate |
|---|---|---|---|
| Under $40k | 58,663 | 19.1% | 18.5% |
| $40k to $60k | 86,511 | 28.2% | 14.6% |
| $60k to $80k | 66,804 | 21.8% | 12.3% |
| $80k to $120k | 62,398 | 20.4% | 9.8% |
| $120k and over | 32,086 | 10.5% | 8.7% |

The bands are fixed amounts, not equal-sized groups (NTILE). Incomes pile up on round numbers, and NTILE would split people with the same income across groups.

Caveat: income is self-reported.

## 4. Rolling 3-month default rate

The rolling rate peaked at 15.1% in July 2012, fell to 11.9% in December 2013, and was back to 14.5% by December 2014.

| Three months ending | Loans in window | Rolling default rate |
|---|---|---|
| Jul 2012 | 9,570 | 15.1% |
| Dec 2012 | 15,181 | 12.8% |
| Dec 2013 | 31,980 | 11.9% |
| Jun 2014 | 37,881 | 13.5% |
| Nov 2014 | 50,517 | 14.6% |
| Dec 2014 | 50,020 | 14.5% |

This is total defaults over total loans in the window. Months differ a lot in size (26,573 loans in October 2014, 6,874 in December), so averaging monthly rates would give small months too much weight.

Caveat: months are when the loan was issued, not when it defaulted.

## 5. Segments that lose the most

In total, renters consolidating debt lose the most: $52.4M. Per $100 funded, small business loans to renters lose the most: $9.95. The top five on each measure do not overlap.

| Purpose, home | Loans | Credit loss ($M) | Loss per $100 | Profit per $100 |
|---|---|---|---|---|
| debt_consolidation, RENT | 77,821 | 52.4 | 5.80 | 8.84 |
| debt_consolidation, MORTGAGE | 83,298 | 47.9 | 3.96 | 10.16 |
| credit_card, RENT | 33,480 | 17.5 | 4.52 | 9.50 |
| small_business, RENT | 1,714 | 2.2 | 9.95 | 6.72 |
| moving, RENT | 1,641 | 0.9 | 9.29 | 7.44 |
| small_business, MORTGAGE | 1,687 | 2.4 | 9.15 | 6.84 |

Caveat: every segment shown still made money once the gains on repaid loans are added. The total ranking mostly reflects size.

## 6. Do higher rates pay for higher defaults?

Over the three years, yes from A to B, and then it levels off: B, C and D all made between $10.19 and $10.51 per $100. The answer changed over time. In 2012-13 grade E made the most ($13.23); in 2014 grade B did ($9.60), and E made about as little as A.

| Grade | Loans | Average rate | Default rate | Gain on repaid | Credit loss | Profit | Profit 2012-13 | Profit 2014 |
|---|---|---|---|---|---|---|---|---|
| A | 63,143 | 7.5% | 5.5% | 9.61 | 1.91 | 7.69 | 7.88 | 7.56 |
| B | 110,578 | 11.6% | 10.7% | 13.87 | 3.68 | 10.19 | 10.76 | 9.60 |
| C | 78,637 | 14.6% | 16.6% | 16.31 | 5.81 | 10.51 | 12.05 | 9.29 |
| D | 40,103 | 17.8% | 21.4% | 18.48 | 8.05 | 10.43 | 12.30 | 8.66 |
| E | 11,092 | 20.7% | 25.6% | 19.90 | 10.06 | 9.84 | 13.23 | 7.68 |
| F-G | 2,909 | 24.2% | 28.8% | 22.18 | 12.35 | 9.83 | 12.48 | 8.70 |

Money columns are dollars per $100 funded.

Caveat: the 2014 margins are ±0.17 for B, ±0.49 for D, ±1.00 for E and ±2.20 for F-G. B's lead over D is clear, but the F-G figure is too uncertain to rank. Grade G has only 218 loans, so it is merged with F.

## 7. Why the return on repaid loans fell

It fell from 17.3% of funded dollars in 2012-13 to 14.8% in September to December 2014. Almost all of that is lower returns within each grade (-2.18 points). The change in grade mix explains only -0.28.

| Grade | Return 2012-13 | Jan-Apr 2014 | May-Aug 2014 | Sep-Dec 2014 | Rate charged 2012-13 | Rate charged Sep-Dec 2014 | Within-grade effect |
|---|---|---|---|---|---|---|---|
| A | 10.5 | 10.5 | 9.7 | 9.6 | 7.7 | 7.2 | -0.23 |
| B | 16.2 | 15.7 | 14.5 | 14.1 | 11.9 | 10.7 | -0.71 |
| C | 20.7 | 19.6 | 18.4 | 17.8 | 15.3 | 13.7 | -0.69 |
| D | 25.3 | 23.7 | 22.0 | 21.5 | 18.5 | 16.6 | -0.43 |
| E | 29.1 | 27.5 | 26.0 | 24.8 | 21.3 | 19.7 | -0.12 |
| F-G | 32.4 | 33.3 | 32.3 | 31.0 | 23.9 | 24.4 | -0.01 |
| All | 17.3 | 16.6 | 15.6 | 14.8 | 12.7 | 11.3 | -2.18 |

Repaid loans: 125,611 in 2012-13 and 49,080 in September to December 2014, of which F-G has 560 and 334.

The fall goes with lower prices. Grades A to E were all charged less in late 2014 than in 2012-13. In the pandas check, the interest these repaid loans were due to pay over the full term fell by about as much as the return did: from $20.90 to $18.56 per $100.

Caveat: the split is arithmetic, not proof of cause. Using the 35 sub-grades instead of grades gives nearly the same answer (-2.19 within, -0.26 mix).

## 8. FICO score by debt-to-income ratio

Default rates range from 5.0% (740 and over, ratio 10 to 20) to 23.1% (under 680, ratio 30 and over). Profit does not follow: the 740-and-over group has the lowest default rates but, at ratios under 30, also the lowest profit.

Default rate:

| FICO | DTI under 10 | 10 to 20 | 20 to 30 | 30 and over |
|---|---|---|---|---|
| Under 680 | 13.1% | 16.1% | 20.5% | 23.1% |
| 680 to 699 | 11.3% | 12.9% | 16.3% | 18.9% |
| 700 to 739 | 8.6% | 8.9% | 11.4% | 14.4% |
| 740 and over | 5.2% | 5.0% | 6.8% | 8.5% |

Profit per $100 funded:

| FICO | DTI under 10 | 10 to 20 | 20 to 30 | 30 and over |
|---|---|---|---|---|
| Under 680 | 11.52 | 10.37 | 8.67 | 8.32 |
| 680 to 699 | 10.81 | 10.55 | 9.33 | 9.51 |
| 700 to 739 | 9.62 | 9.84 | 9.39 | 9.76 |
| 740 and over | 7.44 | 7.93 | 7.88 | 9.83 |

Loans:

| FICO | DTI under 10 | 10 to 20 | 20 to 30 | 30 and over |
|---|---|---|---|---|
| Under 680 | 21,661 | 47,048 | 31,194 | 6,586 |
| 680 to 699 | 15,332 | 38,650 | 27,307 | 5,760 |
| 700 to 739 | 15,442 | 38,031 | 25,989 | 5,231 |
| 740 and over | 8,936 | 12,236 | 6,127 | 932 |

Caveat: the 9.83 in the last cell rests on 932 loans (±1.09).

## 9. Share of losses from the riskiest loans

Ranked by LendingClub's sub-grade, which is set before issue, the riskiest 17.7% of loans carry 30.2% of credit losses. They also carry 17.0% of all profit.

| Riskiest loans, down to | Loans | Share of loans | Share of defaults | Share of credit losses | Share of profit |
|---|---|---|---|---|---|
| E1 | 14,001 | 4.6% | 9.1% | 9.1% | 4.1% |
| D1 | 54,104 | 17.7% | 30.2% | 30.2% | 17.0% |
| C3 | 95,078 | 31.0% | 48.5% | 48.0% | 30.7% |
| C1 | 132,741 | 43.3% | 62.4% | 61.4% | 43.7% |
| B1 | 243,319 | 79.4% | 91.5% | 90.3% | 81.6% |

Caveat: the profit shown as lost assumes the money would have sat idle. A lender who could put it into better loans would lose less.

## What matters most for the lending decision

1. **Fewer defaults is not the same as more profit.** Turning away grades D to G would have avoided 30.2% of credit losses but given up 17.0% of profit. The safest grade, A, made the least per $100 over the three years. The decision needs a profit rule, not a default-rate limit.
2. **The reward for taking risk shrank.** In 2012-13 profit rose from $7.88 per $100 in grade A to $13.23 in grade E. In 2014, B was the best grade at $9.60, D made $8.66 and E made $7.68. A cutoff learned on 2012-13 loans may be too generous to risky ones.
3. **Returns on repaid loans fell inside each grade, alongside lower interest rates.** Of the fall from 17.3% to 14.8%, -2.18 points are within grade and -0.28 are mix. Profit estimates built on 2012-13 gains will run high on later loans, even if the default predictions are right.
