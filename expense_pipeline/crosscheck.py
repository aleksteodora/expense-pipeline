"""Rules that need all claims at once: duplicates and refunds."""
from __future__ import annotations

import hashlib
import re
from typing import Dict, List

from .models import Facts, Finding, Severity


def _norm(text: str) -> str:
    return re.sub(r"\W", "", text).lower()


def _vendor(facts: Facts) -> str:
    return _norm(facts.vendor_tax_id) or _norm(facts.vendor_name)


def cross_check(facts: Dict[str, Facts], pdfs: Dict[str, bytes]) -> Dict[str, List[Finding]]:
    """Both dicts are keyed by claim id. Returns extra findings per claim id."""
    found: Dict[str, List[Finding]] = {}

    # Rule 9: same file bytes, or same vendor + number + date + total under another name.
    groups: Dict[tuple, set] = {}
    for claim_id, pdf in pdfs.items():
        groups.setdefault(("bytes", hashlib.sha256(pdf).hexdigest()), set()).add(claim_id)
    for claim_id, f in facts.items():
        if _norm(f.document_number):
            key = ("content", _vendor(f), _norm(f.document_number), f.issue_date, f.total)
            groups.setdefault(key, set()).add(claim_id)
    twins: Dict[str, set] = {}
    for ids in groups.values():
        if len(ids) > 1:
            for claim_id in ids:
                twins.setdefault(claim_id, set()).update(ids - {claim_id})
    for claim_id, others in twins.items():
        found.setdefault(claim_id, []).append(Finding(
            "R9-duplicate", Severity.MANDATORY_REVIEW,
            f"Same document also submitted in claim {', '.join(sorted(others, key=_order))}; "
            f"check that it is paid only once."))

    # A credit note that cancels another claimed invoice from the same vendor.
    for note_id, note in facts.items():
        if note.total >= 0:
            continue
        for claim_id, f in facts.items():
            if (f.total == -note.total and _vendor(f) == _vendor(note)
                    and (not f.issue_date or not note.issue_date or f.issue_date <= note.issue_date)):
                found.setdefault(claim_id, []).append(Finding(
                    "refunded", Severity.REVIEW,
                    f"Credit note in claim {note_id} appears to refund this invoice; check "
                    f"whether the money was returned before paying."))
                found.setdefault(note_id, []).append(Finding(
                    "refunds", Severity.REVIEW,
                    f"The matching invoice from the same vendor is in claim {claim_id}."))
    return found


def _order(claim_id: str):
    return (0, int(claim_id)) if claim_id.isdigit() else (1, claim_id)
