"""Domain types. Money is always Decimal, never float."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import List, Optional


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class Decision(str, Enum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    MANUAL_REVIEW = "MANUAL_REVIEW"


class Severity(int, Enum):
    """How strong a finding is. The highest one determines the decision."""
    REVIEW = 1            # a human has to judge
    REJECT = 2            # a policy rule is clearly broken
    MANDATORY_REVIEW = 3  # policy requires a human (rules 9 and 10)


@dataclass(frozen=True)
class Claim:
    id: str
    employee: str
    submitted_date: date
    amount_eur: Decimal
    description: str
    document: str


@dataclass(frozen=True)
class LineItem:
    description: str
    amount: Decimal
    category: str
    transport_mode: str   # public | taxi | other | none
    is_alcohol: bool
    is_personal: bool
    nights: int


@dataclass(frozen=True)
class Facts:
    """What the model extracted from one document and its claim description."""
    vendor_name: str
    vendor_tax_id: str
    document_number: str
    issue_date: Optional[date]
    currency: str
    total: Decimal
    is_credit_note: bool
    line_items: List[LineItem]
    purpose_is_clear: bool
    client_meal: bool
    client_name: str
    description_matches_document: bool
    private_use: bool
    concern: str
    explanation: str


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: Severity
    message: str


@dataclass
class Result:
    claim: Claim
    category: str
    amount_eur: Decimal
    decision: Decision
    reasoning: str
    findings: List[Finding] = field(default_factory=list)
    facts: Optional[Facts] = None
