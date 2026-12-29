from datetime import date, timedelta
from itertools import pairwise

import joblib
import numpy as np
import pandas as pd
import pytest

from src import evaluate, train
from src.features import BLOCKS, CATEGORICAL, FEATURES, NUMERIC, load_block
from tests.make_sample import make


def frame(n=12000):
    """Synthetic loans with the spec's features, still carrying every raw column a model must not use."""
    raw = make(n)
    df = raw[raw["term"].eq(" 36 months") & raw["loan_status"].isin(["Fully Paid", "Charged Off"])].copy()
    issue = pd.to_datetime(df["issue_d"], format="%b-%Y")
    first = pd.to_datetime(df["earliest_cr_line"], format="%b-%Y")
    years = df["emp_length"].str.replace("< 1", "0").str.extract(r"(\d+)")[0]
    df = df.assign(
        id=df["id"].astype(int),
        default_flag=df["loan_status"].eq("Charged Off").astype(int),
        issue_d=issue.dt.date,
        fico_mid=(df["fico_range_low"] + df["fico_range_high"]) / 2,
        emp_length_yrs=years.astype(float),
        home_ownership=df["home_ownership"].replace({"ANY": "OTHER", "NONE": "OTHER"}),
        credit_history_months=(issue.dt.year - first.dt.year) * 12 + issue.dt.month - first.dt.month,
        loan_to_income=df["loan_amnt"] / df["annual_inc"],
        actual_profit=df["total_pymnt"] - df["funded_amnt"] - df["collection_recovery_fee"],
    )
    df[NUMERIC] = df[NUMERIC].astype(float)
    return df.reset_index(drop=True)


@pytest.fixture(scope="module")
def blocks():
    df = frame()
    return {b: df[df["issue_d"].between(*BLOCKS[b])].reset_index(drop=True) for b in BLOCKS if b != "test"}


def quick_fit(b):
    return train.fit(b["train"], b["val_a"], b["val_b"], n_search=2, max_trees=40)[0]


@pytest.fixture(scope="module")
def candidate(blocks):
    return quick_fit(blocks)


def test_feature_list_matches_spec():
    assert FEATURES == [
        "loan_amnt", "annual_inc", "dti", "fico_mid", "emp_length_yrs", "home_ownership", "purpose",
        "inq_last_6mths", "revol_util", "credit_history_months", "loan_to_income",
    ]  # fmt: skip
    assert CATEGORICAL == ["home_ownership", "purpose"]
    assert sorted(CATEGORICAL + NUMERIC) == sorted(FEATURES)


def test_blocks_are_exact_and_contiguous():
    assert BLOCKS == {
        "train": (date(2012, 1, 1), date(2013, 12, 31)),
        "val_a": (date(2014, 1, 1), date(2014, 4, 30)),
        "val_b": (date(2014, 5, 1), date(2014, 8, 31)),
        "val_c": (date(2014, 9, 1), date(2014, 12, 31)),
        "test": (date(2015, 1, 1), date(2015, 12, 31)),
    }
    spans = list(BLOCKS.values())
    assert all(b[0] == a[1] + timedelta(days=1) for a, b in pairwise(spans))


def test_test_block_is_locked():
    with pytest.raises(ValueError, match="test"):
        load_block("test")


@pytest.mark.parametrize("name", ["xgb", "lr"])
def test_forbidden_columns_and_column_order_do_not_matter(candidate, blocks, name):
    M, df = candidate["models"][name], blocks["val_c"]
    assert list(M["pipeline"].feature_names_in_) == FEATURES == candidate["features"]
    changed = df[df.columns[::-1]].copy()
    forbidden = [c for c in df.columns if c not in FEATURES]
    assert {"int_rate", "grade", "total_pymnt", "default_flag"} <= set(forbidden)
    changed[forbidden] = "junk"
    np.testing.assert_array_equal(train.predict_pd(M, df), train.predict_pd(M, changed))
    np.testing.assert_array_equal(train.predict_pd(M, df), train.predict_pd(M, df[FEATURES]))


@pytest.mark.parametrize("name", ["xgb", "lr"])
def test_calibration_keeps_rank_order(candidate, blocks, name):
    M = candidate["models"][name]
    raw = train.raw_pd(M["pipeline"], blocks["val_c"])
    p = train.predict_pd(M, blocks["val_c"])
    order = np.argsort(raw, kind="stable")
    assert M["calibrator"]["a"] > 0
    assert (np.diff(p[order]) >= 0).all()
    np.testing.assert_allclose(
        p, 1 / (1 + np.exp(-(M["calibrator"]["a"] * np.log(raw / (1 - raw)) + M["calibrator"]["b"]))))  # fmt: skip


def test_calibrator_recovers_a_known_distortion():
    r = np.random.default_rng(0)
    p = r.uniform(0.02, 0.6, 200_000)
    y = r.random(p.size) < train.apply_calibrator(p, {"a": 0.7, "b": -0.4})
    cal = train.fit_calibrator(p, y)
    assert cal["a"] == pytest.approx(0.7, abs=0.03) and cal["b"] == pytest.approx(-0.4, abs=0.03)


@pytest.mark.parametrize("name", ["xgb", "lr"])
def test_missing_and_unseen_values_score(candidate, blocks, name):
    good = blocks["val_c"].loc[0, FEATURES].to_dict()
    rows = [good, dict.fromkeys(FEATURES), {**good, "purpose": "never seen", "home_ownership": "never seen"}]
    rows += [{**good, f: None} for f in FEATURES]
    # One row at a time as the API does, then all at once as a batch does.
    single = np.concatenate([train.predict_pd(candidate["models"][name], pd.DataFrame([r])) for r in rows])
    batch = train.predict_pd(candidate["models"][name], pd.DataFrame(rows))
    assert np.isfinite(single).all() and ((single > 0) & (single < 1)).all()
    np.testing.assert_allclose(single, batch)


def test_val_b_only_moves_the_calibrator(candidate, blocks):
    """Fitted models must not depend on val_b. val_c is not even an argument of fit."""
    flipped = {**blocks, "val_b": blocks["val_b"].iloc[: len(blocks["val_b"]) // 2]}
    other = quick_fit(flipped)
    for name in ["xgb", "lr"]:
        a, b = candidate["models"][name], other["models"][name]
        np.testing.assert_array_equal(train.raw_pd(a["pipeline"], blocks["val_c"]),
                                      train.raw_pd(b["pipeline"], blocks["val_c"]))  # fmt: skip
        assert a["calibrator"] != b["calibrator"]


@pytest.mark.parametrize("name", ["xgb", "lr"])
def test_final_model_is_the_best_trial_fitted_on_train_only(blocks, name):
    fitted, trials = train.fit(blocks["train"], blocks["val_a"], blocks["val_b"], n_search=3, max_trees=40)
    best = dict(min(trials[name], key=lambda t: t["val_a_log_loss"]))
    best.pop("val_a_log_loss")
    y = blocks["train"]["default_flag"]
    expected = {"xgb": train.xgb_pipeline, "lr": train.lr_pipeline}[name](**best)
    expected.fit(train.select(blocks["train"]), y)
    actual = train.raw_pd(fitted["models"][name]["pipeline"], blocks["train"])
    np.testing.assert_allclose(actual, train.raw_pd(expected, blocks["train"]))
    # Class weights or resampling would push the average prediction far above the default rate.
    assert actual.mean() == pytest.approx(y.mean(), abs=0.02)


def test_evaluate_scores_val_c_only(blocks, candidate, monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr("src.features.load_block", lambda b: seen.append(b) or blocks[b])
    joblib.dump(candidate, tmp_path / "c.joblib")
    evaluate.main(tmp_path / "c.joblib", tmp_path / "out")
    assert seen == ["val_c"] and (tmp_path / "out/val_c_metrics.csv").exists()


def test_main_loads_only_the_blocks_it_may_use(blocks, candidate, monkeypatch, tmp_path):
    seen, logged = [], []
    trials = {name: [{"val_a_log_loss": 0}] for name in ["xgb", "lr"]}
    monkeypatch.setattr(train, "load_block", lambda b: seen.append(b) or blocks[b])
    monkeypatch.setattr(train, "fit", lambda *b: (candidate, trials))
    monkeypatch.setattr(train, "log_runs", lambda *a: logged.append(a))
    train.main(tmp_path / "candidate.joblib")
    assert seen == ["train", "val_a", "val_b"] and logged


@pytest.mark.parametrize("name", ["xgb", "lr"])
def test_oof_covers_train_once_and_is_out_of_fold(candidate, blocks, name):
    oof, tr = candidate["oof"][name], blocks["train"]
    assert list(oof.columns) == ["id", "p", "default_flag", "actual_profit", "funded_amnt"]
    assert oof["id"].tolist() == tr["id"].tolist() and oof["p"].between(0, 1).all()
    in_sample = train.predict_pd(candidate["models"][name], tr)
    y = tr["default_flag"]
    assert evaluate.metrics(y, oof["p"])["roc_auc"] < evaluate.metrics(y, in_sample)["roc_auc"]


def test_metrics_and_leakage_warning(capsys):
    y, p = np.array([0, 0, 1, 1]), np.array([0.1, 0.4, 0.35, 0.8])
    m = evaluate.metrics(y, p)
    assert m["roc_auc"] == pytest.approx(0.75) and m["pr_auc"] == pytest.approx(5 / 6)
    assert m["ks"] == pytest.approx(0.5) and m["brier"] == pytest.approx(0.158125)
    evaluate.score_table(y, {"xgb": p}, ["A", "C", "B", "D"])
    assert "WARNING" not in capsys.readouterr().err
    table = evaluate.score_table(y, {"xgb": y.astype(float)}, ["A", "C", "B", "D"])
    assert "WARNING: xgb" in capsys.readouterr().err
    assert table.loc["grade", ["ks", "brier"]].isna().all()
