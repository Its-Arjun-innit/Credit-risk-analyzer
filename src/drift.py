"""Compare each quarter's loans with the 2012-13 training loans: python -m src.drift

`psi_table` asks whether the inputs changed. The population stability index (PSI) of one feature is the sum
over bins of (actual share - expected share) * ln(actual share / expected share). We call below 0.1 "stable",
0.1 to 0.2 "watch" and above 0.2 "warning". These cut-offs are industry conventions, not significance tests:
with this many loans, a shift far below 0.1 is still statistically clear.

`outcome_table` asks whether the link from inputs to defaults and profit changed, which PSI cannot see. It is
the check that matters in 2014, and it comes late: a 36-month loan's outcome is only certain up to three years
after issue. In production PSI is the early signal and this table is the slow one.

The 2014 loans are not untouched: May to August fitted the calibrator, January to April tuned the models and
September to December set the cutoff. Read their predicted default rates as in-sample for the calibration.

Both functions take DataFrames laid out like `load_block`, so a later year needs no new logic.
"""

import joblib
import numpy as np
import pandas as pd

from src.db import ROOT
from src.decide import mean_returns, score
from src.features import FEATURES, load_block, read_block

# An empty bin would give ln(0) or a division by zero, so every share counts as at least 0.01%. A bin that is
# empty on one side adds a finite amount, and a bin that is empty on both sides adds nothing.
FLOOR = 1e-4
WATCH, WARNING = 0.1, 0.2


def psi(expected, actual):
    """PSI of `actual` against `expected`. The bins come from `expected` alone.

    Numbers: ten bins cut at the deciles, open at both ends, plus one for missing values. Repeated deciles are
    merged, so a feature that is mostly zeros gets fewer bins. Anything else: one bin per level, one for
    levels not in `expected` and one for missing values.
    """
    expected, actual = pd.Series(expected), pd.Series(actual)
    if expected.empty or actual.empty:
        raise ValueError("PSI needs at least one row on each side")
    if pd.api.types.is_numeric_dtype(expected):
        edges = np.unique(expected.quantile(np.arange(1, 10) / 10))
        last = len(edges)  # bin i holds edges[i-1] < x <= edges[i], so a pile-up on an edge stays together

        def bins(x):
            return np.searchsorted(edges, x.astype(float), side="left")
    else:
        levels = pd.Index(expected.dropna().unique())
        last = len(levels)  # the bin for unseen levels

        def bins(x):
            found = levels.get_indexer(x)
            return np.where(found < 0, last, found)

    def shares(x):
        counts = np.bincount(np.where(x.isna(), last + 1, bins(x)), minlength=last + 2)
        return np.maximum(counts / len(x), FLOOR)

    e, a = shares(expected), shares(actual)
    return float(((a - e) * np.log(a / e)).sum())


def level(value):
    return "stable" if value < WATCH else "watch" if value <= WARNING else "warning"


def by_quarter(df):
    return df.groupby(pd.PeriodIndex(pd.to_datetime(df["issue_d"]), freq="Q").astype(str))


def psi_table(train, new, bundle):
    """One row per quarter of `new` and feature, plus the calibrated probability from the model in use.

    The probability is the fitted model's on both sides, although it has already seen the training loans. With
    out-of-fold training scores instead, the 2014 values move by 0.0003 or less.
    """
    M = bundle["models"][bundle["policy"]["model"]]
    name = f"{bundle['policy']['model']}_probability"
    train, new = (df.assign(**{name: score(M, df)["p"]}) for df in (train, new))
    rows = [
        {"quarter": quarter, "feature": f, "psi": psi(train[f], loans[f])}
        for quarter, loans in by_quarter(new)
        for f in [*FEATURES, name]
    ]
    return pd.DataFrame(rows).assign(level=lambda t: t["psi"].map(level))


def outcome_table(new, bundle):
    """Predicted against actual, per quarter. Default rates count loans, returns are per dollar funded."""
    scored = new.join(score(bundle["models"][bundle["policy"]["model"]], new))
    rows = []
    for quarter, loans in by_quarter(scored):
        returns = mean_returns(loans["er"], loans)
        rows.append({
            "quarter": quarter,
            "loans": returns.pop("loans"),
            "predicted_default_rate": loans["p"].mean(),
            "actual_default_rate": loans["default_flag"].mean(),
            **returns,
        })  # fmt: skip
    return pd.DataFrame(rows)


def plot_psi(table, path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap

    grid = table.pivot(index="feature", columns="quarter", values="psi")
    grid = grid.loc[grid.max(axis=1).sort_values(ascending=False).index]
    blues = LinearSegmentedColormap.from_list("blues", ["#f2f7fd", "#257de0", "#0d3a6e"])
    fig, ax = plt.subplots(figsize=(2.8 + 1.2 * grid.shape[1], 6.5), layout="constrained")
    # The scale is fixed, so that charts of different years can be compared.
    image = ax.pcolormesh(grid, cmap=blues, vmin=0, vmax=0.3, edgecolors="white", linewidth=2)
    for (row, col), value in np.ndenumerate(grid.to_numpy()):
        mark = {"stable": "", "watch": "\nwatch", "warning": "\nwarning"}[level(value)]
        ax.text(col + 0.5, row + 0.5, f"{value:.3f}{mark}", ha="center", va="center",
                color="white" if value > 0.12 else "#333333")  # fmt: skip
    ax.set_xticks(np.arange(grid.shape[1]) + 0.5, grid.columns)
    ax.set_yticks(np.arange(grid.shape[0]) + 0.5, grid.index)
    ax.invert_yaxis()
    ax.tick_params(length=0, colors="#666666")
    ax.spines[:].set_visible(False)
    ax.set_title("Shift from the 2012-13 training loans (PSI)\nLargest shift first", loc="left")
    bar = fig.colorbar(image, ax=ax, ticks=[0, WATCH, WARNING, 0.3], extend="max", shrink=0.5)
    bar.ax.set_yticklabels(["0", "0.1 watch", "0.2 warning", "0.3"], color="#666666")
    bar.outline.set_visible(False)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main(model_path=ROOT / "models" / "bundle.joblib", out=ROOT / "results"):
    bundle = joblib.load(model_path)
    blocks = [load_block(b) for b in ["val_a", "val_b", "val_c"]]
    if (out / "final_2015.json").exists():  # 2015 joins only after the single final run
        blocks.append(read_block("test", "final_2015"))
    new = pd.concat(blocks, ignore_index=True)
    table, outcomes = psi_table(load_block("train"), new, bundle), outcome_table(new, bundle)
    out.mkdir(exist_ok=True)
    table.to_csv(out / "drift_psi.csv", index=False, float_format="%.6f")
    outcomes.to_csv(out / "drift_outcomes.csv", index=False, float_format="%.6f")
    plot_psi(table, out / "drift_psi.png")
    print(table.pivot(index="feature", columns="quarter", values="psi").round(4).to_string())
    print(table["level"].value_counts().to_dict())
    print(outcomes.round(4).to_string(index=False))


if __name__ == "__main__":
    main()
