"""Read and validate claims.csv."""
from __future__ import annotations

import csv
from datetime import date
from pathlib import Path
from typing import List

from .models import Claim, money

REQUIRED = {"id", "employee", "submitted_date", "amount_eur", "description", "document"}


def load_claims(path: Path) -> List[Claim]:
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = REQUIRED - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path}: missing columns {sorted(missing)}")
        claims = [
            Claim(
                id=row["id"].strip(),
                employee=row["employee"].strip(),
                submitted_date=date.fromisoformat(row["submitted_date"].strip()),
                amount_eur=money(row["amount_eur"].strip()),
                description=row["description"].strip(),
                document=row["document"].strip(),
            )
            for row in reader
        ]
    if len({c.id for c in claims}) != len(claims):
        raise ValueError(f"{path}: claim ids must be unique")
    return claims
