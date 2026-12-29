"""Cut the raw LendingClub CSV by issue year, then lock the raw file away with the 2015 test loans.

python -m src.split_holdout [raw.csv or raw.csv.gz]
"""

import argparse
import csv
import gzip
import os
from collections import Counter
from pathlib import Path

from src.db import ROOT


def split(raw, work, holdout):
    """Write work/pre2015.csv and holdout/loans_2015.csv, move raw into holdout, return rows by year."""
    raw, work, holdout = Path(raw), Path(work), Path(holdout)
    early, late = work / "pre2015.csv", holdout / "loans_2015.csv"
    locked = holdout / raw.name
    if raw.resolve() in (early.resolve(), late.resolve()):
        raise SystemExit(f"{raw} is an output of this script, not the raw file")
    if locked.exists() and locked.resolve() != raw.resolve():
        raise SystemExit(f"{locked} already exists; refusing to overwrite a raw file")
    work.mkdir(parents=True, exist_ok=True)
    holdout.mkdir(parents=True, exist_ok=True)

    # Written under temporary names, so a half-written file never looks finished.
    early_part, late_part = Path(f"{early}.part"), Path(f"{late}.part")
    opener = gzip.open if raw.suffix == ".gz" else open
    counts = Counter()
    with (
        opener(raw, "rt", encoding="utf-8", newline="") as src,
        open(early_part, "w", encoding="utf-8", newline="") as a,
        open(late_part, "w", encoding="utf-8", newline="") as b,
    ):
        rows = csv.reader(src)
        header = next(rows)
        id_at, issue_at = header.index("id"), header.index("issue_d")
        early_out, late_out = csv.writer(a, lineterminator="\n"), csv.writer(b, lineterminator="\n")
        early_out.writerow(header)
        late_out.writerow(header)
        for row in rows:
            loan_id = row[id_at] if len(row) > id_at else ""
            if not (loan_id.isascii() and loan_id.isdigit()):  # same rule as 02_clean.sql
                counts["junk"] += 1
                continue
            if len(row) != len(header):
                raise ValueError(f"line {rows.line_num}: {len(row)} fields, expected {len(header)}")
            year = int(row[issue_at].strip()[-4:])  # "Dec-2015"; anything else stops the run
            counts[year] += 1
            if year <= 2014:
                early_out.writerow(row)
            elif year == 2015:
                late_out.writerow(row)

    if not any(year != "junk" and year <= 2014 for year in counts):
        raise SystemExit("no loans issued before 2015 found; raw file left where it was")
    os.replace(early_part, early)
    os.replace(late_part, late)
    if locked.resolve() != raw.resolve():
        os.rename(raw, locked)
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", nargs="?", default=ROOT / "data/raw/accepted_2007_to_2018Q4.csv.gz")
    parser.add_argument("--work", default=ROOT / "data/work")
    parser.add_argument("--holdout", default=ROOT / "data/holdout")
    args = parser.parse_args()
    counts = split(args.raw, args.work, args.holdout)
    for year, n in sorted(counts.items(), key=str):
        print(f"{year}  {n:>9,}")
