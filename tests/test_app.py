"""The demo page, run without a browser and with the HTTP call replaced."""

import pytest
import requests
from streamlit.testing.v1 import AppTest

from api.main import Application
from src.db import ROOT

ANSWER = {
    "default_probability": 0.254, "decision": "review", "expected_profit": -1758.6, "model_version": "v",
    "top_reasons": [{"feature": "loan_to_income", "value": 0.3846, "effect": 0.28},
                    {"feature": "annual_inc", "value": 30000.0, "effect": 0.2},
                    {"feature": "revol_util", "value": None, "effect": 0.1}],
}  # fmt: skip


@pytest.fixture
def page(monkeypatch):
    """page(reply) opens the page. reply is (status, body), or an exception to raise. Requests land in page.sent."""

    def open_page(reply):
        def post(url, json, timeout):
            open_page.sent.append((url, json))
            if isinstance(reply, Exception):
                raise reply
            r = requests.Response()
            r.status_code, body = reply
            r._content = body if isinstance(body, bytes) else requests.compat.json.dumps(body).encode()
            return r

        monkeypatch.setattr(requests, "post", post)
        return AppTest.from_file(ROOT / "app/main.py", default_timeout=20).run()

    open_page.sent = []
    monkeypatch.delenv("API_URL", raising=False)
    return open_page


def click(at, label):
    next(b for b in at.button if b.label == label).click().run()
    assert not at.exception
    return "\n".join(m.value for m in at.markdown)


def test_normal_decision(page):
    at = page((200, ANSWER))
    assert not at.exception and page.sent == []  # nothing is sent before the button is pressed
    text = click(at, "Check this application")

    ((url, sent),) = page.sent
    assert url == "https://credit-risk-analyzer-seven.vercel.app/predict"  # the hosted page has no settings
    assert sent["credit_history_months"] == 162  # asked in years
    Application(**sent)  # raises if the page and the API disagree on a name, type or limit

    assert [s.value for s in at.subheader] == ["Decision: Send to a person"]
    assert [m.value for m in at.metric] == ["25.4%", "-\\$1,759"]
    assert "Size of the loan: 38% of yearly income" in text
    assert "Yearly income: \\$30,000" in text
    assert "Credit card use: not known" in text
    assert "which the decision is based on" in text
    assert "demonstration, not lending advice" in text and "The estimate runs high" in text


def test_unknown_fields_are_sent_as_null(page):
    at = page((200, ANSWER))
    at.number_input(key="revol_util").set_value(None)
    at.selectbox(key="emp_length_yrs").set_value(None)
    click(at, "Check this application")
    ((_, sent),) = page.sent
    assert sent["revol_util"] is None and sent["emp_length_yrs"] is None and sent["dti"] == 18.5
    Application(**sent)


def test_an_emptied_required_box_is_not_guessed(page):
    """It used to become the lowest value: a FICO score of 300, or a loan of $1,000."""
    at = page((200, ANSWER))
    at.number_input(key="fico").set_value(None)
    at.number_input(key="credit_history_years").set_value(None)
    click(at, "Check this application")
    assert page.sent == []
    assert at.error[0].value == "Please fill in: FICO credit score, Years of credit history."


@pytest.mark.parametrize("name", ["Strong credit", "Tight budget", "Small business loan", "Missing details"])
def test_examples_are_valid_and_checked_in_one_click(page, name):
    at = page((200, ANSWER))
    assert f"{name}: **Send to a person**" in click(at, name)
    Application(**page.sent[0][1])


@pytest.mark.parametrize("reply, message", [
    (requests.ConnectionError("http://secret"), "can't be reached"),
    (requests.ReadTimeout(), "took too long"),
    ((500, b"Internal Server Error"), "gave no usable answer"),
    ((200, b"<html>"), "gave no usable answer"),
    ((200, {"decision": "approve"}), "gave no usable answer"),
    ((422, {"detail": [{"loc": ["body", "fico"], "msg": "Input should be less than or equal to 850", "type": "x"}]}),
     "FICO credit score: Input should be less than or equal to 850"),
])  # fmt: skip
def test_failures_give_a_plain_message(page, reply, message):
    at = page(reply)
    click(at, "Check this application")
    (error,) = at.error
    assert message in error.value and "http" not in error.value
    assert not at.metric and not at.subheader
