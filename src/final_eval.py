"""The single final test on 2015 loans. Three commands, in this order:

python -m src.final_eval rehearse   the full path on Sep-Dec 2014 loans posing as 2015, in a temporary folder
python -m src.final_eval freeze     record the hashes of the bundle and of the code that scores
python -m src.final_eval run        the real thing, once

`run` and `rehearse` differ only in the file and the names they pass to `execute`. Nothing here fits anything:
the models, economics, cutoff and review limits all come from the frozen bundle.
"""

import argparse
import csv
import hashlib
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import joblib

from src import build_db
from src.db import ROOT, connect
from src.decide import (
    HEADLINE_SHARE,
    decide_loans,
    mean_returns,
    profit_tables,
    rule_weights,
    score,
    unfamiliar,
)
from src.evaluate import score_table
from src.features import FEATURES, read_block

BUNDLE = ROOT / "models" / "bundle.joblib"
FROZEN = ROOT / "models" / "frozen.json"
RESULT = ROOT / "results" / "final_2015.json"
HOLDOUT = ROOT / "data" / "holdout" / "loans_2015.csv"
CODE = [
    "sql/01_load_raw.sql", "sql/02_clean.sql", "src/db.py", "src/build_db.py", "src/features.py",
    "src/train.py", "src/evaluate.py", "src/profit.py", "src/decide.py", "src/final_eval.py",
    "requirements.lock",
]  # fmt: skip
PERIOD = {"first_day": "2015-01-01", "last_day": "2015-12-31"}
STARTED = (
    "NOT A RESULT. The final run started and may have read 2015 outcomes. If this text is still here, the run "
    "crashed or was stopped. Do not simply delete this file and run again: whether a rerun is fair is a "
    "decision for a person, and it must be reported with the result."
)


# --- The freeze ---


def current_hashes():
    hashes = {BUNDLE.name: hashlib.sha256(BUNDLE.read_bytes()).hexdigest()}
    for name in CODE:
        # Git may switch a text file between Windows and Unix line endings. That is not a change.
        text = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        hashes[name] = hashlib.sha256(text).hexdigest()
    return hashes


def freeze(path=FROZEN):
    if RESULT.exists():
        raise SystemExit(f"{RESULT} exists: the final run has started, so the freeze cannot change")
    bundle = joblib.load(BUNDLE)
    record = {
        "frozen_at": now(),
        "model_version": bundle["model_version"],
        "policy": bundle["policy"],  # for the reader; the bundle's hash is what protects it
        "sha256": current_hashes(),
    }
    write_json(path, record)


def check_frozen(path):
    if not path.exists():
        raise SystemExit(f"{path} is missing: run `freeze` first")
    frozen, current = json.loads(path.read_text(encoding="utf-8"))["sha256"], current_hashes()
    changed = [name for name in sorted(frozen | current) if frozen.get(name) != current.get(name)]
    if changed:
        raise SystemExit(f"changed since the freeze: {', '.join(changed)}")


# --- The run ---


def execute(loans_csv, frozen, result_path, schema):
    """Check the freeze, take the lock, and only then read the loans."""
    check_frozen(frozen)
    if result_path.exists():
        raise SystemExit(f"{result_path} exists: the final run happens once")
    # Two cheap checks, so that a stopped database or a wrong path does not use up the one run.
    if not loans_csv.is_file():
        raise SystemExit(f"{loans_csv} not found")
    connect().close()

    lock = {"status": "started", "message": STARTED, "started_at": now()}
    result_path.parent.mkdir(exist_ok=True)
    with open(result_path, "x", encoding="utf-8") as f:  # "x" fails if another run got here first
        json.dump(lock, f, indent=2)
    try:
        result = evaluate_loans(joblib.load(BUNDLE), loans_csv, schema)
        done = {"status": "complete", "started_at": lock["started_at"], "finished_at": now()}
        write_json(result_path, {**done, "sha256": current_hashes(), **result})
    except BaseException as error:  # also Ctrl+C
        write_json(result_path, {**lock, "status": "crashed", "crashed_at": now(), "error": repr(error)})
        raise


def evaluate_loans(bundle, loans_csv, schema):
    """Build the tables from the CSV with the normal SQL, in `schema`, and measure the frozen bundle on them."""
    build_db.build(loans_csv, schema, **PERIOD)
    loans = read_block("test", schema)
    with connect() as conn:
        unresolved = conn.execute(
            f"SELECT to_char(issue_month, 'YYYY-MM'), loan_status, n FROM {schema}.loans_dropped ORDER BY 1, 2"
        ).fetchall()

    odd = unfamiliar(loans)
    decisions = decide_loans(bundle, loans)["decision"].value_counts(normalize=True)

    # The same loans plus the unresolved ones, counted as defaults that never pay another dollar.
    build_db.build(loans_csv, f"{schema}_worst", **PERIOD, unresolved_as_default=1)
    worst = read_block("test", f"{schema}_worst")

    return {
        "model_version": bundle["model_version"],
        "policy": bundle["policy"],
        "loans_csv_sha256": hashlib.sha256(loans_csv.read_bytes()).hexdigest(),
        "decision_shares": {name: float(share) for name, share in decisions.items()},
        "unlike_training": {
            "loans": int(odd.sum()),
            "blank": {c: int(n) for c, n in loans[FEATURES].isna().sum().items() if n},
        },
        "headline": measure(bundle, loans),
        "difference_by_issue_month": differences_by_month(bundle, loans),
        "unresolved": {
            "loans": sum(n for _, _, n in unresolved),
            "by_month_and_status": [{"month": m, "status": s, "loans": n} for m, s, n in unresolved],
        },
        "all_unresolved_as_default": measure(bundle, worst),
        "without_loans_unlike_training": measure(bundle, loans[~odd]),
    }


def measure(bundle, df):
    scores = {name: score(M, df) for name, M in bundle["models"].items()}
    ranking = score_table(df["default_flag"], {name: s["p"] for name, s in scores.items()}, df["grade"])
    return {
        "loans": len(df),
        "default_rate": float(df["default_flag"].mean()),
        "ranking": records(ranking.reset_index()),
        "profit": records(profit_tables(bundle, df)),
        "returns": {name: mean_returns(s["er"], df) for name, s in scores.items()},
    }


def differences_by_month(bundle, df):
    """XGBoost's profit minus each other rule's, split by issue month. The months add up to the headline gap."""
    weights = rule_weights(bundle, df, HEADLINE_SHARE * len(df))
    month = df["issue_d"].map(lambda day: day.strftime("%Y-%m")).rename("month")
    gaps = {f"xgb_minus_{name}": (weights["xgb"] - w) * df["actual_profit"]
            for name, w in weights.items() if name != "xgb"}  # fmt: skip
    table = df.assign(loans=1, **gaps).groupby(month)[["loans", *gaps]].sum()
    return records(table.reset_index())


# --- The rehearsal ---


def rehearse(source=ROOT / "data" / "work" / "pre2015.csv"):
    """Run `execute` on val_c loans, in a temporary folder and in schemas that are dropped afterwards."""
    folder, schema = Path(tempfile.mkdtemp(prefix="rehearsal_")), "rehearsal_2015"
    loans_csv = folder / "loans.csv"
    try:
        pose_as_2015(source, loans_csv)
        freeze(folder / "frozen.json")
        execute(loans_csv, folder / "frozen.json", folder / "final_2015.json", schema)
    finally:
        loans_csv.unlink(missing_ok=True)
        with connect() as conn:
            conn.execute(f"DROP SCHEMA IF EXISTS {schema}, {schema}_worst CASCADE")
    return folder / "final_2015.json"


def pose_as_2015(source, target):
    """Copy the Sep-Dec 2014 loans with every date used moved on a year, so all the features stay the same."""
    with (
        open(source, encoding="utf-8", newline="") as src,
        open(target, "w", encoding="utf-8", newline="") as out,
    ):
        rows = csv.DictReader(src)
        writer = csv.DictWriter(out, rows.fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            if row["issue_d"].strip() in ("Sep-2014", "Oct-2014", "Nov-2014", "Dec-2014"):
                for column in ("issue_d", "earliest_cr_line"):
                    month, year = row[column].strip().split("-")
                    row[column] = f"{month}-{int(year) + 1}"
                writer.writerow(row)


# --- Small helpers ---


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def records(table):
    return json.loads(table.to_json(orient="records"))  # turns NaN into null, which plain json does not


def write_json(path, content):
    path.write_text(json.dumps(content, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", choices=["rehearse", "freeze", "run"])
    command = parser.parse_args().command
    if command == "rehearse":
        print(f"rehearsal complete: {rehearse()}")
    elif command == "freeze":
        freeze()
        print(f"wrote {FROZEN}: commit it before the run")
    else:
        execute(HOLDOUT, FROZEN, RESULT, "final_2015")
        print(f"wrote {RESULT}")


if __name__ == "__main__":
    main()
