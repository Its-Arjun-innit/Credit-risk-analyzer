"""How many loans should the lender approve? python -m src.approval_rate

With free money the answer is "nearly all of them", because even risky loans earned a little on average.
Money is not free, so this repeats the search with a yearly funding cost. Uses 2014 loans only.
It supports the choice of APPROVE_SHARE in src/decide.py. It does not set it.
"""

import joblib
import numpy as np
import pandas as pd

from src import profit
from src.db import ROOT, connect
from src.decide import score
from src.features import load_block

COSTS = [0, 0.02, 0.03, 0.04, 0.05, 0.06]  # yearly funding cost


def dollar_years():
    """How long each loan's money was out: interest received / interest rate = sum of balance x years.

    It understates defaulted loans, whose last months went unpaid.
    """
    with connect() as conn:
        rows = conn.execute("""
            SELECT id, (total_rec_int / (int_rate / 100))::float8
            FROM loans_payments JOIN loans_benchmark USING (id)""").fetchall()
    return pd.DataFrame(rows, columns=["id", "dollar_years"])


def slices(df, n=20):
    """Split loans, best expected return first, into n equal slices. What did each slice earn?"""
    ranked = df.sort_values("er", ascending=False, kind="stable")
    group = ranked.groupby(np.arange(len(ranked)) * n // len(ranked))
    return pd.DataFrame({
        "approve_up_to": (np.arange(n) + 1) / n,
        "default_rate": group["default_flag"].mean(),
        "profit_per_100": 100 * group["actual_profit"].sum() / group["funded_amnt"].sum(),
    })  # fmt: skip


def best_share(df, cost):
    """The share of loans approved by the cutoff that earns most after funding cost."""
    cutoff = profit.choose_cutoff(df["er"], df["actual_profit"] - cost * df["dollar_years"])
    return float((df["er"] >= cutoff).mean())


def main():
    model = joblib.load(ROOT / "models" / "bundle.joblib")["models"]["xgb"]
    years, by_slice, by_cost = dollar_years(), [], []
    for block in ["val_a", "val_b", "val_c"]:
        df = load_block(block)
        df["er"] = score(model, df)["er"]
        df = df.merge(years, on="id", validate="one_to_one")
        by_slice.append(slices(df).assign(block=block))
        by_cost += [{"block": block, "funding_cost": c, "best_share": best_share(df, c)} for c in COSTS]
    by_slice, by_cost = pd.concat(by_slice), pd.DataFrame(by_cost)
    by_slice.to_csv(ROOT / "results/approval_slices.csv", index=False, float_format="%.4f")
    by_cost.to_csv(ROOT / "results/approval_best_share.csv", index=False, float_format="%.4f")
    print(by_slice.pivot(index="approve_up_to", columns="block", values="profit_per_100").round(2))
    print(by_cost.pivot(index="funding_cost", columns="block", values="best_share").round(3))


if __name__ == "__main__":
    main()
