"""Who gets approved? python -m src.fairness (after the final 2015 run)

The file has no age, sex, race or other protected characteristic, so this cannot test for discrimination.
It shows how the rule treats groups that can stand in for them: state, income and home ownership. State is
never a model input. Income and home ownership are.
"""

import joblib
import pandas as pd

from src.db import ROOT, connect
from src.decide import decide_loans
from src.features import read_block

MIN_LOANS = 300  # smaller groups are left out: their shares are mostly noise
BANDS = [0, 30_000, 40_000, 60_000, 80_000, 120_000, float("inf")]
NAMES = ["under $30k", "$30k-40k", "$40k-60k", "$60k-80k", "$80k-120k", "$120k and over"]


def group_table(df, column):
    """One row per group. `approved_if_repaid` asks: of the people who did repay, how many would we approve?"""
    rows = []
    for name, g in df.groupby(column, observed=True):
        if len(g) >= MIN_LOANS:
            shares = g["decision"].value_counts(normalize=True)
            rows.append({
                "group_by": column, "group": name, "loans": len(g), "default_rate": g["default_flag"].mean(),
                **{d: shares.get(d, 0.0) for d in ["approve", "review", "reject"]},
                "approved_if_repaid": (g.loc[g["default_flag"] == 0, "decision"] == "approve").mean(),
            })  # fmt: skip
    return pd.DataFrame(rows)


def main():
    df = read_block("test", "final_2015")
    df["decision"] = decide_loans(joblib.load(ROOT / "models" / "bundle.joblib"), df)["decision"]
    with connect() as conn:
        states = dict(conn.execute("SELECT id, addr_state FROM final_2015.loans_benchmark").fetchall())
    df["state"] = df["id"].map(states)
    df["income"] = pd.cut(df["annual_inc"], BANDS, labels=NAMES, right=False)
    table = pd.concat([group_table(df, c) for c in ["income", "home_ownership", "state"]], ignore_index=True)
    table.to_csv(ROOT / "results" / "fairness_2015.csv", index=False, float_format="%.4f")
    states = table[table["group_by"] == "state"].sort_values("approve")
    print(table[table["group_by"] != "state"].round(3).to_string(index=False))
    print(pd.concat([states.head(3), states.tail(3)]).round(3).to_string(index=False))


if __name__ == "__main__":
    main()
