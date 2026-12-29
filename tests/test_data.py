"""CSV split and SQL cleaning, end to end, on synthetic loans in a throwaway database."""

import subprocess
from datetime import date

import pandas as pd
import pytest
from make_sample import make

from src import build_db
from src.db import connect
from src.features import BLOCKS, FEATURES, load_block
from src.split_holdout import split

DB = "credit_test_data"
DESC = 'Said "hello", then\nleft'

# One hand-made loan per case; anything not listed comes from BASE.
BASE = {
    "loan_amnt": 10000.0, "funded_amnt": 10000.0, "term": " 36 months", "annual_inc": 50000.0,
    "loan_status": "Fully Paid", "issue_d": "Jan-2012", "earliest_cr_line": "Jan-2002", "desc": None,
    "fico_range_low": 700.0, "fico_range_high": 704.0, "emp_length": "3 years", "home_ownership": "RENT",
    "dti": 10.0, "revol_util": "45.2%", "int_rate": " 13.56%", "total_pymnt": 11000.0,
    "total_rec_prncp": 10000.0, "total_rec_int": 1000.0, "total_rec_late_fee": 0.0,
    "recoveries": 0.0, "collection_recovery_fee": 0.0,
}
CASES = {
    1: {"issue_d": "Dec-2011"},
    2: {"desc": DESC, "emp_length": "< 1 year", "earliest_cr_line": "Nov-2001"},
    3: {"issue_d": "Dec-2013", "emp_length": "10+ years", "earliest_cr_line": "Dec-2003",
        "funded_amnt": 9000.0},  # funded for less than requested,
    4: {"issue_d": "Jan-2014", "emp_length": "n/a", "earliest_cr_line": "Dec-2013", "home_ownership": "any"},
    5: {"issue_d": "Apr-2014", "emp_length": None, "dti": 999.0, "annual_inc": 0.0},
    6: {"issue_d": "May-2014", "emp_length": "1 year", "dti": -1.0},
    # Charged off: 3000 + 900 + 15 + 500 recovered = 4415 in. Less 10000 lent and a 90 fee = -5675.
    7: {"issue_d": "Aug-2014", "loan_status": "Charged Off", "total_pymnt": 4415.0, "total_rec_prncp": 3000.0,
        "total_rec_int": 900.0, "total_rec_late_fee": 15.0, "recoveries": 500.0,
        "collection_recovery_fee": 90.0},
    8: {"issue_d": "Sep-2014", "loan_status": "Default"},
    9: {"issue_d": "Dec-2014"},
    10: {"issue_d": "Jan-2015 "},
    11: {"loan_status": "Current"},
    12: {"loan_status": None},
    13: {"term": " 60 months"},
}


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """Split a sample file and build the test database from it. Yields (folder, raw rows, year counts)."""
    folder = tmp_path_factory.mktemp("data")
    cases = pd.DataFrame([{"id": str(i), **BASE, **case} for i, case in CASES.items()])
    raw = pd.concat([make(400), cases], ignore_index=True)
    raw.to_csv(folder / "raw.csv.gz", index=False)
    counts = split(folder / "raw.csv.gz", folder / "work", folder / "holdout")

    with pytest.MonkeyPatch.context() as env:
        env.setenv("PGDATABASE", "postgres")
        admin = connect()
        admin.autocommit = True
        admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {DB}")
        env.setenv("PGDATABASE", DB)
        try:
            build_db.build(folder / "work/pre2015.csv")
            yield folder, raw, counts
        finally:
            admin.execute(f"DROP DATABASE {DB} WITH (FORCE)")
            admin.close()


def query(sql):
    with connect() as conn:
        return conn.execute(sql).fetchall()


def test_split_keeps_2015_and_junk_out(built):
    folder, raw, counts = built
    early = pd.read_csv(folder / "work/pre2015.csv", dtype=str)
    late = pd.read_csv(folder / "holdout/loans_2015.csv", dtype=str)
    loans = raw[raw["id"].str.fullmatch(r"\d+", na=False)]
    in_2015 = loans["issue_d"].str.strip().str.endswith("2015")
    assert list(early["id"]) == list(loans["id"][~in_2015])
    assert list(late["id"]) == list(loans["id"][in_2015])
    assert counts["junk"] == 2
    assert counts[2015] == len(late)
    assert early.set_index("id")["desc"]["2"] == DESC
    assert not (folder / "raw.csv.gz").exists()
    assert (folder / "holdout/raw.csv.gz").exists()
    assert not list(folder.rglob("*.part"))


def test_database_has_every_early_row_and_no_2015(built):
    folder, _, _ = built
    early = pd.read_csv(folder / "work/pre2015.csv", dtype=str)
    assert query("SELECT count(*) FROM raw_loans") == [(len(early),)]
    assert query("SELECT count(*) FROM raw_loans WHERE issue_d LIKE '%2015'") == [(0,)]
    assert query('SELECT "desc" FROM raw_loans WHERE id = \'2\'') == [(DESC,)]
    assert query("SELECT max(issue_d) FROM loans_clean") == [(date(2014, 12, 1),)]


def test_block_boundaries_and_target(built):
    rows = query("SELECT id, block, default_flag FROM loans_clean WHERE id < 100 ORDER BY id")
    assert rows == [
        (2, "train", 0), (3, "train", 0), (4, "val_a", 0), (5, "val_a", 0),
        (6, "val_b", 0), (7, "val_b", 1), (8, "val_c", 1), (9, "val_c", 0),
    ]


def test_hand_checked_features(built):
    rows = query("""SELECT id, emp_length_yrs, credit_history_months, dti, home_ownership, loan_to_income
                    FROM loans_clean WHERE id BETWEEN 2 AND 6 ORDER BY id""")
    assert rows == [
        (2, 0, 122, 10.0, "RENT", 0.2),
        (3, 10, 120, 10.0, "RENT", 0.2),
        (4, None, 1, 10.0, "OTHER", 0.2),
        (5, None, 147, None, "RENT", None),
        (6, 1, 148, None, "RENT", 0.2),
    ]
    assert query("SELECT fico_mid, revol_util FROM loans_clean WHERE id = 2") == [(702.0, 45.2)]


def test_profit(built):
    assert query("SELECT id, actual_profit FROM loans_payments WHERE id IN (2, 7) ORDER BY id") == [
        (2, 1000), (7, -5675)]


@pytest.mark.parametrize("name", ["train", "val_a", "val_b", "val_c"])
def test_load_block_returns_exactly_its_own_loans(built, name):
    df = load_block(name)
    start, end = BLOCKS[name]
    expected = query(f"SELECT id FROM loans_clean WHERE issue_d BETWEEN '{start}' AND '{end}' ORDER BY id")
    assert len(df) > 0 and df["id"].tolist() == [i for (i,) in expected]
    assert set(FEATURES) <= set(df.columns)
    if name == "train":  # 11000 received on 9000 funded, although 10000 was requested
        loan = df.set_index("id").loc[3]
        assert (loan["loan_amnt"], loan["funded_amnt"], loan["actual_profit"]) == (10000, 9000, 2000)


def test_every_eligible_loan_is_kept_or_counted_as_dropped(built):
    _, raw, _ = built
    eligible = (raw["term"] == " 36 months") & raw["issue_d"].str[-4:].isin(["2012", "2013", "2014"])
    clean, payments, benchmark, dropped = query("""
        SELECT (SELECT count(*) FROM loans_clean), (SELECT count(*) FROM loans_payments),
               (SELECT count(*) FROM loans_benchmark), (SELECT sum(n) FROM loans_dropped)""")[0]
    assert clean == payments == benchmark
    assert int(clean + dropped) == eligible.sum()
    assert query("SELECT n FROM loans_dropped WHERE loan_status = '(blank)'") == [(1,)]


def test_report_runs(built, capsys):
    build_db.report()
    out = capsys.readouterr().out
    assert "val_c" in out
    # null rates are listed in the spec's feature order
    assert out.index("loan_amnt") < out.index("dti") < out.index("revol_util") < out.index("loan_to_income")


@pytest.mark.parametrize("bad, message", [
    ({"id": "2"}, "loans_clean_pkey"),
    ({"id": "99", "issue_d": "Jan-2015"}, "run src.split_holdout first"),
], ids=["duplicate", "2015"])
def test_bad_file_fails_and_leaves_tables_alone(built, tmp_path, capfd, bad, message):
    before = query("SELECT count(*) FROM loans_clean")
    loans = [{"id": "2", **BASE}, {**BASE, **bad}]
    columns = built[1].columns
    pd.DataFrame(loans, columns=columns).to_csv(tmp_path / "bad.csv", index=False)
    with pytest.raises(subprocess.CalledProcessError):
        build_db.build(tmp_path / "bad.csv")
    assert message in capfd.readouterr().err
    assert query("SELECT count(*) FROM loans_clean") == before
