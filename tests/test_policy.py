"""Boundary tests of the policy. No network and no API key needed."""
import unittest
from datetime import date

from expense_pipeline.crosscheck import cross_check
from expense_pipeline.models import (Claim, Decision, Facts, Finding, LineItem, Severity,
                                     money)
from expense_pipeline.pipeline import explain
from expense_pipeline.policy import decide, evaluate


def item(amount, category="meal", mode="none", alcohol=False, personal=False, nights=0):
    return LineItem("thing", money(amount), category, mode, alcohol, personal, nights)


def facts(items, **overrides):
    values = dict(vendor_name="V", vendor_tax_id="1", document_number="N1",
                  issue_date=date(2026, 12, 1), currency="EUR",
                  total=sum(i.amount for i in items), is_credit_note=False,
                  line_items=items, purpose_is_clear=True, client_meal=False,
                  client_name="", description_matches_document=True, concern="",
                  private_use=False,
                  explanation="x")
    values.update(overrides)
    return Facts(**values)


def outcome(f, claimed=None):
    claim = Claim("1", "A", date(2026, 12, 2),
                  money(f.total if claimed is None else claimed), "d", "d.pdf")
    return decide(evaluate(claim, f))


A, R, M = Decision.APPROVED, Decision.REJECTED, Decision.MANUAL_REVIEW


class PolicyBoundaries(unittest.TestCase):
    def test_meal_limits(self):
        client = dict(client_meal=True, client_name="Beta")
        self.assertEqual(outcome(facts([item("30.00")])), A)
        self.assertEqual(outcome(facts([item("30.01")])), R)
        self.assertEqual(outcome(facts([item(80)], **client)), A)
        self.assertEqual(outcome(facts([item("80.01")], **client)), R)
        self.assertEqual(outcome(facts([item(60)], client_meal=True)), R)

    def test_auto_approval_limit_is_inclusive(self):
        self.assertEqual(outcome(facts([item(200, "equipment")])), A)
        self.assertEqual(outcome(facts([item("200.01", "equipment")])), M)

    def test_accommodation_is_per_night(self):
        self.assertEqual(outcome(facts([item(240, "accommodation", nights=2)])), A)
        self.assertEqual(outcome(facts([item(300, "accommodation", nights=2)])), R)

    def test_alcohol_all_or_partial(self):
        self.assertEqual(outcome(facts([item(10, alcohol=True)])), R)
        self.assertEqual(outcome(facts([item(10), item(5, alcohol=True)])), M)

    def test_alcohol_does_not_use_up_the_meal_limit(self):
        self.assertEqual(outcome(facts([item(28), item(10, alcohol=True)])), M)

    def test_nothing_reimbursable_is_rejected(self):
        only_excluded = [item(5, alcohol=True), item(5, "equipment", personal=True)]
        self.assertEqual(outcome(facts(only_excluded)), R)

    def test_amount_must_match(self):
        self.assertEqual(outcome(facts([item(10)]), claimed=11), R)

    def test_credit_note_goes_to_review(self):
        self.assertEqual(outcome(facts([item(-20, "equipment")])), M)

    def test_public_transport_needs_no_purpose(self):
        ride = lambda mode: facts([item(9, "transport", mode)], purpose_is_clear=False)
        self.assertEqual(outcome(ride("public")), A)
        self.assertEqual(outcome(ride("taxi")), R)


    def test_private_use_is_rejected(self):
        ride = facts([item(14, "transport", "taxi")], private_use=True)
        self.assertEqual(outcome(ride), R)

    def test_foreign_currency_is_not_compared_with_eur_limits(self):
        dinner = facts([item(3000)], currency="RSD")
        self.assertEqual(outcome(dinner, claimed=25), M)


class CrossChecks(unittest.TestCase):
    def test_duplicate_under_another_file_name(self):
        f = facts([item(40, "services")])
        found = cross_check({"1": f, "2": f}, {"1": b"a", "2": b"b"})
        self.assertEqual({k: v[0].rule for k, v in found.items()},
                         {"1": "R9-duplicate", "2": "R9-duplicate"})

    def test_refunded_invoice_is_flagged(self):
        invoice = facts([item(12, "software")])
        note = facts([item(-12, "software")], document_number="N2")
        found = cross_check({"1": invoice, "2": note}, {"1": b"a", "2": b"b"})
        self.assertEqual(found["1"][0].rule, "refunded")
        self.assertIn("claim 1", found["2"][0].message)


class Reasoning(unittest.TestCase):
    def test_at_most_two_sentences(self):
        f = facts([item(95)], concern="Odd hour.", purpose_is_clear=True,
                  description_matches_document=False)
        claim = Claim("1", "A", date(2026, 12, 2), money(90), "d", "d.pdf")
        findings = evaluate(claim, f)
        findings.append(Finding("x", Severity.REVIEW, "Third thing."))
        self.assertEqual(explain(f, findings).count(". "), 1)

    def test_approval_names_the_limit(self):
        self.assertIn("meal 25.00 EUR (limit 30.00)", explain(facts([item(25)]), []))


if __name__ == "__main__":
    unittest.main()
