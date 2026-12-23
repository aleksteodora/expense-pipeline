"""The expense policy as pure functions: same facts in, same decision out.

Each rule is one small function that yields findings. To add a rule, write a function and
list it in SPENDING_RULES. Rules that compare claims with each other are in crosscheck.py.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Dict, Iterator, List

from . import policy_config as cfg
from .models import Claim, Decision, Facts, Finding, LineItem, Severity

REVIEW, REJECT, MANDATORY = Severity.REVIEW, Severity.REJECT, Severity.MANDATORY_REVIEW


def category_totals(facts: Facts) -> Dict[str, Decimal]:
    totals: Dict[str, Decimal] = {}
    for item in facts.line_items:
        totals[item.category] = totals.get(item.category, Decimal(0)) + item.amount
    return totals


def main_category(facts: Facts) -> str:
    totals = category_totals(facts)
    return max(totals, key=lambda name: abs(totals[name]))


def _public_only(facts: Facts) -> bool:
    """Rule 2: public transport is always approved, so purpose checks do not apply."""
    return all(item.transport_mode == "public" for item in facts.line_items)


def _reimbursable(item: LineItem) -> bool:
    return not (item.is_alcohol or item.is_personal)


def _meal_total(facts: Facts) -> Decimal:
    """Excluded items are deducted separately, so they do not use up the meal limit."""
    return sum((i.amount for i in facts.line_items
                if i.category == "meal" and _reimbursable(i)), Decimal(0))


def _meal_limit(facts: Facts) -> Decimal:
    named_client = facts.client_meal and bool(facts.client_name)
    return cfg.CLIENT_MEAL_LIMIT if named_client else cfg.MEAL_LIMIT


def _capped_total(facts: Facts) -> Decimal:
    totals = category_totals(facts)
    return sum((totals.get(c, Decimal(0)) for c in cfg.CAPPED_CATEGORIES), Decimal(0))


def approval_basis(facts: Facts) -> str:
    """Which checks an approved expense passed, in words a reviewer can verify."""
    parts = []
    if _public_only(facts):
        parts.append("public transport, which is always allowed")
    elif any(i.transport_mode == "taxi" for i in facts.line_items):
        parts.append("taxi used for business")
    parts += [f"{i.amount / i.nights:.2f} EUR per night (limit {cfg.NIGHT_LIMIT})"
              for i in facts.line_items if i.category == "accommodation" and i.nights > 0]
    meal = _meal_total(facts)
    if meal:
        parts.append(f"meal {meal} EUR (limit {_meal_limit(facts)})")
    capped = _capped_total(facts)
    if capped:
        parts.append(f"{capped} EUR within the {cfg.AUTO_APPROVAL_LIMIT} EUR limit")
    return ", ".join(parts) or "no policy rule is broken"


# --- data integrity: can we rely on what was read? ---------------------------------------

def check_integrity(claim: Claim, facts: Facts) -> Iterator[Finding]:
    lines_sum = sum((i.amount for i in facts.line_items), Decimal(0))
    if lines_sum != facts.total:
        yield Finding("integrity", REVIEW, f"Line items add up to {lines_sum} but the total "
                                           f"is {facts.total}; check the document.")
    if facts.issue_date and facts.issue_date > claim.submitted_date:
        yield Finding("dates", REVIEW, f"Document is dated {facts.issue_date}, after the "
                                       f"claim was submitted ({claim.submitted_date}); "
                                       f"check the dates.")


def check_amount(claim: Claim, facts: Facts) -> Iterator[Finding]:
    """Rule 8."""
    if abs(claim.amount_eur - facts.total) > cfg.AMOUNT_TOLERANCE:
        yield Finding("R8-amount", REJECT, f"Claimed {claim.amount_eur} EUR but the document "
                                           f"shows {facts.total} EUR.")


# --- spending rules ----------------------------------------------------------------------

def _excluded(rule: str, label: str, facts: Facts, flagged: List[LineItem]) -> Iterator[Finding]:
    """Nothing reimbursable is a rejection; a mixed bill needs a person to deduct."""
    if not flagged:
        return
    names = ", ".join(i.description for i in flagged)
    if not any(_reimbursable(i) for i in facts.line_items):
        yield Finding(rule, REJECT, f"{label} not reimbursed: {names}.")
    else:
        amount = sum((i.amount for i in flagged), Decimal(0))
        yield Finding(rule, REVIEW, f"{label} not reimbursed ({names}, {amount} EUR); deduct "
                                    f"it and check the rest.")


def check_alcohol(claim: Claim, facts: Facts) -> Iterator[Finding]:
    """Rule 5."""
    yield from _excluded("R5-alcohol", "Alcohol", facts,
                         [i for i in facts.line_items if i.is_alcohol])


def check_personal(claim: Claim, facts: Facts) -> Iterator[Finding]:
    """Rules 6 and 2 (a taxi must be for business)."""
    flagged = [i for i in facts.line_items if i.is_personal]
    yield from _excluded("R6-personal", "Personal items", facts, flagged)
    if facts.private_use and not flagged and not _public_only(facts):
        yield Finding("R6-private", REJECT, f"Private expense, not for business: "
                                            f"\"{claim.description}\".")


def check_purpose(claim: Claim, facts: Facts) -> Iterator[Finding]:
    """Rule 7."""
    if _public_only(facts):
        return
    if not facts.purpose_is_clear:
        problem = ("No clear business purpose" if facts.description_matches_document
                   else "No business purpose shown, the description does not match the document")
        yield Finding("R7-purpose", REJECT, f"{problem}: \"{claim.description}\".")
    elif not facts.description_matches_document:
        yield Finding("R7-mismatch", REVIEW, "The description does not match the document; "
                                             "check what was actually bought.")


def check_meal(claim: Claim, facts: Facts) -> Iterator[Finding]:
    """Rule 1, per claim. Also covers a meal that is one line of a hotel bill."""
    meal = _meal_total(facts)
    limit = _meal_limit(facts)
    if meal > limit:
        unnamed = facts.client_meal and not facts.client_name
        hint = " (no client name stated)" if unnamed else ""
        yield Finding("R1-meal", REJECT,
                      f"Meal of {meal} EUR exceeds the {limit} EUR limit{hint}.")


def check_accommodation(claim: Claim, facts: Facts) -> Iterator[Finding]:
    """Rule 3: checked per night, not against the whole invoice."""
    for item in facts.line_items:
        if item.category != "accommodation":
            continue
        if item.nights <= 0:
            yield Finding("R3-nights", REVIEW,
                          "Number of nights is unclear; check the price per night.")
        elif item.amount / item.nights > cfg.NIGHT_LIMIT:
            yield Finding("R3-night", REJECT, f"{item.amount / item.nights:.2f} EUR per night "
                                              f"exceeds the {cfg.NIGHT_LIMIT} EUR limit.")


def check_auto_approval_limit(claim: Claim, facts: Facts) -> Iterator[Finding]:
    """Rule 4."""
    capped = _capped_total(facts)
    if capped > cfg.AUTO_APPROVAL_LIMIT:
        yield Finding("R4-limit", REVIEW, f"{capped} EUR of equipment/software/services is "
                                          f"over {cfg.AUTO_APPROVAL_LIMIT} EUR; check that "
                                          f"the purchase was needed and pre-agreed.")


def check_concern(claim: Claim, facts: Facts) -> Iterator[Finding]:
    """The model's doubt never rejects anything; it only asks a person to look."""
    if facts.concern:
        yield Finding("AI-concern", REVIEW, f"{facts.concern.rstrip('.')}; check that this "
                                            f"fits the stated purpose "
                                            f"\"{claim.description}\".")


SPENDING_RULES = (check_alcohol, check_personal, check_purpose, check_meal,
                  check_accommodation, check_auto_approval_limit, check_concern)


def evaluate(claim: Claim, facts: Facts) -> List[Finding]:
    """Apply the per-claim rules."""
    if facts.currency != "EUR":
        # Every limit is in EUR, so applying them to other amounts would be wrong.
        return [Finding("currency", REVIEW, f"Document shows {facts.total} {facts.currency}; "
                                            f"check the EUR conversion and the limits.")]
    found = [*check_integrity(claim, facts), *check_amount(claim, facts)]
    # Rule 10: a refund is not an expense, so the spending rules do not apply to it.
    if facts.is_credit_note or facts.total < 0:
        found.append(Finding("R10-credit-note", MANDATORY,
                             f"Credit note of {facts.total} EUR; check which earlier expense "
                             f"it refunds and offset it."))
        return found
    for rule in SPENDING_RULES:
        found.extend(rule(claim, facts))
    return found


def decide(findings: List[Finding]) -> Decision:
    if not findings:
        return Decision.APPROVED
    top = max(f.severity for f in findings)
    return Decision.REJECTED if top == Severity.REJECT else Decision.MANUAL_REVIEW
