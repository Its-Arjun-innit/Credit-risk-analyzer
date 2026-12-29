"""Write the small summary files behind the Power BI page: python -m dashboard.export

No row describes one loan. Each file holds counts and dollar sums, so Power BI can add rows up before it
divides. The profit comparison and the predicted returns are copied from results/, not worked out again.
"""

import json

import joblib
import pandas as pd

from src.db import ROOT
from src.decide import decide_loans
from src.fairness import BANDS, MIN_LOANS, NAMES
from src.features import load_block, read_block

OUT = ROOT / "dashboard" / "data"
PERIODS = {
    "train": "2012-13 training", "val_a": "2014 setting the rule", "val_b": "2014 setting the rule",
    "val_c": "2014 setting the rule", "test": "2015 final test",
}  # fmt: skip
RULES = {"xgb": "XGBoost", "lr": "Logistic regression", "grade": "LendingClub grade", "random": "Random"}
SUMS = {
    "loans": ("id", "size"), "defaults": ("default_flag", "sum"), "funded_usd": ("funded_amnt", "sum"),
    "actual_profit_usd": ("actual_profit", "sum"),
}  # fmt: skip
FICO_BANDS = [660, 680, 700, 720, 740, float("inf")]
FICO_NAMES = ["660-679", "680-699", "700-719", "720-739", "740 and over"]


def by_month(loans):
    """One row per issue month. `decision` is missing on training loans, so their three counts stay blank."""
    month = loans["issue_d"].map(lambda day: day.replace(day=1)).rename("month")
    table = loans.groupby([month, "period"]).agg(**SUMS)
    decisions = pd.crosstab([month, loans["period"]], loans["decision"])[["approve", "review", "reject"]]
    return table.join(decisions.astype("Int64")).reset_index()


def by_quarter(months, outcomes):
    """Dollars per quarter. The predicted return is the one in results/drift_outcomes.csv."""
    quarter = pd.PeriodIndex(pd.to_datetime(months["month"]), freq="Q").astype(str)
    sums = months.groupby([quarter.rename("quarter"), "period"])[["loans", "funded_usd", "actual_profit_usd"]]
    table = outcomes[["quarter", "predicted_return"]].merge(sums.sum().reset_index(), on="quarter")
    table["predicted_profit_usd"] = table.pop("predicted_return") * table["funded_usd"]
    return table


def by_rule(final):
    """The four rules at both approval levels, with the 95% interval of XGBoost's lead over each."""
    rows = pd.DataFrame(final["headline"]["profit"])
    rows = rows[rows["reviewed_loans"] == "follow the cutoff"]
    headline = rows["comparison"].str.startswith("headline")
    cutoff_share = rows.loc[~headline, "share_of_loans"].iloc[0]
    is_xgb = rows["rule"] == "xgb"  # it has no lead over itself
    return pd.DataFrame({
        "comparison": headline.map({True: "70% approved", False: f"App cutoff ({cutoff_share:.0%})"}),
        "rule": rows["rule"].map(RULES),
        "loans": rows["loans"],
        "funded_usd": rows["funded"],
        "actual_profit_usd": rows["profit"],
        "lead_per_100_low": rows["diff_per_100_low"].mask(is_xgb).round(6),
        "lead_per_100_high": rows["diff_per_100_high"].mask(is_xgb).round(6),
    })  # fmt: skip


def by_segment(loans):
    """2015 loans by purpose, income and FICO score. One loan appears once in each of the three groupings."""
    groupings = {
        "Purpose": loans["purpose"].str.replace("_", " "),
        "Income": pd.cut(loans["annual_inc"], BANDS, labels=NAMES, right=False),
        "FICO": pd.cut(loans["fico_mid"], FICO_BANDS, labels=FICO_NAMES, right=False),
    }
    tables = []
    for name, group in groupings.items():
        table = (
            loans.groupby(name + ": " + group.astype(str)).agg(**SUMS).rename_axis("segment").reset_index()
        )
        table.insert(0, "group_by", name)
        tables.append(table[table["loans"] >= MIN_LOANS])  # smaller groups are mostly noise
    return pd.concat(tables)


def main():
    bundle = joblib.load(ROOT / "models" / "bundle.joblib")
    blocks = []
    for name, period in PERIODS.items():
        df = read_block("test", "final_2015") if name == "test" else load_block(name)
        # The model has already seen the training loans, so a decision on them would prove nothing.
        decision = None if name == "train" else decide_loans(bundle, df)["decision"]
        blocks.append(df.assign(period=period, decision=decision))
    months = by_month(pd.concat(blocks, ignore_index=True))

    results = ROOT / "results"
    tables = {
        "loans_by_month": months,
        "returns_by_quarter": by_quarter(months, pd.read_csv(results / "drift_outcomes.csv")),
        "profit_by_rule": by_rule(json.loads((results / "final_2015.json").read_text(encoding="utf-8"))),
        "segments_2015": by_segment(blocks[-1]),
    }
    OUT.mkdir(exist_ok=True)
    for name, table in tables.items():
        dollars = {c: 2 for c in table if c.endswith("_usd")}
        table.round(dollars).to_csv(OUT / f"{name}.csv", index=False, lineterminator="\n")
        print(f"{name}: {len(table)} rows")


if __name__ == "__main__":
    main()
