-- Step 1: copy the CSV into raw_loans exactly as it is, every column as text.
-- Text never fails to load, so all type decisions sit in one place: 02_clean.sql.
--
-- Run through `python -m src.build_db`, which passes two psql variables:
--   columns   the quoted column list, taken from the CSV header
--   csv       path of the CSV

DROP TABLE IF EXISTS raw_loans;
CREATE TABLE raw_loans (:columns);

-- \copy does not expand variables, so the command is built first and then run.
-- HEADER MATCH stops the load if the file's columns differ from the table's in name or order.
\set load_csv '\\copy raw_loans FROM ' :'csv' ' WITH (FORMAT csv, HEADER MATCH)'
:load_csv

-- 2015 is the held-out test year. If the unsplit file is loaded by mistake, stop here.
-- Both SQL files run in one transaction, so stopping leaves the previous tables untouched.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM raw_loans WHERE right(trim(issue_d), 4) >= '2015') THEN
        RAISE EXCEPTION 'the CSV has loans issued in 2015 or later: run src.split_holdout first';
    END IF;
END $$;
