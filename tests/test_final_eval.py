"""The final run, end to end, on synthetic loans in a throwaway database. No real 2015 file is used."""

import json

import joblib
import pandas as pd
import psycopg
import pytest

from src import build_db, final_eval
from src.db import connect
from src.decide import make_bundle, profit_tables, unfamiliar
from src.features import BLOCKS, load_block, read_block
from tests.make_sample import make
from tests.test_model import quick_fit

DB = "credit_test_final"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """A normal build, a bundle fitted on it, and the val_c loans again as a made-up 2015 file."""
    folder = tmp_path_factory.mktemp("final")
    raw = make()
    raw[~raw["issue_d"].str.endswith("2015", na=False)].to_csv(folder / "pre2015.csv", index=False)
    final_eval.pose_as_2015(folder / "pre2015.csv", folder / "loans_2015.csv")

    with pytest.MonkeyPatch.context() as env:
        env.setenv("PGDATABASE", "postgres")
        admin = connect()
        admin.autocommit = True
        admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {DB}")
        env.setenv("PGDATABASE", DB)
        try:
            build_db.build(folder / "pre2015.csv")
            blocks = {name: load_block(name) for name in BLOCKS if name != "test"}
            joblib.dump(make_bundle(quick_fit(blocks), blocks["val_c"]), folder / "bundle.joblib")
            yield folder
        finally:
            admin.execute(f"DROP DATABASE {DB} WITH (FORCE)")
            admin.close()


@pytest.fixture
def paths(world, tmp_path, monkeypatch):
    """Point the module at copies in a fresh folder, so that no test can touch the real files."""
    code = tmp_path / "features.sql"
    code.write_bytes(b"SELECT 1;\nSELECT 2;\n")
    (tmp_path / "bundle.joblib").write_bytes((world / "bundle.joblib").read_bytes())
    monkeypatch.setattr(final_eval, "BUNDLE", tmp_path / "bundle.joblib")
    monkeypatch.setattr(final_eval, "RESULT", tmp_path / "results" / "final_2015.json")
    monkeypatch.setattr(final_eval, "HOLDOUT", world / "must_not_be_used.csv")
    monkeypatch.setattr(final_eval, "CODE", [str(code)])
    final_eval.freeze(tmp_path / "frozen.json")
    return tmp_path


def run(world, paths):
    final_eval.execute(world / "loans_2015.csv", paths / "frozen.json", final_eval.RESULT, "final_2015")
    return json.loads(final_eval.RESULT.read_text())


def query(sql):
    with connect() as conn:
        return conn.execute(sql).fetchall()


def test_run_completes_once_and_leaves_the_normal_tables_alone(world, paths):
    count = "SELECT count(*), max(issue_d)::text FROM public.loans_clean"
    before = query(count)
    result = run(world, paths)
    assert query(count) == before and before[0][1] == "2014-12-01"
    assert result["status"] == "complete" and "message" not in result

    # The made-up 2015 loans are the val_c loans, so the final run must repeat the val_c numbers.
    bundle, val_c = joblib.load(final_eval.BUNDLE), load_block("val_c")
    headline = result["headline"]
    assert headline["loans"] == len(val_c)
    expected = profit_tables(bundle, val_c)
    pd.testing.assert_frame_equal(pd.DataFrame(headline["profit"]), expected, check_dtype=False)

    odd = unfamiliar(val_c)
    assert result["unlike_training"]["loans"] == odd.sum() > 0
    assert result["unlike_training"]["blank"]["revol_util"] == val_c["revol_util"].isna().sum()
    assert result["without_loans_unlike_training"]["loans"] == (~odd).sum()
    assert sum(result["decision_shares"].values()) == pytest.approx(1)

    gap = expected.set_index(["comparison", "reviewed_loans", "rule"])["diff"]
    months = pd.DataFrame(result["difference_by_issue_month"])
    assert months["month"].tolist() == ["2015-09", "2015-10", "2015-11", "2015-12"]
    assert months["loans"].sum() == len(val_c)
    for rule in ["lr", "grade", "random"]:
        assert months[f"xgb_minus_{rule}"].sum() == pytest.approx(
            gap["headline: 70% of loans", "follow the cutoff", rule], abs=0.01)  # fmt: skip

    unresolved, worst = result["unresolved"]["loans"], result["all_unresolved_as_default"]
    assert unresolved == sum(row["loans"] for row in result["unresolved"]["by_month_and_status"]) > 0
    assert worst["loans"] == len(val_c) + unresolved
    defaults = val_c["default_flag"].sum() + unresolved
    assert worst["default_rate"] == pytest.approx(defaults / worst["loans"])

    with pytest.raises(SystemExit, match="happens once"):
        run(world, paths)
    with pytest.raises(SystemExit, match="cannot change"):
        final_eval.freeze(paths / "frozen.json")


@pytest.mark.parametrize("name", ["bundle.joblib", "features.sql"])
def test_run_refuses_a_changed_file_before_taking_the_lock(world, paths, name):
    with open(paths / name, "ab") as f:
        f.write(b" ")
    with pytest.raises(SystemExit, match=f"changed since the freeze: .*{name}"):
        run(world, paths)
    assert not final_eval.RESULT.exists()


def test_line_endings_are_not_a_change(paths):
    (paths / "features.sql").write_bytes(b"SELECT 1;\r\nSELECT 2;\r\n")
    final_eval.check_frozen(paths / "frozen.json")


def test_missing_file_does_not_use_up_the_run(paths):
    with pytest.raises(SystemExit, match="not found"):
        final_eval.execute(paths / "nothing.csv", paths / "frozen.json", final_eval.RESULT, "final_2015")
    assert not final_eval.RESULT.exists()


def test_lock_is_taken_before_2015_is_read_and_a_crash_says_so(world, paths, monkeypatch):
    seen = []

    def failing_build(*args, **kwargs):  # the build is the first and only step that opens the loans
        seen.append(json.loads(final_eval.RESULT.read_text()))
        raise RuntimeError("disk full")

    monkeypatch.setattr(build_db, "build", failing_build)
    with pytest.raises(RuntimeError, match="disk full"):
        run(world, paths)
    assert seen[0]["status"] == "started" and "NOT A RESULT" in seen[0]["message"]
    left = json.loads(final_eval.RESULT.read_text())
    assert left["status"] == "crashed" and "NOT A RESULT" in left["message"] and "disk full" in left["error"]
    with pytest.raises(SystemExit, match="happens once"):
        run(world, paths)


def test_same_raw_rows_give_the_same_features(world):
    build_db.build(world / "loans_2015.csv", "same_features", **final_eval.PERIOD)
    late, normal = read_block("test", "same_features"), load_block("val_c")
    assert len(late) > 500
    assert {d.year for d in late["issue_d"]} == {2015}
    pd.testing.assert_frame_equal(late.drop(columns="issue_d"), normal.drop(columns="issue_d"))


def test_the_two_sets_of_tables_cannot_mix(world):
    with pytest.raises(ValueError, match="another schema"):
        build_db.build(world / "loans_2015.csv", **final_eval.PERIOD)
    build_db.build(world / "loans_2015.csv", "no_mixing", **final_eval.PERIOD)
    for schema, block, day in [("public", "test", "2015-01-01"), ("no_mixing", "val_c", "2014-12-01")]:
        with pytest.raises(psycopg.errors.CheckViolation, match="issued_in_period"):
            query(f"INSERT INTO {schema}.loans_clean (id, issue_d, block, default_flag) "
                  f"VALUES (1, '{day}', '{block}', 0)")  # fmt: skip


def test_rehearsal_runs_the_same_path_and_cleans_up(world, paths):
    path = final_eval.rehearse(world / "pre2015.csv")
    assert json.loads(path.read_text())["headline"]["loans"] == len(load_block("val_c"))
    assert sorted(p.name for p in path.parent.iterdir()) == ["final_2015.json", "frozen.json"]
    assert not final_eval.RESULT.exists()
    assert query("SELECT nspname FROM pg_namespace WHERE nspname LIKE 'rehearsal%'") == []
