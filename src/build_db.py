"""Rebuild every table from the pre-2015 CSV, then print the gate report.

python -m src.build_db [csv]
"""

import csv
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd

from src.db import ROOT, connect, load_env

WINDOWS_PSQL = r"C:\Program Files\PostgreSQL\17\bin\psql.exe"


def build(csv_path, schema="public", **variables):
    """Load one CSV and build the tables from it. `variables` are the psql variables listed in 02_clean.sql."""
    if variables and schema == "public":
        raise ValueError("only the default 2012-2014 build may write the normal tables: name another schema")
    load_env()
    with open(csv_path, encoding="utf-8", newline="") as f:
        header = next(csv.reader(f))
    columns = ", ".join('"' + name.replace('"', '""') + '" text' for name in header)
    subprocess.run(
        [
            os.environ.get("PSQL") or shutil.which("psql") or WINDOWS_PSQL,
            "--no-psqlrc", "--quiet", "--single-transaction",  # all tables are rebuilt, or none
            "-v", "ON_ERROR_STOP=1",
            "-v", f"columns={columns}",
            "-v", f"csv={Path(csv_path).resolve().as_posix()}",
            *(arg for name, value in variables.items() for arg in ("-v", f"{name}={value}")),
            *(["-c", f"CREATE SCHEMA IF NOT EXISTS {schema}"] if schema != "public" else []),
            "-f", ROOT / "sql/01_load_raw.sql",
            "-f", ROOT / "sql/02_clean.sql",
        ],
        env={
            **os.environ,
            "PGCLIENTENCODING": "UTF8",
            # The SQL names no schema, so search_path alone decides where its tables are read and written.
            "PGOPTIONS": f"-c client_min_messages=warning -c search_path={schema}",
        },
        check=True,
    )


def report():
    with connect() as conn:

        def show(title, sql):
            cur = conn.execute(sql)
            table = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
            print(f"\n{title}\n{table.to_string(index=False)}")

        show("Rows by issue year", r"""
            WITH raw AS (
                SELECT right(issue_d, 4) AS year, count(*) AS raw_rows,
                       count(*) FILTER (WHERE trim(term) = '36 months') AS term_36,
                       count(*) FILTER (WHERE id IS NULL OR id !~ '^[0-9]+$') AS junk
                FROM raw_loans GROUP BY 1
            ), clean AS (
                SELECT extract(year FROM issue_d)::text AS year, count(*) AS clean,
                       round(avg(default_flag), 4) AS default_rate
                FROM loans_clean GROUP BY 1
            ), dropped AS (
                SELECT extract(year FROM issue_month)::text AS year, sum(n) AS dropped
                FROM loans_dropped GROUP BY 1
            )
            SELECT * FROM raw LEFT JOIN clean USING (year) LEFT JOIN dropped USING (year) ORDER BY year""")

        show("Blocks", """
            SELECT block, min(issue_d) AS first, max(issue_d) AS last, count(*) AS loans,
                   sum(default_flag) AS defaults, round(avg(default_flag), 4) AS default_rate
            FROM loans_clean GROUP BY block ORDER BY first""")

        show("Dropped: 36-month loans without a final outcome", """
            SELECT loan_status, sum(n) AS n FROM loans_dropped GROUP BY 1 ORDER BY n DESC""")

        columns = [c.name for c in conn.execute("SELECT * FROM loans_clean LIMIT 0").description]
        show("Null rate per feature", " UNION ALL ".join(
            f"SELECT {i} AS n, '{c}' AS feature, count(*) FILTER (WHERE {c} IS NULL) AS nulls, "
            f"round(avg(({c} IS NULL)::int), 5) AS null_rate FROM loans_clean"
            for i, c in enumerate(columns[4:], start=1)) + " ORDER BY n")

        # Which formula explains total_pymnt? Rows with a null part cannot be checked, so they get a column.
        show("total_pymnt against its parts (a break is a gap above $0.05)", """
            WITH parts AS (
                SELECT total_pymnt, recoveries,
                       total_rec_prncp + total_rec_int + total_rec_late_fee AS scheduled,
                       collection_recovery_fee AS fee
                FROM loans_payments
            ), gaps AS (
                SELECT recoveries > 0 AS recovered, formula, total_pymnt - expected AS gap
                FROM parts CROSS JOIN LATERAL (VALUES
                    ('1. principal + interest + late fees + recoveries', scheduled + recoveries),
                    ('2. same, without recoveries', scheduled),
                    ('3. same as 1, minus collection fee', scheduled + recoveries - fee)
                ) AS f (formula, expected)
            )
            SELECT formula, count(*) AS loans,
                   count(*) FILTER (WHERE gap IS NULL) AS has_null,
                   count(*) FILTER (WHERE abs(gap) > 0.05) AS breaks,
                   count(*) FILTER (WHERE recovered) AS with_recovery,
                   count(*) FILTER (WHERE recovered AND abs(gap) > 0.05) AS breaks_with_recovery,
                   max(abs(gap)) AS worst_gap
            FROM gaps GROUP BY formula ORDER BY formula""")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else ROOT / "data/work/pre2015.csv")
    report()
