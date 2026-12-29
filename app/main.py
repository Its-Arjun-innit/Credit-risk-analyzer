"""Demo page for the credit decision API: streamlit run app/main.py

It only asks the API and explains the answer. Applicant details are not stored or logged.
"""

import os

import requests
import streamlit as st

HOMES = {"RENT": "Renting", "MORTGAGE": "Own, with a mortgage", "OWN": "Own outright", "OTHER": "Other"}
PURPOSES = {
    "debt_consolidation": "Debt consolidation", "credit_card": "Paying off credit cards",
    "home_improvement": "Home improvement", "major_purchase": "Major purchase", "small_business": "Small business",
    "car": "Car", "medical": "Medical costs", "moving": "Moving home", "house": "Buying a house",
    "vacation": "Vacation", "wedding": "Wedding", "renewable_energy": "Renewable energy", "other": "Other",
}  # fmt: skip
JOB_YEARS = {None: "Unknown", 0: "Less than 1 year", 1: "1 year", **{n: f"{n} years" for n in range(2, 10)},
             10: "10 years or more"}  # fmt: skip

# Values as the form holds them: the API's fields, except credit history, which people know in years.
DEFAULTS = {
    "loan_amnt": 12000, "annual_inc": 65000, "purpose": "debt_consolidation", "home_ownership": "RENT",
    "fico": 692, "credit_history_years": 13.5, "emp_length_yrs": 4, "dti": 18.5, "revol_util": 54.0,
    "inq_last_6mths": 1,
}  # fmt: skip
EXAMPLES = {
    "Strong credit": {
        "loan_amnt": 10000, "annual_inc": 85000, "purpose": "credit_card", "home_ownership": "RENT",
        "fico": 745, "credit_history_years": 18.0, "emp_length_yrs": 8, "dti": 12.0, "revol_util": 28.0,
        "inq_last_6mths": 0,
    },
    "Tight budget": {
        "loan_amnt": 15000, "annual_inc": 45000, "purpose": "debt_consolidation", "home_ownership": "RENT",
        "fico": 667, "credit_history_years": 9.0, "emp_length_yrs": 3, "dti": 28.0, "revol_util": 78.0,
        "inq_last_6mths": 2,
    },
    "Small business loan": {
        "loan_amnt": 20000, "annual_inc": 29000, "purpose": "small_business", "home_ownership": "RENT",
        "fico": 678, "credit_history_years": 7.0, "emp_length_yrs": 2, "dti": 23.0, "revol_util": 42.0,
        "inq_last_6mths": 5,
    },
    "Missing details": {
        **DEFAULTS, "emp_length_yrs": None, "revol_util": None,
    },
}  # fmt: skip

DECISIONS = {
    "approve": ("Approve", "The chance of repayment is above the lender's cutoff."),
    "review": (
        "Send to a person",
        "Too close to the lender's cutoff to decide by rule, or unlike the loans the model learned from.",
    ),
    "reject": (
        "Reject",
        (
            "The chance of repayment is below the lender's cutoff. The riskiest loans are turned down "
            "even when a small profit is expected, because that estimate runs high."
        ),
    ),
}
LABELS = {
    "loan_amnt": "Loan amount", "annual_inc": "Yearly income", "purpose": "What the loan is for",
    "home_ownership": "Home", "fico": "FICO credit score", "credit_history_months": "Years of credit history",
    "emp_length_yrs": "Time in current job", "dti": "Monthly debt payments, % of income",
    "revol_util": "Credit card limit in use, %", "inq_last_6mths": "Credit applications, last 6 months",
}  # fmt: skip


# The public API. Set API_URL to use another one, such as http://127.0.0.1:8000 for a local copy.
LIVE_API = "https://credit-risk-analyzer-seven.vercel.app"


class ApiError(Exception):
    """A message that is safe and useful to show."""


def ask_api(payload):
    try:
        # A free host puts the API to sleep, and waking it can take a while.
        r = requests.post(os.environ.get("API_URL", LIVE_API) + "/predict", json=payload, timeout=60)
    except requests.Timeout:
        raise ApiError("The scoring service took too long to answer. Please try again.") from None
    except requests.RequestException:
        raise ApiError(
            "The scoring service can't be reached. It may still be starting: try again in a minute."
        ) from None
    try:
        body = r.json()
        if r.status_code == 422:
            lines = [f"- {LABELS.get(e['loc'][-1], e['loc'][-1])}: {e['msg']}" for e in body["detail"]]
            raise ApiError("The scoring service did not accept these values:\n\n" + "\n".join(lines))
        r.raise_for_status()
        return {
            "decision": DECISIONS[body["decision"]],
            "p": float(body["default_probability"]),
            "profit": float(body["expected_profit"]),
            "drivers": [describe(d["feature"], d["value"]) for d in body["top_reasons"]],
        }
    except (ValueError, KeyError, TypeError, IndexError, requests.RequestException):
        raise ApiError(
            "The scoring service had a problem and gave no usable answer. Please try again."
        ) from None


def describe(feature, value):
    """One risk driver in plain words. The names are the model's, so fico_mid and not fico."""
    if value is None:
        unknown = {"emp_length_yrs": "Time in current job", "revol_util": "Credit card use"}
        return f"{unknown.get(feature, feature)}: not known"
    match feature:
        case "loan_amnt":
            return f"Loan amount: ${value:,.0f}"
        case "annual_inc":
            return f"Yearly income: ${value:,.0f}"
        case "loan_to_income":
            return f"Size of the loan: {value:.0%} of yearly income"
        case "fico_mid":
            return f"FICO credit score: {value:.0f}"
        case "dti":
            return f"Monthly debt payments: {value:g}% of income"
        case "revol_util":
            return f"Credit card limit in use: {value:g}%"
        case "inq_last_6mths":
            return f"Credit applications in the last 6 months: {value:.0f}"
        case "credit_history_months":
            return f"Length of credit history: {value / 12:.1f} years"
        case "emp_length_yrs":
            return f"Time in current job: {JOB_YEARS[value].lower()}"
        case "home_ownership":
            return f"Home: {HOMES[value].lower()}"
        case "purpose":
            return f"What the loan is for: {PURPOSES[value].lower()}"
    return f"{feature}: {value}"


def load(values):
    st.session_state.update(values)


def form():
    """Draw the form. Returns the API request, and whether the button was pressed."""
    with st.form("application", enter_to_submit=False):
        left, right = st.columns(2)
        # Required fields first. The limits are the API's, so most mistakes are caught before sending.
        # value=None lets a person empty a box. Without it, an emptied box silently becomes the lowest value.
        left.number_input("Loan amount ($)", 1000, 35000, None, step=500, key="loan_amnt")
        right.number_input("Yearly income before tax ($)", 1000, 10_000_000, None, step=1000, key="annual_inc")
        left.selectbox(LABELS["purpose"], list(PURPOSES), format_func=PURPOSES.get, key="purpose")
        right.selectbox(LABELS["home_ownership"], list(HOMES), format_func=HOMES.get, key="home_ownership")
        left.number_input("FICO credit score (300 to 850)", 300, 850, None, step=1, key="fico")
        right.number_input("Years of credit history", 0.0, 100.0, None, step=0.5, format="%.1f",
                           key="credit_history_years",
                           help="Years since the applicant's first credit account was opened.")  # fmt: skip

        left.number_input(LABELS["dti"], 0.0, 100.0, None, step=1.0, format="%.1f", key="dti",
                          help="Debt payments each month, without a mortgage or this loan, "
                               "as a share of monthly income.")  # fmt: skip
        right.number_input(LABELS["inq_last_6mths"], 0, 50, None, step=1, key="inq_last_6mths",
                           help="How many times a lender checked this person's credit file.")  # fmt: skip

        st.markdown("If you don't know one of these, leave it empty or choose Unknown.")
        left, right = st.columns(2)
        left.selectbox(
            LABELS["emp_length_yrs"], list(JOB_YEARS), format_func=JOB_YEARS.get, key="emp_length_yrs"
        )
        right.number_input(LABELS["revol_util"], 0.0, 1000.0, step=1.0, format="%.1f", key="revol_util",
                           value=None, placeholder="Unknown",
                           help="Balances on cards and credit lines as a share of their limits. "
                                "It can be above 100.")  # fmt: skip
        pressed = st.form_submit_button("Check this application", type="primary")
    payload = {name: st.session_state[name] for name in DEFAULTS}
    years = payload.pop("credit_history_years")
    payload["credit_history_months"] = None if years is None else round(years * 12)
    return payload, pressed


def show(payload, result):
    # In Markdown a pair of dollar signs starts a formula, so they are escaped.
    title, meaning = result["decision"]
    with st.container(border=True):
        st.subheader(f"Decision: {title}", anchor=False)
        st.markdown(meaning)
        p, profit = st.columns(2)
        p.metric("Chance of default", f"{result['p']:.1%}")
        sign = "-" if result["profit"] < 0 else ""
        profit.metric("Expected profit", f"{sign}\\${abs(result['profit']):,.0f}")
        small("About 13% of the loans behind this demo defaulted. Expected profit covers the whole 3-year loan, "
              "before the lender's own costs. The estimate runs high: loans from 2015 earned about 40% less than it said.")  # fmt: skip
        st.markdown("**What raises the risk score most**")
        if result["drivers"]:
            st.markdown(
                "\n".join(f"{i}. {d}" for i, d in enumerate(result["drivers"], 1)).replace("$", "\\$")
            )
        else:
            st.markdown("Nothing here raises it above the model's average.")
        small("These raise the estimated chance of default, which the decision is based on. "
              "They describe patterns in past loans, not causes.")  # fmt: skip
        small(f"Checked: \\${payload['loan_amnt']:,} loan, FICO score {payload['fico']}, "
              f"yearly income \\${payload['annual_inc']:,}.")  # fmt: skip
        if payload["fico"] < 660:
            small(
                "The demo's loans all had FICO scores of 660 or more, so a person should always check this one."
            )


def small(text):
    st.markdown(f":small[{text}]")  # not st.caption: its grey is too faint to read easily


def main():
    st.set_page_config("Loan decision demo", layout="wide", initial_sidebar_state="collapsed")
    st.html("<style>.stMainBlockContainer {max-width: 72rem; padding-top: 3rem}</style>")
    for name, value in DEFAULTS.items():
        st.session_state.setdefault(name, value)

    st.title("Would this loan be approved?", anchor=False)
    st.markdown("Enter a loan application, and a model estimates the chance it won't be repaid, the profit a lender "
                "could expect, and whether to approve it.")  # fmt: skip
    st.markdown("**This is a demonstration, not lending advice.** It was built on 3-year US LendingClub loans "
                "from 2012 to 2014.")  # fmt: skip

    st.markdown("Try an example, or fill in the form yourself:")
    with st.container(horizontal=True):
        clicked = [
            name for name, values in EXAMPLES.items() if st.button(name, on_click=load, args=(values,))
        ]
    after_example = st.empty()
    after_example.markdown("An example fills in the form and checks it.")

    left, right = st.columns([3, 2], gap="large")
    with left:
        payload, pressed = form()
    with right:
        st.header("Result", anchor="result")
        box = st.empty()  # one slot, so an old result never shows beside a new one
    if not (pressed or clicked):
        box.markdown("The decision will appear here.")
        return
    empty = [LABELS[f] for f, v in payload.items() if v is None and f not in ("emp_length_yrs", "revol_util")]
    if empty:
        box.error("Please fill in: " + ", ".join(empty) + ".")
        return
    try:
        with box, st.spinner("Checking the application"):
            result = ask_api(payload)
    except ApiError as e:
        box.error(str(e))
        message = "no answer"
    else:
        with box:
            show(payload, result)
        message = result["decision"][0]
    if clicked:  # on a phone the result is far below the example buttons
        after_example.markdown(f"{clicked[0]}: **{message}**. [Go to the details](#result)")


main()
