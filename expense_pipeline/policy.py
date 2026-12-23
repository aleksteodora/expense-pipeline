"""The expense policy as pure functions: same facts in, same decision out."""
from __future__ import annotations

from decimal import Decimal
from typing import Dict, List

from . import policy_config as cfg
from .models import Claim, Decision, Facts, Finding, Severity

REVIEW, REJECT, MANDATORY = Severity.REVIEW, Severity.REJECT, Severity.MANDATORY_REVIEW


def category_totals(facts: Facts) -> Dict[str, Decimal]:
    totals: Dict[str, Decimal] = {}
    for item in facts.line_items:
        totals[item.category] = totals.get(item.category, Decimal(0)) + item.amount
    return totals


def main_category(facts: Facts) -> str:
    totals = category_totals(facts)
    return max(totals, key=lambda name: abs(totals[name]))


def evaluate(claim: Claim, facts: Facts) -> List[Finding]:
    """Apply the per-claim rules. Cross-claim rules live in crosscheck.py."""
    found: List[Finding] = []

    def add(rule: str, severity: Severity, message: str) -> None:
        found.append(Finding(rule, severity, message))

    # Data integrity: can we rely on what was read?
    if facts.currency != "EUR":
        add("currency", REVIEW, f"Document is in {facts.currency}; check the EUR conversion.")
    lines_sum = sum((i.amount for i in facts.line_items), Decimal(0))
    if lines_sum != facts.total:
        add("integrity", REVIEW, f"Line items add up to {lines_sum} but the total is "
                                 f"{facts.total}; check the document.")
    if facts.issue_date and facts.issue_date > claim.submitted_date:
        add("dates", REVIEW, f"Document is dated {facts.issue_date}, after the claim was "
                             f"submitted ({claim.submitted_date}); check the dates.")

    # Rule 8
    if facts.currency == "EUR" and abs(claim.amount_eur - facts.total) > cfg.AMOUNT_TOLERANCE:
        add("R8-amount", REJECT, f"Claimed {claim.amount_eur} EUR but the document shows "
                                 f"{facts.total} EUR.")

    # Rule 10: a refund is not an expense, so the spending rules do not apply to it.
    if facts.is_credit_note or facts.total < 0:
        add("R10-credit-note", MANDATORY, f"Credit note of {facts.total} EUR; check which "
                                          f"earlier expense it refunds and offset it.")
        return found

    # Rules 5 and 6
    for rule, label, flagged in (
            ("R5-alcohol", "Alcohol", [i for i in facts.line_items if i.is_alcohol]),
            ("R6-personal", "Personal items", [i for i in facts.line_items if i.is_personal])):
        if not flagged:
            continue
        names = ", ".join(i.description for i in flagged)
        amount = sum((i.amount for i in flagged), Decimal(0))
        if len(flagged) == len(facts.line_items):
            add(rule, REJECT, f"{label} not reimbursed: {names}.")
        else:
            add(rule, REVIEW, f"{label} not reimbursed ({names}, {amount} EUR); deduct it "
                              f"and check the rest.")

    # Rule 7. Rule 2 says public transport is ALWAYS approved, so it is exempt.
    public_only = all(i.transport_mode == "public" for i in facts.line_items)
    if not facts.purpose_is_clear and not public_only:
        add("R7-purpose", REJECT, f"No clear business purpose: \"{claim.description}\".")
    if not facts.description_matches_document and not public_only:
        add("R7-mismatch", REVIEW, "The description does not match the document; check what "
                                   "was actually bought.")

    totals = category_totals(facts)

    # Rule 1 (also covers meals that are only one line of a hotel bill)
    meal = totals.get("meal", Decimal(0))
    if meal:
        with_client = facts.client_meal and bool(facts.client_name)
        limit = cfg.CLIENT_MEAL_LIMIT if with_client else cfg.MEAL_LIMIT
        if meal > limit:
            hint = " (no client name stated)" if facts.client_meal and not with_client else ""
            add("R1-meal", REJECT, f"Meal of {meal} EUR exceeds the {limit} EUR limit{hint}.")

    # Rule 3: checked per night, not against the whole invoice.
    for item in facts.line_items:
        if item.category != "accommodation":
            continue
        if item.nights <= 0:
            add("R3-nights", REVIEW, "Number of nights is unclear; check the price per night.")
        elif item.amount / item.nights > cfg.NIGHT_LIMIT:
            add("R3-night", REJECT, f"{item.amount / item.nights:.2f} EUR per night exceeds "
                                    f"the {cfg.NIGHT_LIMIT} EUR limit.")

    # Rule 4
    capped = sum((totals.get(c, Decimal(0)) for c in cfg.CAPPED_CATEGORIES), Decimal(0))
    if capped > cfg.AUTO_APPROVAL_LIMIT:
        add("R4-limit", REVIEW, f"{capped} EUR of equipment/software/services is over "
                                f"{cfg.AUTO_APPROVAL_LIMIT} EUR; check that the purchase was "
                                f"needed and pre-agreed.")

    if facts.concern:
        add("AI-concern", REVIEW, f"{facts.concern.rstrip('.')}. Check that this fits the "
                             f"stated purpose: \"{claim.description}\".")
    return found


def decide(findings: List[Finding]) -> Decision:
    if not findings:
        return Decision.APPROVED
    top = max(f.severity for f in findings)
    return Decision.REJECTED if top == Severity.REJECT else Decision.MANUAL_REVIEW
