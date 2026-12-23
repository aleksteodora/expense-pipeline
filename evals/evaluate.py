"""Regression check: compare a results file with the hand-labelled expectations.

    python -m evals.evaluate [results.csv]

Exit code 1 on any difference, so it can gate CI.
"""
import csv
import sys
from pathlib import Path

FIELDS = ("category", "amount_eur", "decision")


def read(path):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return {row["id"]: row for row in csv.DictReader(handle)}


def compare(expected, actual):
    differences = []
    for claim_id, want in expected.items():
        got = actual.get(claim_id)
        for field in FIELDS:
            value = got[field] if got else "<missing>"
            if value != want[field]:
                differences.append((claim_id, field, want[field], value))
    return differences


def main(argv):
    expected = read(Path(__file__).with_name("expected.csv"))
    actual = read(argv[1] if len(argv) > 1 else "results.csv")
    differences = compare(expected, actual)
    for claim_id, field, want, got in differences:
        flag = "  !! WRONGLY APPROVED" if got == "APPROVED" else ""
        print(f"claim {claim_id}: {field} expected {want}, got {got}{flag}")
    for field in FIELDS:
        wrong = sum(d[1] == field for d in differences)
        print(f"{field:11s} {len(expected) - wrong}/{len(expected)}")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
