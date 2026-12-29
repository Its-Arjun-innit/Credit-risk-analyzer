"""Fit and calibrate both models: python -m src.train

train fits the models, val_a tunes them, val_b calibrates them. val_c is never loaded here.
"""

import os
import tempfile
from pathlib import Path

import joblib
import numpy as np
from scipy.special import expit, logit
from scipy.stats import loguniform, randint, uniform
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
from sklearn.model_selection import ParameterSampler, StratifiedKFold, cross_val_predict
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBClassifier

from src.db import ROOT
from src.evaluate import metrics
from src.features import CATEGORICAL, FEATURES, NUMERIC, load_block

SEED = 42
THREADS = 12
C_VALUES = [0.001, 0.01, 0.1, 1.0]
XGB_SPACE = {
    "learning_rate": loguniform(0.03, 0.15),
    "max_depth": randint(2, 7),
    "min_child_weight": loguniform(1, 100),
    "subsample": uniform(0.6, 0.4),
    "colsample_bytree": uniform(0.5, 0.5),
    "reg_lambda": loguniform(0.5, 50),
}


def select(df):
    """The allowlist, in order. Every fit and every prediction goes through here."""
    X = df[FEATURES].copy()
    X[NUMERIC] = X[NUMERIC].astype(float)  # None from JSON becomes NaN
    return X


def pipeline(numeric, model):
    # Dense output matters: XGBoost reads the zeros of a sparse matrix as missing.
    onehot = OneHotEncoder(handle_unknown="ignore", sparse_output=False)
    prep = ColumnTransformer([("num", numeric, NUMERIC), ("cat", onehot, CATEGORICAL)], sparse_threshold=0)
    return Pipeline([("prep", prep), ("model", model)])


def lr_pipeline(C):  # scikit-learn 1.10 renamed 1/C to alpha
    numeric = make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler())
    return pipeline(numeric, LogisticRegression(alpha=1 / C, max_iter=1000))


def xgb_pipeline(**params):
    return pipeline("passthrough", XGBClassifier(
        tree_method="hist", eval_metric="logloss", random_state=SEED, n_jobs=THREADS, **params))  # fmt: skip


def raw_pd(pipe, df):
    return pipe.predict_proba(select(df))[:, 1].astype(float)


def raw_logit(p):
    return logit(np.clip(p, 1e-7, 1 - 1e-7))


def fit_calibrator(p, y):
    """Platt scaling: an unpenalised logistic regression of the outcome on the model's logit."""
    fit = LogisticRegression(alpha=0).fit(raw_logit(p).reshape(-1, 1), y)
    a, b = float(fit.coef_[0, 0]), float(fit.intercept_[0])
    if a <= 0:
        raise ValueError(f"Calibration slope {a:.3f} would reverse the ranking: the model has no signal")
    return {"a": a, "b": b}


def apply_calibrator(p, cal):
    return expit(cal["a"] * raw_logit(p) + cal["b"])


def predict_pd(M, df):
    """Calibrated probability of default. Columns outside FEATURES are ignored."""
    return apply_calibrator(raw_pd(M["pipeline"], df), M["calibrator"])


def tune_lr(train, val_a):
    trials = []
    for C in C_VALUES:
        pipe = lr_pipeline(C).fit(select(train), train["default_flag"])
        trials.append({"C": C, "val_a_log_loss": log_loss(val_a["default_flag"], raw_pd(pipe, val_a))})
    return trials


def tune_xgb(train, val_a, n_search, max_trees):
    prep = xgb_pipeline().named_steps["prep"]
    X, X_a = prep.fit_transform(select(train)), prep.transform(select(val_a))
    trials = []
    for params in ParameterSampler(XGB_SPACE, n_search, random_state=SEED):
        params = {k: v if isinstance(v, int) else float(v) for k, v in params.items()}
        model = xgb_pipeline(n_estimators=max_trees, early_stopping_rounds=50, **params).named_steps["model"]
        model.fit(X, train["default_flag"], eval_set=[(X_a, val_a["default_flag"])], verbose=False)
        trials.append({**params, "n_estimators": model.best_iteration + 1, "val_a_log_loss": model.best_score})
    return trials


def fit(train, val_a, val_b, n_search=20, max_trees=2000):
    """Returns the candidate in the spec's layout, and the tuning trials for each model."""
    trials = {"xgb": tune_xgb(train, val_a, n_search, max_trees), "lr": tune_lr(train, val_a)}
    build = {"xgb": xgb_pipeline, "lr": lr_pipeline}
    X, y = select(train), train["default_flag"]
    folds = StratifiedKFold(5, shuffle=True, random_state=SEED)
    candidate = {"features": FEATURES, "models": {}, "oof": {}}
    for name, results in trials.items():
        best = min(results, key=lambda t: t["val_a_log_loss"])
        pipe = build[name](**{k: v for k, v in best.items() if k != "val_a_log_loss"})
        oof = cross_val_predict(clone(pipe), X, y, cv=folds, method="predict_proba")[:, 1].astype(float)
        pipe.fit(X, y)
        cal = fit_calibrator(raw_pd(pipe, val_b), val_b["default_flag"])
        candidate["models"][name] = {"pipeline": pipe, "calibrator": cal}
        candidate["oof"][name] = train[["id"]].assign(
            p=apply_calibrator(oof, cal),
            **{c: train[c] for c in ["default_flag", "actual_profit", "funded_amnt"]},
        )
    return candidate, trials


def log_runs(candidate, trials, tracking_uri):
    """One MLflow run per model. The model is a plain joblib file."""
    os.environ["MLFLOW_DISABLE_AGENT_HINT"] = "1"
    os.environ["MLFLOW_DISABLE_TELEMETRY"] = "true"
    import mlflow  # here, so that importing predict_pd in the API does not load MLflow

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment("credit-risk")
    for name, M in candidate["models"].items():
        best = min(trials[name], key=lambda t: t["val_a_log_loss"])
        oof = candidate["oof"][name]
        with mlflow.start_run(run_name=name), tempfile.TemporaryDirectory() as tmp:
            mlflow.log_params({k: v for k, v in best.items() if k != "val_a_log_loss"})
            mlflow.log_params({"seed": SEED, "n_trials": len(trials[name]), "n_train": len(oof)})
            mlflow.log_metric("val_a_log_loss", best["val_a_log_loss"])
            mlflow.log_metrics({f"calibrator_{k}": v for k, v in M["calibrator"].items()})
            mlflow.log_metrics({f"oof_{k}": v for k, v in metrics(oof["default_flag"], oof["p"]).items()})
            mlflow.log_dict({"trials": trials[name]}, "trials.json")
            path = Path(tmp) / f"{name}.joblib"
            joblib.dump(M, path)
            mlflow.log_artifact(str(path))


def main(out=ROOT / "models" / "candidate.joblib", tracking_uri="sqlite:///mlflow.db"):
    candidate, trials = fit(*(load_block(b) for b in ["train", "val_a", "val_b"]))
    out.parent.mkdir(exist_ok=True)
    joblib.dump(candidate, out)
    log_runs(candidate, trials, tracking_uri)
    for name, results in trials.items():
        print(name, min(results, key=lambda t: t["val_a_log_loss"]), candidate["models"][name]["calibrator"])
    print(f"saved {out}")


if __name__ == "__main__":
    main()
