"""Synthetic loans in the raw LendingClub CSV format. Numbers are invented: use for code checks only.

python tests/make_sample.py out.csv [rows]
"""

import sys

import numpy as np
import pandas as pd


def make(n=12000, seed=7):
    r = np.random.default_rng(seed)
    issue = pd.to_datetime("2012-01-01") + pd.to_timedelta(r.integers(0, 1461, n), "D")
    issue = issue.to_period("M").to_timestamp()
    fico = r.integers(132, 168, n) * 5
    income = np.round(np.exp(r.normal(11, 0.5, n)), -2)
    amount = r.integers(4, 140, n) * 250
    dti = np.round(r.uniform(0, 35, n), 2)
    x = -1.9 - 0.012 * (fico - 700) + 0.03 * (dti - 17) + 1.2 * (amount / income - 0.25)
    risk = 1 / (1 + np.exp(-x))
    bad = r.random(n) < risk
    rate = np.round(np.clip(6 + 45 * risk + r.normal(0, 1.5, n), 5.3, 29), 2)
    grade = pd.cut(rate, [0, 8, 11, 14, 17, 20, 23, 99], labels=list("ABCDEFG")).astype(str)
    monthly = rate / 1200
    installment = np.round(amount * monthly / (1 - (1 + monthly) ** -36), 2)
    paid_months = np.where(bad, r.integers(1, 30, n), 36)
    total = installment * paid_months
    principal = np.where(bad, np.minimum(total * 0.75, amount * 0.95), amount).round(2)
    interest = np.maximum(total - principal, 0).round(2)
    recov = np.where(bad & (r.random(n) < 0.6), amount * 0.08, 0).round(2)
    late = np.where(r.random(n) < 0.05, 15.0, 0.0)
    status = np.where(bad, "Charged Off", "Fully Paid")
    status[r.random(n) < 0.004] = "Current"
    years = r.integers(-1, 11, n)
    emp = [None if y < 0 else "< 1 year" if y == 0 else "10+ years" if y == 10
           else "1 year" if y == 1 else f"{y} years" for y in years]
    first = issue - pd.to_timedelta(r.integers(1200, 9000, n), "D")
    revol = np.round(r.uniform(0, 100, n), 1)
    df = pd.DataFrame({
        "id": np.arange(1_000_000, 1_000_000 + n).astype(str),
        "loan_amnt": amount.astype(float),
        "funded_amnt": amount.astype(float),
        "term": np.where(r.random(n) < 0.8, " 36 months", " 60 months"),
        "int_rate": rate,
        "installment": installment,
        "grade": grade,
        "sub_grade": np.char.add(grade.astype(str), r.integers(1, 6, n).astype(str)),
        "emp_length": emp,
        "home_ownership": r.choice(["MORTGAGE", "RENT", "OWN", "ANY"], n, p=[0.48, 0.41, 0.1, 0.01]),
        "annual_inc": income,
        "issue_d": issue.strftime("%b-%Y"),
        "loan_status": status,
        "desc": np.where(r.random(n) < 0.05, 'Said "hello", then\nleft', None),
        "purpose": r.choice(["debt_consolidation", "credit_card", "home_improvement", "other"], n),
        "addr_state": r.choice(["CA", "NY", "TX", "FL"], n),
        "dti": dti,
        "earliest_cr_line": first.strftime("%b-%Y"),
        "fico_range_low": fico.astype(float),
        "fico_range_high": fico + 4.0,
        "inq_last_6mths": r.poisson(0.7, n).astype(float),
        "revol_util": np.where(r.random(n) < 0.01, np.nan, revol),
        "total_pymnt": (principal + interest + late + recov).round(2),
        "total_rec_prncp": principal,
        "total_rec_int": interest,
        "total_rec_late_fee": late,
        "recoveries": recov,
        "collection_recovery_fee": (recov * 0.18).round(2),
        "last_fico_range_high": np.where(bad, 550.0, 720.0),
    })
    junk = pd.DataFrame({"id": ["Total amount funded in policy code 1: 1234", None]})
    half = n // 2  # the real file has junk rows in the middle, not only at the end
    return pd.concat([df[:half], junk[:1], df[half:], junk[1:]], ignore_index=True)


if __name__ == "__main__":
    rows = int(sys.argv[2]) if len(sys.argv) > 2 else 12000
    make(rows).to_csv(sys.argv[1], index=False)
    print(f"wrote {rows} synthetic loans to {sys.argv[1]}")
