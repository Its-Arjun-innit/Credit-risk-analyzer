"""Why the XGBoost model gave a score. python -m src.explain writes the overall importance chart.

Effects are SHAP values from XGBoost itself, in log-odds before calibration. Calibration only
stretches and shifts that scale (a > 0), so it never changes the sign or the order of the reasons.
"""

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb

from src.db import ROOT
from src.features import CATEGORICAL, FEATURES, NUMERIC, load_block
from src.train import select

SAMPLE = 10_000
LABELS = {
    "loan_amnt": "Loan amount",
    "annual_inc": "Annual income",
    "dti": "Debt-to-income ratio",
    "fico_mid": "FICO score",
    "emp_length_yrs": "Employment length, years",
    "home_ownership": "Home ownership",
    "purpose": "Loan purpose",
    "inq_last_6mths": "Credit inquiries, last 6 months",
    "revol_util": "Revolving credit used",
    "credit_history_months": "Length of credit history",
    "loan_to_income": "Loan amount / income",
}


def contributions(M, df):
    """SHAP values, one row per loan and one column per feature."""
    prep, model = M["pipeline"].named_steps["prep"], M["pipeline"].named_steps["model"]
    X = xgb.DMatrix(prep.transform(select(df)))
    shap_values = model.get_booster().predict(X, pred_contribs=True)[:, :-1]  # the last column is the base value

    # The matrix holds the numeric columns, then one column per category. Name each by its feature and add up.
    categories = prep.named_transformers_["cat"].categories_
    owner = NUMERIC + [f for f, values in zip(CATEGORICAL, categories, strict=True) for _ in values]
    return pd.DataFrame({f: shap_values[:, np.array(owner) == f].sum(axis=1) for f in FEATURES}, index=df.index)


def top_reasons(M, row_df, n=3):
    """Up to n features that raise this one loan's risk, largest first."""
    if len(row_df) != 1:
        raise ValueError("top_reasons explains one loan at a time")
    effects = contributions(M, row_df).iloc[0].sort_values(ascending=False, kind="stable")
    reasons = []
    for feature, effect in effects[effects > 0].head(n).items():
        value = row_df[feature].iloc[0]
        if pd.isna(value):
            value = None
        elif feature in NUMERIC:
            value = float(value)
        reasons.append({"feature": feature, "value": value, "effect": float(effect)})
    return reasons


def plot(importance, n_loans, path):
    import matplotlib  # here, so that the API image does not need it

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7.5, 5), layout="constrained")
    bars = ax.barh([LABELS[f] for f in importance.index], importance, color="#257de0", height=0.65)
    ax.bar_label(bars, fmt="%.3f", padding=4, color="#666666")
    ax.invert_yaxis()
    ax.margins(x=0.1)
    ax.set_xlabel("Mean absolute SHAP value (log-odds of default)")
    ax.set_title(f"What moves the XGBoost score most\n{n_loans:,} loans issued Sep to Dec 2014", loc="left")
    ax.grid(axis="x", color="#e7e7e7", lw=0.8)
    ax.set_axisbelow(True)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color("#c2c2c2")
    ax.tick_params(axis="y", length=0)
    ax.tick_params(axis="x", colors="#666666")
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main(model_path=ROOT / "models" / "bundle.joblib", out=ROOT / "results"):
    M = joblib.load(model_path)["models"]["xgb"]
    df = load_block("val_c")
    df = df.sample(min(SAMPLE, len(df)), random_state=42)
    importance = contributions(M, df).abs().mean().sort_values(ascending=False)
    out.mkdir(exist_ok=True)
    importance.rename_axis("feature").rename("mean_abs_shap").to_csv(
        out / "shap_importance.csv", float_format="%.6f"
    )
    plot(importance, len(df), out / "shap_importance.png")
    print(importance.round(4).to_string())


if __name__ == "__main__":
    main()
