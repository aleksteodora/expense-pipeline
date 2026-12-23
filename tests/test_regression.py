"""Replay the committed model answers offline and compare with the labelled decisions."""
import tempfile
import unittest
from pathlib import Path

from evals.evaluate import compare, read
from expense_pipeline.__main__ import DEFAULT_MODEL
from expense_pipeline.extractor import Extractor
from expense_pipeline.loader import load_claims
from expense_pipeline.pipeline import run, write_results

ROOT = Path(__file__).resolve().parent.parent


class Regression(unittest.TestCase):
    def test_all_labelled_claims(self):
        extractor = Extractor(None, DEFAULT_MODEL, ROOT / "cache")
        results = run(load_claims(ROOT / "data/claims.csv"), ROOT / "data/documents",
                      extractor, log=lambda _: None)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "results.csv"
            write_results(results, out)
            self.assertEqual(compare(read(ROOT / "evals/expected.csv"), read(out)), [])


if __name__ == "__main__":
    unittest.main()
