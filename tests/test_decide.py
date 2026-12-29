import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from src import decide, profit, train
from src.features import BLOCKS, FEATURES
from tests.test_model import frame, quick_fit


@pytest.fixture(scope="module")
def fitted():
    df = frame()
    blocks = {b: df[df["issue_d"].between(*BLOCKS[b])].reset_index(drop=True) for b in BLOCKS if b != "test"}
    candidate = quick_fit(blocks)
    return candidate, blocks, decide.make_bundle(candidate, blocks["val_c"])


class DtiModel:
    """A stand-in for a fitted pipeline: the probability of default is dti / 100."""

    def predict_proba(self, X):
        return np.column_stack([1 - X["dti"] / 100, X["dti"] / 100])


def test_hand_checked_decisions():
    # g = 0.2 and l = 0.4 everywhere, so ER = 0.2 * (1 - p) - 0.4 * p = 0.2 - 0.6p.
    M = {"pipeline": DtiModel(), "calibrator": {"a": 1.0, "b": 0.0},
         "economics": {"p_mid": [0.1] * 5, "g": [0.2] * 5, "l": [0.4] * 5}}  # fmt: skip
    bundle = {"models": {"xgb": M},
              "policy": {"model": "xgb", "cutoff": 0.05, "review_lo": 0.01, "review_hi": 0.09}}  # fmt: skip
    loans = pd.DataFrame(1.0, index=[7, 3, 9, 5], columns=FEATURES)  # an index that is not 0, 1, 2, 3
    loans["dti"] = [5, 20, 30, 40]
    loans["loan_amnt"] = [1000, 2000, 3000, 4000]
    result = decide.decide_loans(bundle, loans)
    assert result["decision"].tolist() == ["approve", "review", "review", "reject"]
    np.testing.assert_allclose(result["p"], [0.05, 0.20, 0.30, 0.40])
    np.testing.assert_allclose(result["er"], [0.17, 0.08, 0.02, -0.04])
    np.testing.assert_allclose(result["expected_profit"], [170, 160, 60, -160])
    assert result.index.tolist() == [7, 3, 9, 5]


@pytest.mark.parametrize("name", ["xgb", "lr"])
def test_score_equals_the_separate_steps(fitted, name):
    _, blocks, bundle = fitted
    M, df = bundle["models"][name], blocks["val_c"]
    p = train.predict_pd(M, df)
    scored = decide.score(M, df)
    np.testing.assert_array_equal(scored["p"], p)
    np.testing.assert_array_equal(scored["er"], profit.expected_return(p, M["economics"]))
    one = decide.score(M, df.iloc[[5]])  # one row, as the API sends
    np.testing.assert_allclose(one, scored.iloc[[5]])


def test_bundle_has_the_spec_layout_and_no_loans(fitted):
    candidate, blocks, bundle = fitted
    assert set(bundle) == {"model_version", "features", "models", "policy"}
    for name, M in bundle["models"].items():
        assert set(M) == {"pipeline", "calibrator", "economics"}
        oof = candidate["oof"][name]
        assert M["economics"] == profit.fit_economics(
            oof["p"], oof["default_flag"], oof["actual_profit"], oof["funded_amnt"])  # fmt: skip
    policy, decided = bundle["policy"], decide.decide_loans(bundle, blocks["val_c"])
    assert (decided["er"] >= policy["cutoff"]).mean() == pytest.approx(0.85, abs=0.005)
    assert (decided["decision"] == "reject").mean() == pytest.approx(0.10, abs=0.01)
    assert (decided["decision"] == "review").mean() == pytest.approx(0.10, abs=0.01)


def test_every_rule_funds_k_loans_and_only_xgb_loses_its_reviews(fitted):
    _, blocks, bundle = fitted
    df = blocks["val_c"]
    tables = decide.profit_tables(bundle, df)
    tables = tables.set_index(["comparison", "reviewed_loans", "rule"])["loans"].sort_index()
    k = round(0.7 * len(df))
    np.testing.assert_allclose(tables["headline: 70% of loans", "follow the cutoff"], k)
    followed, zero = tables[decide.APP_CUTOFF, "follow the cutoff"], tables[decide.APP_CUTOFF, "earn zero"]
    decided = decide.decide_loans(bundle, df)
    above = decided["er"] >= bundle["policy"]["cutoff"]
    np.testing.assert_allclose(followed, above.sum())
    assert zero["xgb"] == (above & (decided["decision"] != "review")).sum()
    np.testing.assert_allclose(zero.drop("xgb"), followed.drop("xgb"))


def test_curve_ends_with_every_rule_funding_everything(fitted):
    _, blocks, bundle = fitted
    curve = decide.profit_curve(bundle, blocks["val_c"])
    assert len(curve) == 20
    np.testing.assert_allclose(curve.iloc[-1, 1:].astype(float), blocks["val_c"]["actual_profit"].sum())


def test_import_needs_no_mlflow_and_no_database():
    code = (
        "import psycopg, sys\n"
        "psycopg.connect = lambda *a, **k: sys.exit('connected on import')\n"
        "import src.decide\n"
        "assert 'mlflow' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", code], cwd=decide.ROOT, check=True)
