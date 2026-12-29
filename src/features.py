"""The only columns a model may see, the date blocks, and the query that loads one block."""

from datetime import date

import pandas as pd

from src.db import connect

FEATURES = [
    "loan_amnt", "annual_inc", "dti", "fico_mid", "emp_length_yrs", "home_ownership", "purpose",
    "inq_last_6mths", "revol_util", "credit_history_months", "loan_to_income",
]  # fmt: skip
CATEGORICAL = ["home_ownership", "purpose"]
NUMERIC = [f for f in FEATURES if f not in CATEGORICAL]

BLOCKS = {  # both ends inclusive
    "train": (date(2012, 1, 1), date(2013, 12, 31)),
    "val_a": (date(2014, 1, 1), date(2014, 4, 30)),
    "val_b": (date(2014, 5, 1), date(2014, 8, 31)),
    "val_c": (date(2014, 9, 1), date(2014, 12, 31)),
    "test": (date(2015, 1, 1), date(2015, 12, 31)),
}

QUERY = f"""
SELECT c.id, c.issue_d, c.default_flag,
       {", ".join(f"c.{f}::float8" if f in NUMERIC else f"c.{f}" for f in FEATURES)},
       p.funded_amnt::float8, p.actual_profit::float8, b.grade
FROM loans_clean c
JOIN loans_payments p USING (id)
JOIN loans_benchmark b USING (id)
WHERE c.block = %s AND c.issue_d BETWEEN %s AND %s
ORDER BY c.id
"""


def load_block(name):
    """Features plus id, issue_d, default_flag, funded_amnt, actual_profit, grade for one block."""
    if name == "test":
        raise ValueError("The 2015 test block is for the single final run, not for load_block")
    return read_block(name, "public")


def read_block(name, schema):
    """load_block without the guard on 2015. Only src/final_eval.py calls this with "test"."""
    start, end = BLOCKS[name]
    with connect() as conn:
        conn.execute(f"SET search_path TO {schema}")
        cur = conn.execute(QUERY, (name, start, end))
        df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
    if df.empty:
        raise ValueError(f"Block {name} is empty: load the database first")
    df[NUMERIC] = df[NUMERIC].astype(float)
    return df
