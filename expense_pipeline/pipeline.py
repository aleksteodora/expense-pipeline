"""Orchestration: extract (AI) -> per-claim rules -> cross-claim rules -> decision."""
from __future__ import annotations

import csv
import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Callable, Dict, List

from .crosscheck import cross_check
from .llm import FatalLLMError, LLMError
from .models import Claim, Decision, Facts, Finding, Result, Severity
from .policy import approval_basis, decide, evaluate, main_category


def run(claims: List[Claim], documents: Path, extractor,
        log: Callable[[str], None] = print) -> List[Result]:
    facts: Dict[str, Facts] = {}
    pdfs: Dict[str, bytes] = {}
    errors: Dict[str, str] = {}
    for number, claim in enumerate(claims, 1):
        log(f"[{number}/{len(claims)}] claim {claim.id}: {claim.document}")
        try:
            pdfs[claim.id] = _read_document(documents, claim.document)
            facts[claim.id] = extractor.extract(claim, pdfs[claim.id])
        except FatalLLMError:
            raise
        except (LLMError, OSError) as exc:
            # Fail safe: one bad document never stops the run and is never auto-approved.
            errors[claim.id] = str(exc)
            log(f"  failed: {exc}")

    extra = cross_check(facts, pdfs)
    results = []
    for claim in claims:
        if claim.id in errors:
            finding = Finding("processing", Severity.REVIEW,
                              f"Automatic processing failed ({errors[claim.id]}); "
                              f"check the document by hand.")
            results.append(Result(claim, "other", claim.amount_eur, Decision.MANUAL_REVIEW,
                                  finding.message + " Amount is the claimed one.", [finding]))
            continue
        f = facts[claim.id]
        findings = extra.get(claim.id, []) + evaluate(claim, f)
        findings.sort(key=lambda item: -item.severity)
        # A foreign-currency total is not an EUR amount; keep the claimed EUR figure.
        amount = f.total if f.currency == "EUR" else claim.amount_eur
        results.append(Result(claim, main_category(f), amount, decide(findings),
                              explain(f, findings), findings, f))
    return results


def _read_document(documents: Path, name: str) -> bytes:
    path = (documents / name).resolve()
    if path.parent != documents.resolve():
        raise OSError(f"document name points outside the documents folder: {name}")
    return path.read_bytes()


def explain(facts: Facts, findings: List[Finding]) -> str:
    """Built from the rules that fired, so the text can never contradict the decision."""
    if findings:
        # A rejection states why it was rejected. A reviewer gets everything there is to check.
        if decide(findings) == Decision.REJECTED:
            findings = [f for f in findings if f.severity == Severity.REJECT]
        first, *rest = dict.fromkeys(f.message for f in findings)
        if not rest:
            return first
        # The assignment asks for one or two sentences: the rest share the second one.
        return f"{first} Also: {'; '.join(m.rstrip('.') for m in rest)}."
    text = facts.explanation.rstrip(".")
    return f"{text}. Approved: {approval_basis(facts)}; the amount matches the claim."


def _spreadsheet_safe(text: str) -> str:
    """Model text must not be executed as a formula when the CSV is opened in Excel."""
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def write_results(results: List[Result], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "category", "amount_eur", "decision", "reasoning"])
        for r in results:
            writer.writerow([r.claim.id, r.category, f"{r.amount_eur:.2f}",
                             r.decision.value, _spreadsheet_safe(r.reasoning)])


def write_audit(results: List[Result], path: Path, model: str) -> None:
    """Why each decision was made: extracted facts and every rule that fired."""
    records = [{
        "id": r.claim.id, "document": r.claim.document, "decision": r.decision.value,
        "model": model,
        "rules": [{"rule": f.rule, "severity": f.severity.name, "message": f.message}
                  for f in r.findings],
        "facts": asdict(r.facts) if r.facts else None,
    } for r in results]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, ensure_ascii=False, indent=1,
                               default=lambda v: str(v) if isinstance(v, Decimal)
                               else v.isoformat()), encoding="utf-8")
