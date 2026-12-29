-- Step 3: nine questions about the 2012-2014 loans. Read-only: it only reads the tables built by 02_clean.sql.
--
--   psql -f sql/03_analysis.sql        (with the PG* variables from .env set)
--
-- Terms, all following docs/SPEC.md:
--   default rate      defaulted loans / all loans, in percent. The average of a 0/1 flag is exactly that.
--   credit loss       minus the total profit on defaulted loans: what defaults cost after payments and recoveries.
--   profit per $100   100 * total profit / total dollars funded. A ratio of sums, so large loans count for more.
--   Profit covers the whole life of a loan. It is not per year, and funding and servicing costs are not in it.
--
-- Small groups: any group under 500 loans is hidden, because at a 13% default rate the margin of error at
-- 500 loans is already about 3 points. Where hiding rows would break a total, grades F and G are merged instead.

SET default_transaction_read_only = on;
\pset pager off


\echo
\echo '1. How do loan volume and default rate change by issue quarter?'
-- ROLLUP adds the yearly and overall totals to the quarterly rows, marking each total with a null.
SELECT
    coalesce(extract(year FROM issue_d)::text, 'All')        AS issue_year,
    coalesce('Q' || extract(quarter FROM issue_d), 'total')  AS quarter,
    count(*)                                                 AS n,
    round(sum(funded_amnt) / 1e6, 1)                         AS funded_musd,
    sum(default_flag)                                        AS defaults,
    round(100 * avg(default_flag), 1)                        AS default_rate_pct
FROM loans_clean
JOIN loans_payments USING (id)
GROUP BY ROLLUP (extract(year FROM issue_d), extract(quarter FROM issue_d))
ORDER BY extract(year FROM issue_d), extract(quarter FROM issue_d);   -- nulls sort last, so totals close each year


\echo
\echo '2. Which loan purposes default most often, and which supply most of the defaults?'
WITH by_purpose AS (
    SELECT
        purpose,
        count(*)           AS n,
        sum(default_flag)  AS defaults,
        avg(default_flag)  AS default_rate
    FROM loans_clean
    GROUP BY purpose
),
with_shares AS (
    -- sum(...) OVER () is the total of all rows. It has to run before small groups are removed,
    -- or these would be shares of the wrong total.
    SELECT
        *,
        100.0 * n        / sum(n)        OVER ()  AS share_of_loans,
        100.0 * defaults / sum(defaults) OVER ()  AS share_of_defaults
    FROM by_purpose
)
SELECT
    purpose,
    n,
    defaults,
    round(100 * default_rate, 1)  AS default_rate_pct,
    round(share_of_loans, 1)      AS share_of_loans_pct,
    round(share_of_defaults, 1)   AS share_of_defaults_pct
FROM with_shares
WHERE n >= 500
ORDER BY default_rate DESC;


\echo
\echo '3. Does the default rate fall as income rises?'
-- Fixed bands, not NTILE. Incomes pile up on round numbers, and NTILE would put borrowers with the same
-- income into different groups. Fixed bands also mean the same thing every year and can go into a lending rule.
WITH banded AS (
    SELECT
        default_flag,
        CASE
            WHEN annual_inc <  40000 THEN '1: under 40k'
            WHEN annual_inc <  60000 THEN '2: 40k to 60k'
            WHEN annual_inc <  80000 THEN '3: 60k to 80k'
            WHEN annual_inc < 120000 THEN '4: 80k to 120k'
            ELSE                          '5: 120k and over'
        END AS income_band
    FROM loans_clean
)
SELECT
    income_band,
    count(*)                                            AS n,
    round(100.0 * count(*) / sum(count(*)) OVER (), 1)  AS share_of_loans_pct,
    sum(default_flag)                                   AS defaults,
    round(100 * avg(default_flag), 1)                   AS default_rate_pct
FROM banded
GROUP BY income_band
ORDER BY income_band;


\echo
\echo '4. What is the rolling 3-month default rate by issue month?'
WITH monthly AS (
    SELECT
        issue_d            AS issue_month,     -- issue_d is always the first of the month
        count(*)           AS n,
        sum(default_flag)  AS defaults
    FROM loans_clean
    GROUP BY issue_d
)
SELECT
    issue_month,
    n,
    round(100.0 * defaults / n, 1)             AS month_rate_pct,
    sum(n) OVER last_3_months                  AS n_3m,
    -- Add up defaults and loans first, then divide. Averaging three monthly rates would give
    -- a small month the same weight as a big one.
    CASE WHEN count(*) OVER last_3_months = 3  -- the first two months do not have a full window
         THEN round(100.0 * sum(defaults) OVER last_3_months / sum(n) OVER last_3_months, 1)
    END                                        AS rolling_3m_rate_pct
FROM monthly
-- RANGE counts calendar months. ROWS would silently reach further back if a month were missing.
WINDOW last_3_months AS (ORDER BY issue_month RANGE BETWEEN INTERVAL '2 months' PRECEDING AND CURRENT ROW)
ORDER BY issue_month;


\echo
\echo '5. Which segments (purpose by home ownership) lose the most to defaults, in total and per $100 funded?'
WITH segments AS (
    SELECT
        purpose,
        home_ownership,
        count(*)                                             AS n,
        avg(default_flag)                                    AS default_rate,
        sum(funded_amnt)                                     AS funded,
        -sum(actual_profit) FILTER (WHERE default_flag = 1)  AS credit_loss,
        sum(actual_profit)                                   AS profit
    FROM loans_clean
    JOIN loans_payments USING (id)
    GROUP BY purpose, home_ownership
    HAVING count(*) >= 500
),
ranked AS (
    SELECT
        *,
        rank() OVER (ORDER BY credit_loss DESC)           AS rank_total,
        rank() OVER (ORDER BY credit_loss / funded DESC)  AS rank_per_100
    FROM segments
)
SELECT
    purpose,
    home_ownership,
    n,
    round(100 * default_rate, 1)          AS default_rate_pct,
    round(credit_loss / 1e6, 1)           AS credit_loss_musd,
    rank_total,
    round(100 * credit_loss / funded, 2)  AS loss_per_100,
    rank_per_100,
    round(100 * profit / funded, 2)       AS profit_per_100     -- after adding the gains on repaid loans
FROM ranked
WHERE rank_total <= 5 OR rank_per_100 <= 5                      -- the top five on either measure
ORDER BY rank_total;


\echo
\echo '6. Do the higher rates on riskier grades pay for their higher defaults?'
WITH graded AS (
    SELECT
        CASE WHEN grade IN ('F', 'G') THEN 'F-G' ELSE grade END  AS grade_group,   -- G alone has only 218 loans
        issue_d,
        default_flag,
        int_rate,
        funded_amnt,
        actual_profit
    FROM loans_clean
    JOIN loans_payments  USING (id)
    JOIN loans_benchmark USING (id)
)
SELECT
    coalesce(grade_group, 'All')       AS grade,
    count(*)                           AS n,
    round(avg(int_rate), 1)            AS avg_rate_pct,
    round(100 * avg(default_flag), 1)  AS default_rate_pct,
    -- Both parts are divided by ALL the dollars funded in the grade, so gain - loss = profit.
    round( 100 * sum(actual_profit) FILTER (WHERE default_flag = 0) / sum(funded_amnt), 2)  AS gain_per_100,
    round(-100 * sum(actual_profit) FILTER (WHERE default_flag = 1) / sum(funded_amnt), 2)  AS loss_per_100,
    round( 100 * sum(actual_profit) / sum(funded_amnt), 2)                                  AS profit_per_100,
    -- The same figure for earlier and later loans, to see whether the answer holds over time.
    count(*) FILTER (WHERE issue_d >= '2014-01-01')                                         AS n_2014,
    round(100 * sum(actual_profit) FILTER (WHERE issue_d < '2014-01-01')
              / sum(funded_amnt)   FILTER (WHERE issue_d < '2014-01-01'), 2)                AS profit_2012_13,
    round(100 * sum(actual_profit) FILTER (WHERE issue_d >= '2014-01-01')
              / sum(funded_amnt)   FILTER (WHERE issue_d >= '2014-01-01'), 2)               AS profit_2014
FROM graded
GROUP BY ROLLUP (grade_group)
ORDER BY grade_group;                                           -- the 'All' row is null here, so it sorts last


\echo
\echo '7. Why did the return on repaid loans fall: a different grade mix, or lower returns within each grade?'
-- The overall return is each grade's return weighted by its share of the dollars funded.
-- So the change from 2012-13 to late 2014 splits exactly in two, holding the other factor at its average:
--   mix effect    = change in the grade's share  * its average return
--   within effect = change in the grade's return * its average share
WITH sums AS (
    SELECT
        -- F-G has only 334 repaid loans in Sep-Dec 2014. It stays in so that the effects add up to the total.
        CASE WHEN grade IN ('F', 'G') THEN 'F-G' ELSE grade END            AS grade_group,
        count(*)                       FILTER (WHERE block = 'train')      AS n_old,
        count(*)                       FILTER (WHERE block = 'val_c')      AS n_new,
        sum(funded_amnt)               FILTER (WHERE block = 'train')      AS funded_old,
        sum(funded_amnt)               FILTER (WHERE block = 'val_a')      AS funded_a,
        sum(funded_amnt)               FILTER (WHERE block = 'val_b')      AS funded_b,
        sum(funded_amnt)               FILTER (WHERE block = 'val_c')      AS funded_new,
        sum(actual_profit)             FILTER (WHERE block = 'train')      AS profit_old,
        sum(actual_profit)             FILTER (WHERE block = 'val_a')      AS profit_a,
        sum(actual_profit)             FILTER (WHERE block = 'val_b')      AS profit_b,
        sum(actual_profit)             FILTER (WHERE block = 'val_c')      AS profit_new,
        sum(int_rate * funded_amnt)    FILTER (WHERE block = 'train')      AS rate_x_funded_old,
        sum(int_rate * funded_amnt)    FILTER (WHERE block = 'val_c')      AS rate_x_funded_new
    FROM loans_clean
    JOIN loans_payments  USING (id)
    JOIN loans_benchmark USING (id)
    WHERE default_flag = 0                                                 -- repaid loans only
    GROUP BY 1
),
shares AS (
    SELECT
        *,
        100 * funded_old / sum(funded_old) OVER ()  AS share_old,
        100 * funded_new / sum(funded_new) OVER ()  AS share_new,
        profit_old / funded_old                     AS return_old,
        profit_new / funded_new                     AS return_new
    FROM sums
)
SELECT
    coalesce(grade_group, 'All')                                           AS grade,
    sum(n_old)                                                             AS n_2012_13,
    sum(n_new)                                                             AS n_sep_dec14,
    -- return on repaid loans, in dollars per $100 funded
    round(100 * sum(profit_old) / sum(funded_old), 1)                      AS ret_2012_13,
    round(100 * sum(profit_a)   / sum(funded_a),   1)                      AS ret_jan_apr14,
    round(100 * sum(profit_b)   / sum(funded_b),   1)                      AS ret_may_aug14,
    round(100 * sum(profit_new) / sum(funded_new), 1)                      AS ret_sep_dec14,
    -- interest rate charged, weighted by dollars like the return
    round(sum(rate_x_funded_old) / sum(funded_old), 1)                     AS rate_2012_13,
    round(sum(rate_x_funded_new) / sum(funded_new), 1)                     AS rate_sep_dec14,
    round(sum(share_old), 1)                                               AS share_2012_13,
    round(sum(share_new), 1)                                               AS share_sep_dec14,
    -- in points of return. For the mix effect only the 'All' row has a meaning: shares must add up to
    -- 100, so one grade's gain in share is always another grade's loss.
    round(sum((share_new - share_old) * (return_new + return_old) / 2), 2)  AS mix_effect,
    round(sum((return_new - return_old) * (share_new + share_old) / 2), 2)  AS within_effect
FROM shares
GROUP BY ROLLUP (grade_group)
ORDER BY grade_group;


\echo
\echo '8. How do FICO score and debt-to-income ratio combine, in default rate and in profit?'
WITH banded AS (
    SELECT
        CASE
            WHEN fico_mid < 680 THEN '1: under 680'
            WHEN fico_mid < 700 THEN '2: 680 to 699'
            WHEN fico_mid < 740 THEN '3: 700 to 739'
            ELSE                     '4: 740 and over'
        END AS fico_band,
        CASE
            WHEN dti < 10 THEN '1: under 10'
            WHEN dti < 20 THEN '2: 10 to 20'
            WHEN dti < 30 THEN '3: 20 to 30'
            ELSE               '4: 30 and over'
        END AS dti_band,
        default_flag,
        funded_amnt,
        actual_profit
    FROM loans_clean
    JOIN loans_payments USING (id)
    WHERE dti IS NOT NULL                      -- an unknown ratio would otherwise fall into the ELSE band
)
SELECT
    fico_band,
    dti_band,
    count(*)                                               AS n,
    round(100 * avg(default_flag), 1)                      AS default_rate_pct,
    round(100 * sum(actual_profit) / sum(funded_amnt), 2)  AS profit_per_100
FROM banded
GROUP BY fico_band, dti_band
HAVING count(*) >= 500
ORDER BY fico_band, dti_band;


\echo
\echo '9. If the riskiest loans had been turned away, how much of the losses, and of the profit, would have gone?'
-- "Riskiest" is LendingClub's own sub-grade, G5 down to A1. It is set before the loan is issued.
WITH by_sub_grade AS (
    -- One row per sub-grade first, so loans with the same sub-grade are always added together.
    SELECT
        sub_grade,
        count(*)                                                       AS n,
        sum(default_flag)                                              AS defaults,
        coalesce(-sum(actual_profit) FILTER (WHERE default_flag = 1), 0)  AS credit_loss,  -- 0 if none defaulted
        sum(actual_profit)                                             AS profit
    FROM loans_benchmark
    JOIN loans_clean    USING (id)
    JOIN loans_payments USING (id)
    GROUP BY sub_grade
),
running AS (
    SELECT
        sub_grade,
        sum(n) OVER riskiest_first                                             AS cum_n,
        100.0 * sum(n)           OVER riskiest_first / sum(n)           OVER ()  AS cum_loans,
        100.0 * sum(defaults)    OVER riskiest_first / sum(defaults)    OVER ()  AS cum_defaults,
        100.0 * sum(credit_loss) OVER riskiest_first / sum(credit_loss) OVER ()  AS cum_loss,
        100.0 * sum(profit)      OVER riskiest_first / sum(profit)      OVER ()  AS cum_profit
    FROM by_sub_grade
    -- From the riskiest sub-grade down to this one.
    WINDOW riskiest_first AS (ORDER BY sub_grade DESC ROWS UNBOUNDED PRECEDING)
)
SELECT
    sub_grade               AS down_to,
    cum_n                   AS n,
    round(cum_loans, 1)     AS cum_loans_pct,
    round(cum_defaults, 1)  AS cum_defaults_pct,
    round(cum_loss, 1)      AS cum_credit_loss_pct,
    round(cum_profit, 1)    AS cum_profit_pct
FROM running
WHERE cum_n >= 500
ORDER BY sub_grade DESC;
