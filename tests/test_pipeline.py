"""The pipeline around the rules: failures, bad model output, bad input."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from expense_pipeline.extractor import parse_facts
from expense_pipeline.llm import InvalidResponse, LLMError
from expense_pipeline.loader import load_claims
from expense_pipeline.models import Claim, Decision, money
from expense_pipeline.pipeline import run


class FailingExtractor:
    def extract(self, claim, pdf):
        raise LLMError("service unavailable")


class Pipeline(unittest.TestCase):
    def test_failure_goes_to_review_and_the_run_continues(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a.pdf").write_bytes(b"%PDF")
            claims = [Claim(str(n), "A", date(2026, 12, 1), money(5), "d", name)
                      for n, name in enumerate(["a.pdf", "missing.pdf", "../x.pdf"], 1)]
            results = run(claims, Path(folder), FailingExtractor(), log=lambda _: None)
        self.assertEqual([r.decision for r in results], [Decision.MANUAL_REVIEW] * 3)

    def test_malformed_model_answer_is_rejected(self):
        for bad in ({}, {"line_items": []}, {"line_items": "x"}):
            with self.assertRaises(InvalidResponse):
                parse_facts(bad)

    def test_duplicate_claim_ids_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "claims.csv"
            path.write_text("id,employee,submitted_date,amount_eur,description,document\n"
                            + "1,A,2026-12-01,5,d,a.pdf\n" * 2, encoding="utf-8")
            with self.assertRaises(ValueError):
                load_claims(path)


if __name__ == "__main__":
    unittest.main()
