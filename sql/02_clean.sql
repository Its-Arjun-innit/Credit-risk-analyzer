-- Step 2: turn raw_loans (all text) into the four tables the project uses.
-- Safe to rerun: every table is dropped and rebuilt from raw_loans.
--
--   loans_clean      what was known when the loan was issued, plus the target. Models read this.
--   loans_payments   what happened afterwards. Used for profit, never as a model input.
--   loans_benchmark  LendingClub's own grade and price. Used for comparison, never as a model input.
--   loans_dropped    36-month loans with no final outcome, counted so that nothing vanishes quietly.
--
-- Casts are strict on purpose. A value that is not a number stops the build instead of becoming null.
--
-- The normal build covers 2012 to 2014. Only the final test (src/final_eval.py) passes other values for these
-- psql variables, and it builds in a schema of its own, so 2015 uses this same code but never these tables:
--   first_day, last_day     the issue dates to keep
--   unresolved_as_default   if set, loans with no final outcome count as defaults instead of being dropped

\if :{?first_day} \else \set first_day '2012-01-01' \endif
\if :{?last_day}  \else \set last_day  '2014-12-31' \endif

-- 2015 is the held-out test year. If the unsplit file is loaded by mistake, stop here.
-- Both SQL files run in one transaction, so stopping leaves the previous tables untouched.
SELECT EXISTS (SELECT 1 FROM raw_loans WHERE right(trim(issue_d), 4) > left(:'last_day', 4)) AS too_late \gset
\if :too_late
DO $$ BEGIN
    RAISE EXCEPTION 'the CSV has loans issued in 2015 or later: run src.split_holdout first';
END $$;
\endif

\if :{?unresolved_as_default}
UPDATE raw_loans SET loan_status = 'Default'
WHERE loan_status IS NULL OR loan_status NOT IN ('Fully Paid', 'Charged Off', 'Default');
\endif

DROP TABLE IF EXISTS loans_dropped, loans_benchmark, loans_payments, loans_clean;


-- ---------------------------------------------------------------- loans_clean

CREATE TABLE loans_clean (
    id                     bigint PRIMARY KEY,   -- a duplicated loan stops the build
    issue_d                date NOT NULL,
    block                  text NOT NULL,
    default_flag           smallint NOT NULL CHECK (default_flag IN (0, 1)),

    -- the 11 features; null means "unknown" and is left for the model pipeline to handle
    loan_amnt              double precision,
    annual_inc             double precision,
    dti                    double precision,
    fico_mid               double precision,
    emp_length_yrs         smallint,
    home_ownership         text,
    purpose                text,
    inq_last_6mths         double precision,
    revol_util             double precision,
    credit_history_months  integer CHECK (credit_history_months BETWEEN 0 AND 1200),  -- catches misread years
    loan_to_income         double precision,

    -- The date split, enforced by the database. No 2015 date is before last_day in a normal build, so none can
    -- get in. In the 2015 build it is the other way round: only 2015 fits.
    CONSTRAINT issued_in_period CHECK (issue_d BETWEEN :'first_day' AND :'last_day'),
    CONSTRAINT block_matches_date CHECK (
           (block = 'train' AND issue_d BETWEEN '2012-01-01' AND '2013-12-31')
        OR (block = 'val_a' AND issue_d BETWEEN '2014-01-01' AND '2014-04-30')
        OR (block = 'val_b' AND issue_d BETWEEN '2014-05-01' AND '2014-08-31')
        OR (block = 'val_c' AND issue_d BETWEEN '2014-09-01' AND '2014-12-31')
        OR (block = 'test'  AND issue_d BETWEEN '2015-01-01' AND '2015-12-31')
    )
);

WITH finished_loans AS (
    -- Which loans count: real loans (numeric id), 36-month term, issued in the period, outcome known.
    SELECT
        *,
        to_date(issue_d, 'Mon-YYYY') AS issue_date               -- 'Dec-2014' becomes 2014-12-01
    FROM raw_loans
    WHERE id ~ '^[0-9]+$'                                        -- the file has summary lines mixed in
      AND trim(term) = '36 months'                               -- the raw value has a leading space
      AND to_date(issue_d, 'Mon-YYYY') BETWEEN :'first_day' AND :'last_day'
      AND loan_status IN ('Fully Paid', 'Charged Off', 'Default')
),

typed AS (
    -- Text to proper types, one column at a time. No business logic beyond "what does this text mean".
    SELECT
        id::bigint                                 AS id,
        issue_date,
        to_date(earliest_cr_line, 'Mon-YYYY')      AS first_credit_date,
        CASE loan_status
            WHEN 'Fully Paid'  THEN 0
            WHEN 'Charged Off' THEN 1
            WHEN 'Default'     THEN 1
        END                                        AS default_flag,

        loan_amnt::double precision                AS loan_amnt,
        annual_inc::double precision               AS annual_inc,
        dti::double precision                      AS dti,
        -- The score at application. last_fico_* is updated after issue, so using it would leak the outcome.
        fico_range_low::double precision           AS fico_low,
        fico_range_high::double precision          AS fico_high,
        inq_last_6mths::double precision           AS inq_last_6mths,
        -- Some versions of the file write 45.2%, others 45.2.
        replace(revol_util, '%', '')::double precision AS revol_util,

        CASE
            WHEN emp_length IS NULL OR emp_length = 'n/a' THEN NULL
            WHEN emp_length = '< 1 year'  THEN 0
            WHEN emp_length = '10+ years' THEN 10
            ELSE split_part(emp_length, ' ', 1)::smallint        -- '3 years' becomes 3
        END                                        AS emp_length_yrs,

        upper(home_ownership)                      AS home_ownership,
        purpose
    FROM finished_loans
)

INSERT INTO loans_clean
SELECT
    id,
    issue_date,

    -- Split by time, not at random: the model is always judged on loans issued after those it learned from.
    CASE
        WHEN issue_date <= '2013-12-31' THEN 'train'
        WHEN issue_date <= '2014-04-30' THEN 'val_a'
        WHEN issue_date <= '2014-08-31' THEN 'val_b'
        WHEN issue_date <= '2014-12-31' THEN 'val_c'
        ELSE 'test'
    END,

    default_flag,
    loan_amnt,
    annual_inc,
    CASE WHEN dti < 0 OR dti = 999 THEN NULL ELSE dti END,       -- placeholders for "unknown", not real ratios
    (fico_low + fico_high) / 2,                                  -- the file gives a 4-point range
    emp_length_yrs,
    CASE WHEN home_ownership IN ('ANY', 'NONE', 'OTHER') THEN 'OTHER' ELSE home_ownership END,  -- too rare alone
    purpose,
    inq_last_6mths,
    revol_util,

    -- Both dates are the first of a month, so year and month differences give exact whole months.
    (extract(year  FROM issue_date) - extract(year  FROM first_credit_date)) * 12
  + (extract(month FROM issue_date) - extract(month FROM first_credit_date)),

    loan_amnt / nullif(annual_inc, 0)                            -- income 0 gives null, not a division error
FROM typed;


-- ------------------------------------------------------------- loans_payments

-- Joining to loans_clean, rather than repeating its filters, guarantees the same set of loans.
-- numeric, not floating point, because these are dollar amounts that get summed.
CREATE TABLE loans_payments (
    id                       bigint PRIMARY KEY REFERENCES loans_clean,
    funded_amnt              numeric NOT NULL,
    total_pymnt              numeric NOT NULL,
    total_rec_prncp          numeric,
    total_rec_int            numeric,
    total_rec_late_fee       numeric,
    recoveries               numeric,
    collection_recovery_fee  numeric NOT NULL,
    actual_profit            numeric NOT NULL    -- a loan with unknown profit would silently leave every total
);

INSERT INTO loans_payments
SELECT
    c.id,
    r.funded_amnt::numeric,
    r.total_pymnt::numeric,
    r.total_rec_prncp::numeric,
    r.total_rec_int::numeric,
    r.total_rec_late_fee::numeric,
    r.recoveries::numeric,
    r.collection_recovery_fee::numeric,
    -- Money in, minus money lent, minus the collector's fee.
    -- total_pymnt already contains recoveries, so adding them again would count them twice.
    -- The gate report in src/build_db.py tests that claim on the data.
    r.total_pymnt::numeric - r.funded_amnt::numeric - r.collection_recovery_fee::numeric
FROM loans_clean c
JOIN raw_loans r ON r.id = c.id::text;


-- ------------------------------------------------------------ loans_benchmark

-- Kept apart from the features: grade and int_rate are LendingClub's own risk opinion,
-- so a model that saw them would be copying the benchmark it is compared with.
CREATE TABLE loans_benchmark (
    id           bigint PRIMARY KEY REFERENCES loans_clean,
    grade        text,
    sub_grade    text,
    int_rate     numeric,
    installment  numeric,
    addr_state   text
);

INSERT INTO loans_benchmark
SELECT
    c.id,
    r.grade,
    r.sub_grade,
    replace(r.int_rate, '%', '')::numeric,
    r.installment::numeric,
    r.addr_state
FROM loans_clean c
JOIN raw_loans r ON r.id = c.id::text;


-- -------------------------------------------------------------- loans_dropped

-- The same population as loans_clean, but with any other status (Current, Late, blank and so on).
-- A blank status is given a name first, because NOT IN silently skips nulls.
CREATE TABLE loans_dropped AS
WITH eligible AS (
    SELECT
        to_date(issue_d, 'Mon-YYYY')     AS issue_month,
        coalesce(loan_status, '(blank)') AS loan_status
    FROM raw_loans
    WHERE id ~ '^[0-9]+$'
      AND trim(term) = '36 months'
      AND to_date(issue_d, 'Mon-YYYY') BETWEEN :'first_day' AND :'last_day'
)
SELECT issue_month, loan_status, count(*) AS n
FROM eligible
WHERE loan_status NOT IN ('Fully Paid', 'Charged Off', 'Default')
GROUP BY issue_month, loan_status;
