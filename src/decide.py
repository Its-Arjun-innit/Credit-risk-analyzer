"""Turn the fitted models into a frozen lending rule, and compare it on val_c: python -m src.decide

`score` and `decide_loans` need only a model and a table of features. The API, the 2014 tables and the final
2015 run all go through them, so there is one path from features to a decision.
"""

import joblib
import numpy as np
import pandas as pd

from src import profit
from src.db import ROOT
from src.features import load_block
from src.train import predict_pd

MODEL_VERSION = "2012-2013-v1"
HEADLINE_SHARE = 0.70  # fixed in the spec before any profit was computed
APPROVE_SHARE = 0.85  # beyond this, loans earn far less in all three 2014 blocks: see src/approval_rate.py
APP_CUTOFF = "app cutoff: 85% of loans"


def score(M, df):
    """Features in, calibrated probability of default `p` and expected return `er` out."""
    p = predict_pd(M, df)
    return pd.DataFrame({"p": p, "er": profit.expected_return(p, M["economics"])}, index=df.index)


def decide_loans(bundle, df):
    """The rule in use: p, er, expected_profit in dollars, and approve / review / reject."""
    policy = bundle["policy"]
    result = score(bundle["models"][policy["model"]], df)
    result["expected_profit"] = result["er"] * df["loan_amnt"].astype(float)
    result["decision"] = profit.decide(
        result["er"], policy["cutoff"], policy["review_lo"], policy["review_hi"]
    )
    return result


def make_bundle(candidate, val_c):
    """Add economics (from out-of-fold train loans) to each model, then set XGBoost's limits on val_c."""
    models = {}
    for name, M in candidate["models"].items():
        oof = candidate["oof"][name]
        economics = profit.fit_economics(
            oof["p"], oof["default_flag"], oof["actual_profit"], oof["funded_amnt"]
        )
        models[name] = {**M, "economics": economics}

    er = score(models["xgb"], val_c)["er"]
    # The ER of the last loan inside the approved share. Later applicants are held to this same value.
    cutoff = float(er.sort_values(ascending=False).iloc[round(APPROVE_SHARE * len(er)) - 1])
    lo, hi = profit.review_limits(er, cutoff)
    return {
        "model_version": MODEL_VERSION,
        "features": candidate["features"],
        "models": models,
        "policy": {"model": "xgb", "cutoff": cutoff, "review_lo": lo, "review_hi": hi},
    }


# --- Comparing the rules. src/final_eval.py uses these same functions on 2015. ---


def rule_weights(bundle, df, k):
    """The share of each loan that each rule funds when all of them fund K loans."""
    weights = {n: profit.weights_top_k(score(M, df)["er"], df["id"], k) for n, M in bundle["models"].items()}
    weights["grade"] = profit.weights_grade(df["grade"], k)
    weights["random"] = profit.weights_random(len(df), k)
    return weights


def profit_tables(bundle, df):
    """The four rules at both values of K, first with reviewed loans funded, then with them earning zero."""
    decided = decide_loans(bundle, df)
    k_values = {
        "headline: 70% of loans": HEADLINE_SHARE * len(df),
        APP_CUTOFF: (decided["er"] >= bundle["policy"]["cutoff"]).sum(),
    }
    tables = []
    for comparison, k in k_values.items():
        weights = rule_weights(bundle, df, k)
        no_review = {**weights, "xgb": profit.drop_review(weights["xgb"], decided["decision"])}
        for reviewed, w in {"follow the cutoff": weights, "earn zero": no_review}.items():
            table = (
                profit.compare(w, df["actual_profit"], df["funded_amnt"]).rename_axis("rule").reset_index()
            )
            table.insert(0, "comparison", comparison)
            table.insert(1, "reviewed_loans", reviewed)
            tables.append(table)
    return pd.concat(tables, ignore_index=True)


def mean_returns(er, df):
    """Predicted and actual return per dollar funded. Both weight each loan by its size, as g and l do."""
    funded = df["funded_amnt"]
    return {
        "loans": len(df),
        "predicted_return": float((er * funded).sum() / funded.sum()),
        "actual_return": float(df["actual_profit"].sum() / funded.sum()),
    }


def returns_by_block(candidate, bundle, blocks):
    rows = []
    for name, M in bundle["models"].items():
        # On train, use the out-of-fold p: the fitted model has already seen those loans.
        oof = candidate["oof"][name]
        er = profit.expected_return(oof["p"], M["economics"])
        rows.append({"model": name, "block": "train", **mean_returns(er, oof)})
        for block, df in blocks.items():
            rows.append({"model": name, "block": block, **mean_returns(score(M, df)["er"], df)})
    return pd.DataFrame(rows)


def profit_curve(bundle, df):
    """Total profit of each rule when it funds 5%, 10%, ... 100% of the loans."""
    rows = []
    for percent in range(5, 101, 5):
        weights = rule_weights(bundle, df, percent / 100 * len(df))
        totals = {name: (w * df["actual_profit"]).sum() for name, w in weights.items()}
        rows.append({"approval_rate": percent / 100, **totals})
    return pd.DataFrame(rows)


def plot_curve(curve, path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    style = {
        "xgb": ("XGBoost", "#257de0", "o"),
        "lr": ("Logistic regression", "#f47230", "s"),
        "grade": ("LendingClub grade", "#00b894", "^"),
        "random": ("Random", "#888888", None),
    }
    fig, (total, gain) = plt.subplots(2, 1, figsize=(8, 8), sharex=True, layout="constrained")
    for name, (label, color, marker) in style.items():
        line = {"label": label, "color": color, "marker": marker, "ls": "-" if marker else "--",
                "lw": 2, "ms": 6, "mec": "white"}  # fmt: skip
        total.plot(curve["approval_rate"], curve[name] / 1e6, **line)
        gain.plot(curve["approval_rate"], (curve[name] - curve["random"]) / 1e6, **line)
    total.set_title("Total profit by share of loans approved\nLoans issued Sep to Dec 2014", loc="left")
    total.set_ylabel("Total actual profit, $ million")
    total.legend(frameon=False, loc="upper left")
    gain.set_title("The same, minus random approval", loc="left")
    gain.set(xlabel="Share of loans approved, best first", ylabel="Profit above random, $ million")
    gain.set_xlim(0, 1.02)
    gain.xaxis.set_major_formatter("{x:.0%}")
    total.annotate("headline: 70%", (HEADLINE_SHARE, 0.04), xycoords=("data", "axes fraction"), color="#666666",
                  xytext=(-4, 0), textcoords="offset points", ha="right")  # fmt: skip
    for ax in (total, gain):
        ax.axvline(HEADLINE_SHARE, color="#a0a0a0", lw=1, zorder=0)
        ax.grid(color="#e7e7e7", lw=0.8)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color("#c2c2c2")
        ax.tick_params(colors="#666666")
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main(models=ROOT / "models", results=ROOT / "results"):
    candidate = joblib.load(models / "candidate.joblib")
    blocks = {name: load_block(name) for name in ["val_a", "val_b", "val_c"]}
    val_c = blocks["val_c"]
    bundle = make_bundle(candidate, val_c)
    joblib.dump(bundle, models / "bundle.joblib")

    results.mkdir(exist_ok=True)
    tables = profit_tables(bundle, val_c)
    tables["note"] = "in-sample: the cutoff was chosen on these loans"
    returns = returns_by_block(candidate, bundle, blocks)
    curve = profit_curve(bundle, val_c)
    tables.to_csv(results / "val_c_profit.csv", index=False, float_format="%.4f")
    returns.to_csv(results / "returns_by_block.csv", index=False, float_format="%.6f")
    curve.to_csv(results / "val_c_profit_curve.csv", index=False, float_format="%.2f")
    plot_curve(curve, results / "val_c_profit_curve.png")

    decided = decide_loans(bundle, val_c)
    print({name: M["economics"] for name, M in bundle["models"].items()})
    print(bundle["policy"])
    print(f"at or above the cutoff: {np.mean(decided['er'] >= bundle['policy']['cutoff']):.4f}")
    print(decided["decision"].value_counts(normalize=True).round(4).to_dict())
    print(tables.drop(columns="note").round(2).to_string(index=False))
    print(returns.round(4).to_string(index=False))


if __name__ == "__main__":
    main()
