import json
import re

import joblib
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api.main import EXAMPLE, app
from src import train
from src.db import ROOT
from src.decide import decide_loans, score
from src.explain import contributions, top_reasons
from src.features import BLOCKS, CATEGORICAL, FEATURES
from src.profit import fit_economics, review_limits
from tests.test_model import frame

NULLABLE = ["emp_length_yrs", "revol_util"]


@pytest.fixture(scope="module")
def loans():
    df = frame()
    return {b: df[df["issue_d"].between(*BLOCKS[b])].reset_index(drop=True) for b in BLOCKS if b != "test"}


@pytest.fixture(scope="module")
def bundle(loans):
    """A small synthetic bundle in the spec's layout. The cutoff is the median, so every decision occurs."""
    fitted = train.fit(loans["train"], loans["val_a"], loans["val_b"], n_search=1, max_trees=40)[0]
    for name, M in fitted["models"].items():
        oof = fitted["oof"][name]
        M["economics"] = fit_economics(oof["p"], oof["default_flag"], oof["actual_profit"], oof["funded_amnt"])
    repay = 1 - score(fitted["models"]["xgb"], loans["val_c"])["p"]
    cutoff = float(repay.median())
    lo, hi = review_limits(repay, cutoff)
    policy = {"model": "xgb", "cutoff": cutoff, "review_lo": lo, "review_hi": hi}
    return {"model_version": "synthetic-v1", "features": FEATURES, "models": fitted["models"], "policy": policy}


def start(bundle, folder, monkeypatch):
    joblib.dump(bundle, folder / "bundle.joblib")
    monkeypatch.setenv("MODEL_PATH", str(folder / "bundle.joblib"))
    return TestClient(app)


@pytest.fixture
def client(bundle, tmp_path, monkeypatch):
    with start(bundle, tmp_path, monkeypatch) as c:
        yield c


def test_health_and_normal_request(client):
    assert client.get("/health").json() == {"status": "ok", "model_version": "synthetic-v1"}
    r = client.post("/predict", json=EXAMPLE)
    body = r.json()
    assert r.status_code == 200
    assert list(body) == ["default_probability", "decision", "expected_profit", "top_reasons", "model_version"]
    assert 0 < body["default_probability"] < 1 and body["decision"] in {"approve", "review", "reject"}
    effects = [reason["effect"] for reason in body["top_reasons"]]
    assert len(effects) <= 3 and all(e > 0 for e in effects) and effects == sorted(effects, reverse=True)


@pytest.mark.parametrize("field", NULLABLE)
def test_nullable_fields_may_be_null_or_left_out(client, field):
    null = client.post("/predict", json={**EXAMPLE, field: None})
    omitted = client.post("/predict", json={k: v for k, v in EXAMPLE.items() if k != field})
    assert null.status_code == omitted.status_code == 200 and null.json() == omitted.json()


@pytest.mark.parametrize("field", [f for f in EXAMPLE if f not in NULLABLE])
def test_other_fields_are_required(client, field):
    assert client.post("/predict", json={k: v for k, v in EXAMPLE.items() if k != field}).status_code == 422
    assert client.post("/predict", json={**EXAMPLE, field: None}).status_code == 422


@pytest.mark.parametrize("field, value", [
    ("loan_amnt", 0), ("loan_amnt", -5000), ("loan_amnt", 1e9), ("loan_amnt", "12000"), ("loan_amnt", True),
    ("annual_inc", 0), ("annual_inc", -1), ("annual_inc", 65), ("annual_inc", 1e12),
    ("fico", 299), ("fico", 851), ("dti", -1), ("dti", 999), ("emp_length_yrs", -1), ("emp_length_yrs", 2.5),
    ("inq_last_6mths", -1), ("revol_util", -0.1), ("credit_history_months", -1),
    ("home_ownership", "CASTLE"), ("purpose", "yacht"), ("grade", "A"), ("loan_to_income", 0.1),
    *[(f, v) for f in ["annual_inc", "dti", "fico"] for v in [float("nan"), float("inf"), float("-inf")]],
])  # fmt: skip
def test_impossible_values_and_extra_fields_are_refused(client, field, value):
    # json.dumps writes NaN and Infinity, which the client's own json= argument refuses to send.
    body = json.dumps({**EXAMPLE, field: value})
    r = client.post("/predict", content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 422
    (error,) = r.json()["detail"]
    assert error["loc"] == ["body", field] and error["msg"]
    assert set(error) == {"loc", "msg", "type"}  # the applicant's data is not repeated


@pytest.mark.parametrize("field, value", [
    ("loan_amnt", 1000), ("loan_amnt", 35000), ("annual_inc", 3000), ("annual_inc", 7_500_000), ("dti", 0),
    ("dti", 39.99), ("fico", 662), ("fico", 847.5), ("emp_length_yrs", 0), ("emp_length_yrs", 10),
    ("inq_last_6mths", 8), ("revol_util", 892.3), ("credit_history_months", 36), ("credit_history_months", 793),
])  # fmt: skip
def test_extremes_of_the_real_data_are_accepted(client, field, value):
    assert client.post("/predict", json={**EXAMPLE, field: value}).status_code == 200


def test_api_equals_batch(client, bundle, loans):
    df = loans["val_c"].head(150)
    assert df[NULLABLE].isna().any().any()
    batch = decide_loans(bundle, df)
    assert set(batch["decision"]) == {"approve", "review", "reject"}
    for i, row in df.rename(columns={"fico_mid": "fico"})[list(EXAMPLE)].iterrows():
        sent = {k: None if pd.isna(v) else v for k, v in row.items()}
        got = client.post("/predict", json=sent).json()
        assert got["decision"] == batch.loc[i, "decision"]
        assert got["default_probability"] == pytest.approx(batch.loc[i, "p"], rel=1e-12)
        assert got["expected_profit"] == pytest.approx(batch.loc[i, "expected_profit"], rel=1e-12)


def test_infinite_cutoff_still_gives_valid_json(bundle, tmp_path, monkeypatch):
    nobody = {**bundle, "policy": {**bundle["policy"], "cutoff": float("inf")}}
    with start(nobody, tmp_path, monkeypatch) as c:
        r = c.post("/predict", json=EXAMPLE)
    assert r.status_code == 200 and r.json()["decision"] != "approve"
    assert "Infinity" not in r.text and None not in r.json().values()


def test_missing_model_stops_the_start(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_PATH", str(tmp_path / "nothing.joblib"))
    with pytest.raises(RuntimeError, match="No model at"), TestClient(app):
        pass


def test_reasons_agree_with_the_shap_library(bundle, loans):
    import shap

    M, df = bundle["models"]["xgb"], loans["val_c"].head(200)
    prep, model = M["pipeline"].named_steps["prep"], M["pipeline"].named_steps["model"]
    names = prep.get_feature_names_out()
    values = pd.DataFrame(shap.TreeExplainer(model).shap_values(prep.transform(train.select(df))), columns=names)
    expected = pd.DataFrame({
        f: values[[n for n in names if n == f"num__{f}" or (f in CATEGORICAL and n.startswith(f"cat__{f}_"))]].sum(axis=1)
        for f in FEATURES
    })  # fmt: skip
    ours = contributions(M, df)
    np.testing.assert_allclose(ours, expected, atol=1e-4)
    assert (expected[CATEGORICAL].abs().max() > 0).any()

    for i in range(20):
        raising = expected.loc[i][expected.loc[i] > 1e-3].nlargest(3)
        got = top_reasons(M, df.iloc[[i]])
        assert [r["feature"] for r in got][: len(raising)] == list(raising.index)


def test_image_uses_the_locked_xgboost():
    pins = [re.search(rf"^{name}==(\S+)", (ROOT / path).read_text(), re.MULTILINE)[1]
            for name, path in [("xgboost", "requirements.lock"), ("xgboost-cpu", "api/requirements.txt")]]  # fmt: skip
    assert pins[0] == pins[1]
