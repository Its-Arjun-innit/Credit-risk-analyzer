"""Score both models on val_c: python -m src.evaluate"""

import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import calibration_curve
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score, roc_curve

from src.db import ROOT

LEAK_AUC = 0.75  # application-time data on these loans should not rank better than this


def metrics(y, p):
    fpr, tpr, _ = roc_curve(y, p)
    return {
        "roc_auc": float(roc_auc_score(y, p)),
        "pr_auc": float(average_precision_score(y, p)),
        "ks": float((tpr - fpr).max()),
        "brier": float(brier_score_loss(y, p)),
    }


def score_table(y, probs, grade):
    """One row per model, plus LendingClub's grade (A best) as a ranking only."""
    rows = {name: metrics(y, p) for name, p in probs.items()}
    rank = np.array(["ABCDEFG".index(g) for g in grade])
    rows["grade"] = {"roc_auc": roc_auc_score(y, rank), "pr_auc": average_precision_score(y, rank)}
    table = pd.DataFrame(rows).T.rename_axis("model")
    for name, auc in table["roc_auc"].items():
        if auc > LEAK_AUC:
            print(f"\n*** WARNING: {name} ROC-AUC {auc:.3f} exceeds {LEAK_AUC}. "
                  "Suspect leakage and check the features before using this. ***\n", file=sys.stderr)  # fmt: skip
    return table


def plot_calibration(y, probs, path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    style = {"xgb": ("XGBoost", "#257de0", "o"), "lr": ("Logistic regression", "#f47230", "s")}
    fig, ax = plt.subplots(figsize=(6.5, 6), layout="constrained")
    curves = {n: calibration_curve(y, p, n_bins=10, strategy="quantile") for n, p in probs.items()}
    top = 1.08 * max(np.max(c) for c in curves.values())
    ax.plot([0, top], [0, top], color="#666666", lw=1, ls="--", label="Perfect calibration")
    for name, (actual, predicted) in curves.items():
        label, color, marker = style[name]
        ax.plot(predicted, actual, color=color, marker=marker, ms=8, lw=2, mec="white", mew=1.5, label=label)
    ax.set(xlim=(0, top), ylim=(0, top), aspect="equal", xlabel="Mean predicted probability of default",
           ylabel="Observed default rate")  # fmt: skip
    ax.set_title("Predicted and observed default rate by decile\nLoans issued Sep to Dec 2014", loc="left")
    ax.xaxis.set_major_formatter("{x:.0%}")
    ax.yaxis.set_major_formatter("{x:.0%}")
    ax.grid(color="#e7e7e7", lw=0.8)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color("#c2c2c2")
    ax.tick_params(colors="#666666")
    ax.legend(frameon=False, loc="upper left")
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main(model_path=ROOT / "models" / "candidate.joblib", out=ROOT / "results"):
    from src.features import load_block
    from src.train import predict_pd  # train imports metrics from this file

    candidate, df = joblib.load(model_path), load_block("val_c")
    y = df["default_flag"]
    probs = {name: predict_pd(M, df) for name, M in candidate["models"].items()}
    table = score_table(y, probs, df["grade"])
    out.mkdir(exist_ok=True)
    table.to_csv(out / "val_c_metrics.csv", float_format="%.6f")
    plot_calibration(y, probs, out / "val_c_calibration.png")
    print(f"val_c: {len(df):,} loans, observed default rate {y.mean():.4f}")
    print("mean predicted: " + ", ".join(f"{n} {p.mean():.4f}" for n, p in probs.items()))
    print(table.round(4).to_string(na_rep=""))


if __name__ == "__main__":
    main()
