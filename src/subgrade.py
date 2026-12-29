"""Two questions about the grade benchmark: python -m src.subgrade

Would LendingClub's 35 sub-grades have been a tougher rival than its 7 grades? And how can XGBoost earn more
than a grade that ranks defaults better?

An afterthought: the final test compared XGBoost with the 7 letters, and both were asked once that result was
known. Nothing was changed because of it. The rule, the 70% share and the profit code are those of the final run.
"""

import joblib
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score

from src import profit
from src.db import ROOT, connect
from src.decide import HEADLINE_SHARE, score
from src.features import load_block, read_block


def weights_ordered(group, k):
    """Fill K places from the first group in the alphabet. The group that does not fit shares what is left."""
    size = group.value_counts().sort_index()
    filled = (k - size.cumsum().shift(fill_value=0)).clip(0, size)
    return group.map(filled / size).to_numpy(float)


def within_grades(df, picked):
    """Per grade: how XGBoost's picks did against the loans of the same grade that it passed over."""
    group = [df["grade"], picked.map({True: "picked", False: "passed_over"}).rename("xgb")]
    table = df.groupby(group).agg(
        loans=("id", "size"), default_rate=("default_flag", "mean"),
        profit=("actual_profit", "sum"), funded=("funded_amnt", "sum"),
    )  # fmt: skip
    return table.assign(profit_per_100=100 * table["profit"] / table["funded"]).reset_index()


def main():
    model = joblib.load(ROOT / "models" / "bundle.joblib")["models"]["xgb"]
    tables = []
    for period, schema in [("2014 Sep-Dec", "public"), ("2015", "final_2015")]:
        df = load_block("val_c") if schema == "public" else read_block("test", schema)
        with connect() as conn:
            sub = df["id"].map(
                dict(conn.execute(f"SELECT id, sub_grade FROM {schema}.loans_benchmark").fetchall())
            )
        k, p = round(HEADLINE_SHARE * len(df)), score(model, df)["p"]
        weights = {
            "xgb": profit.weights_top_k(1 - p, df["id"], k),
            "grade": weights_ordered(df["grade"], k),
            "sub_grade": weights_ordered(sub, k),
        }
        assert (abs(weights["grade"] - profit.weights_grade(df["grade"], k)) < 1e-12).all()  # same method
        table = profit.compare(weights, df["actual_profit"], df["funded_amnt"])
        ranks = {"xgb": p, "grade": df["grade"].rank(), "sub_grade": sub.rank()}
        table.insert(0, "roc_auc", {n: roc_auc_score(df["default_flag"], r) for n, r in ranks.items()})
        table.insert(
            1, "pr_auc", {n: average_precision_score(df["default_flag"], r) for n, r in ranks.items()}
        )
        table.insert(0, "period", period)
        tables.append(table.rename_axis("rule").reset_index())
    by_grade = within_grades(df, pd.Series(weights["xgb"] == 1, index=df.index))  # the last period, 2015
    by_grade.to_csv(ROOT / "results" / "grade_picks_2015.csv", index=False, float_format="%.6f")
    print(by_grade.round(3).to_string(index=False))

    out = pd.concat(tables, ignore_index=True)
    out.to_csv(ROOT / "results" / "subgrade.csv", index=False, float_format="%.6f")
    print(out.round(4).to_string(index=False))


if __name__ == "__main__":
    main()
