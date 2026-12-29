"""Credit decision API: uvicorn api.main:app

Checks one application, then scores it with the same decide_loans the batch reports use.
It needs only the model file: no database. Applicant data is never logged or echoed in errors.
"""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import joblib
import pandas as pd
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from src.db import ROOT
from src.decide import decide_loans
from src.explain import top_reasons

EXAMPLE = {
    "loan_amnt": 12000, "annual_inc": 65000, "dti": 18.5, "fico": 692, "emp_length_yrs": 4,
    "home_ownership": "RENT", "purpose": "debt_consolidation", "inq_last_6mths": 1, "revol_util": 54.3,
    "credit_history_months": 162,
}  # fmt: skip


class Application(BaseModel):
    """Limits are wide enough for every 2012-2014 loan (ranges in brackets) and refuse likely typing errors."""

    # strict: "700" and true are not numbers. Unknown fields are refused, so a misspelt optional field
    # cannot pass silently as "missing".
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, json_schema_extra={"examples": [EXAMPLE]}
    )

    # The amounts LendingClub offered. The model has seen nothing outside them.
    loan_amnt: Annotated[float, Field(ge=1_000, le=35_000, description="Dollars [1,000 to 35,000]")]
    # Under $1,000 a year is usually income typed in thousands, or per month.
    annual_inc: Annotated[float, Field(ge=1_000, le=10_000_000, description="Dollars a year [3,000 to 7.5M]")]
    fico: Annotated[float, Field(ge=300, le=850, description="FICO's own scale [662 to 847.5]")]
    home_ownership: Literal["MORTGAGE", "OWN", "RENT", "OTHER"]
    purpose: Literal[
        "car", "credit_card", "debt_consolidation", "home_improvement", "house", "major_purchase", "medical",
        "moving", "other", "renewable_energy", "small_business", "vacation", "wedding",
    ]  # fmt: skip
    # Same upper limit as the check on loans_clean.
    credit_history_months: Annotated[float, Field(ge=0, le=1200, multiple_of=1, description="[36 to 793]")]

    # Required, because no training loan lacked these two. For a blank the model would only be guessing.
    # 100 means debt payments take the whole income. It also refuses 999, the file's code for "unknown".
    dti: Annotated[float, Field(ge=0, le=100, description="Percent [0 to 39.99]")]
    inq_last_6mths: Annotated[float, Field(ge=0, le=50, multiple_of=1, description="[0 to 8]")]

    # These two may be null or left out, as they were for some training loans.
    emp_length_yrs: Annotated[
        float | None, Field(ge=0, le=10, multiple_of=1, description="0 = under a year, 10 = ten or more")
    ] = None
    # Above 100 is real: a balance can exceed the credit limit.
    revol_util: Annotated[float | None, Field(ge=0, le=1000, description="Percent [0 to 892.3]")] = None


class Reason(BaseModel):
    feature: str
    value: float | str | None
    effect: FiniteFloat  # log-odds of default, before calibration


class Prediction(BaseModel):
    model_config = ConfigDict(protected_namespaces=())  # allows the name model_version

    default_probability: FiniteFloat
    decision: Literal["approve", "review", "reject"]
    expected_profit: FiniteFloat
    top_reasons: list[Reason]
    model_version: str


def score_one(bundle, application):
    row = application.model_dump()
    row["fico_mid"] = row.pop("fico")
    row["loan_to_income"] = row["loan_amnt"] / row["annual_inc"]
    df = pd.DataFrame([row])
    result = decide_loans(bundle, df).iloc[0]
    return Prediction(
        default_probability=result["p"],
        decision=result["decision"],
        expected_profit=result["expected_profit"],
        top_reasons=top_reasons(bundle["models"][bundle["policy"]["model"]], df),
        model_version=bundle["model_version"],
    )


@asynccontextmanager
async def lifespan(app):
    path = Path(os.environ.get("MODEL_PATH") or ROOT / "models" / "bundle.joblib")
    if not path.is_file():
        raise RuntimeError(f"No model at {path}. Run python -m src.decide, or set MODEL_PATH.")
    app.state.bundle = joblib.load(path)
    score_one(app.state.bundle, Application(**EXAMPLE))  # a broken bundle stops the start, not a request
    yield


app = FastAPI(title="Credit risk API", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, error):
    # The default reply repeats the input. That echoes applicant data, and crashes when the input is NaN.
    detail = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in error.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/docs")


@app.get("/health")
def health(request: Request):
    return {"status": "ok", "model_version": request.app.state.bundle["model_version"]}


@app.post("/predict")
def predict(application: Application, request: Request) -> Prediction:
    return score_one(request.app.state.bundle, application)
