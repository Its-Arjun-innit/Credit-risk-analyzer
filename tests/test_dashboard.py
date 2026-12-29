"""Checks on the committed dashboard files. No database is needed."""

import json
import re
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD = ROOT / "dashboard"
TABLES = {path.stem: pd.read_csv(path) for path in (DASHBOARD / "data").glob("*.csv")}
FINAL = json.loads((ROOT / "results" / "final_2015.json").read_text(encoding="utf-8"))
HEADLINE = FINAL["headline"]
YEAR_2015 = "2015 final test"


def in_2015(name):
    table = TABLES[name]
    return table[table["period"] == YEAR_2015]


def test_files_are_summaries_and_not_loans():
    assert set(TABLES) == {"loans_by_month", "returns_by_quarter", "profit_by_rule", "segments_2015"}
    for name, table in TABLES.items():
        assert len(table) <= 48, name
        assert not {"id", "member_id"} & set(table.columns), name
        assert table["loans"].min() >= 300, name


def test_2015_months_match_the_final_run():
    months = in_2015("loans_by_month")
    assert months["loans"].sum() == HEADLINE["loans"]
    assert months["defaults"].sum() / months["loans"].sum() == pytest.approx(HEADLINE["default_rate"])
    for decision, share in FINAL["decision_shares"].items():
        assert months[decision].sum() / months["loans"].sum() == pytest.approx(share), decision


def test_every_loan_has_one_decision_except_in_training():
    months = TABLES["loans_by_month"]
    training = months["period"] == "2012-13 training"
    decisions = months[["approve", "review", "reject"]]
    assert decisions[training].isna().all(axis=None)
    assert (decisions[~training].sum(axis=1) == months.loc[~training, "loans"]).all()


def test_returns_match_the_drift_table_and_the_final_run():
    quarters = TABLES["returns_by_quarter"]
    outcomes = pd.read_csv(ROOT / "results" / "drift_outcomes.csv")
    assert quarters["quarter"].tolist() == outcomes["quarter"].tolist()
    assert quarters["loans"].tolist() == outcomes["loans"].tolist()
    for kind in ["predicted", "actual"]:
        rate = quarters[f"{kind}_profit_usd"] / quarters["funded_usd"]
        assert rate.tolist() == pytest.approx(outcomes[f"{kind}_return"].tolist(), abs=1e-6)
        year = in_2015("returns_by_quarter")
        total = year[f"{kind}_profit_usd"].sum() / year["funded_usd"].sum()
        assert total == pytest.approx(HEADLINE["returns"]["xgb"][f"{kind}_return"], abs=1e-6)


def test_leads_worked_out_from_the_sums_match_the_final_run():
    table = TABLES["profit_by_rule"]
    expected = [r for r in HEADLINE["profit"] if r["reviewed_loans"] == "follow the cutoff"]
    assert len(table) == len(expected) == 8
    per_100 = 100 * table["actual_profit_usd"] / table["funded_usd"]
    assert per_100.tolist() == pytest.approx([r["profit_per_100"] for r in expected])
    xgb = per_100.where(table["rule"] == "XGBoost").groupby(table["comparison"]).transform("max")
    assert (xgb - per_100).tolist() == pytest.approx([r["diff_per_100"] for r in expected], abs=1e-6)
    others = table["rule"] != "XGBoost"
    for end in ["low", "high"]:
        values = [r[f"diff_per_100_{end}"] for r in expected if r["rule"] != "xgb"]
        assert table.loc[others, f"lead_per_100_{end}"].tolist() == pytest.approx(values, abs=1e-6)


def test_segments_cover_2015_apart_from_the_hidden_small_groups():
    loans = TABLES["segments_2015"].groupby("group_by")["loans"].sum()
    assert loans["Income"] == loans["FICO"] == HEADLINE["loans"]
    assert 0 < HEADLINE["loans"] - loans["Purpose"] < 300


def test_measures_use_only_columns_and_measures_that_exist():
    text = re.sub(r"//.*", "", (DASHBOARD / "measures.dax").read_text(encoding="utf-8"))
    measures = re.findall(r"MEASURE (\w+)\[(.+?)\] =", text)
    names = {name for _, name in measures}
    assert len(names) == len(measures)  # Power BI wants every measure name to be unique
    assert {table for table, _ in measures} <= set(TABLES)
    for table, column in re.findall(r"(\w+)\[(.+?)\]", re.sub(r"MEASURE \w+\[.+?\]", "", text)):
        assert column in TABLES[table].columns, f"{table}[{column}]"
    assert set(re.findall(r"(?<!\w)\[(.+?)\]", text)) <= names


def test_theme_is_valid_json_with_real_colours():
    text = (DASHBOARD / "theme.json").read_text(encoding="utf-8")
    assert json.loads(text)["name"]
    assert all(re.fullmatch(r"#[0-9A-F]{6}", colour) for colour in re.findall(r'"(#.*?)"', text))
