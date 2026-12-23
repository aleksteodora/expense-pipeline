# AI expense processing pipeline

Reads `claims.csv` and the PDF documents and writes `results.csv` with a category, amount,
decision (`APPROVED`, `REJECTED`, `MANUAL_REVIEW`) and a readable reason for every claim.

**Core idea: the model reads, the code decides.** An LLM is good at understanding messy
documents and vague descriptions; it is a poor place to keep money limits. So the model only
returns structured facts and judgments, and a small deterministic rule engine makes the decision.

## How to run

Requires Python 3.9+. No packages to install.

1. Create a key at <https://aistudio.google.com/api-keys>.
2. Copy `.env.example` to `.env` and set `GEMINI_API_KEY=...` (`.env` is git-ignored).
3. Run:

```bash
python -m expense_pipeline --no-cache   # live run: every document goes to the model, ~4 min
python -m expense_pipeline              # reuses cached answers, asks the model only for new ones
python -m expense_pipeline --replay     # offline, cached answers only, no key needed
python -m unittest -v                   # rules, retries, failures, offline regression
python -m evals.evaluate results.csv    # compare with the expected answers
```

The model's answers from the committed run are in `cache/`, so without `--no-cache` an unchanged
checkout finishes in seconds and makes no API calls. Every run prints how many answers were live
and how many came from the cache.

Use `py` instead of `python` on Windows if needed. `--help` lists all options.

## Project structure

| Path | Responsibility |
|---|---|
| `expense_pipeline/loader.py` | read and validate `claims.csv` |
| `expense_pipeline/llm.py` | Gemini client: rate limit, retries, structured output |
| `expense_pipeline/extractor.py` | prompt, schema, answer validation, cache |
| `expense_pipeline/policy.py` | one function per policy rule |
| `policy.json` | the policy's limits, loaded at start |
| `expense_pipeline/policy_config.py` | loads the limits, lists categories |
| `expense_pipeline/crosscheck.py` | duplicates and refunds across claims |
| `expense_pipeline/pipeline.py` | orchestration and outputs |
| `tests/`, `evals/` | unit tests, offline regression, labelled expectations |

## Model and why

Google Gemini, `gemini-flash-lite-latest` (override with `GEMINI_MODEL`):
free tier with enough daily requests for this job, reads PDFs natively (so scanned receipts
need no separate OCR step in the code), and supports schema-constrained JSON output. A small
model is enough because it is not asked to apply the policy.

## How a result is produced

```
claims.csv + PDF
   -> extractor   one model call per claim: line items, flags, judgments (fixed JSON schema)
   -> validation  types and values checked; invalid answer is retried once
   -> policy      pure functions, one finding per broken or uncertain rule
   -> crosscheck  rules that need all claims: duplicates, refunds
   -> decision    strongest finding wins -> results.csv + output/audit.json
```

**Decision precedence:** mandatory review (duplicate, credit note) > rejection (a rule is
clearly broken) > review (a human has to judge) > approval (no finding at all).

**Who decides what**

| Model (understanding) | Code (deterministic) |
|---|---|
| line items and their categories | limits and their boundaries |
| alcohol, personal item and private use flags | amount match, per-night price |
| is the business purpose clear | duplicates and refunds |
| does the description fit the document | final decision and reasoning text |
| something implausible (time, date) | |

**Engineering choices**

- *Fail safe.* An error on one document never stops the run and never approves it; it becomes
  `MANUAL_REVIEW`. A bad key stops the run immediately. If every document fails, the previous
  results are not overwritten.
- *Rate limits.* A sliding-window limiter (12 requests/min by default); 429 and 5xx are retried
  with exponential backoff, jitter and the server's retry hint.
- *Reproducibility.* Temperature 0, and answers are cached under a hash of model, prompt,
  schema, description and PDF, so any change invalidates exactly what it should.
- *Money* is `Decimal`, never float.
- *Untrusted input.* Documents and descriptions are passed as data; the model has no field in
  which to approve anything. Injected text could still distort the extracted facts, which the
  amount and line-sum checks only partly catch. The claimed amount is not sent to the model, so
  it cannot be anchored by it.
- *Auditability.* `output/audit.json` records the extracted facts and every rule that fired.

**Where the policy lives.** The numbers are in `policy.json` and can be changed without
touching code. The logic of each rule is a small function in `policy.py`. The policy text is
deliberately not handed to the model to apply: the same claim must always get the same
decision, and every rule must be testable.

## Cases worth a look

| Claims | What happens | Decision |
|---|---|---|
| 1 | "Lunch with client", but the receipt is only beer and brandy | REJECTED |
| 17 | 140 EUR hotel bill is a 110 EUR night plus dinner and parking | APPROVED |
| 8 and 23, 21 and 25 | the same receipt under two file names | MANUAL_REVIEW |
| 33 | "business meeting" taxi at 03:10 on a Saturday | MANUAL_REVIEW |
| 38 and 35 | an invoice that a later credit note refunds | MANUAL_REVIEW |

## Interpretations of the policy

The policy leaves some cases open. These are explicit choices, easy to change:

| Case | Choice | Reason |
|---|---|---|
| No clear business purpose | REJECTED | rule 7 is a requirement |
| Amount does not match | REJECTED | rule 8; the employee can resubmit correctly |
| Only alcohol / personal items | REJECTED | nothing is reimbursable |
| Mixed with alcohol / personal items | MANUAL_REVIEW | a person deducts that part; limits apply to the rest |
| Hotel bill with dinner and parking | rules applied per line | 120 EUR is a per-night limit |
| Public transport | no purpose check | rule 2 says "always approved" |
| Meal for several people | limit applies per claim | the policy gives no per-person limit |
| Private use (e.g. taxi to a party) | REJECTED | rules 2 and 6 |
| Foreign currency | MANUAL_REVIEW, claimed EUR kept | no exchange rates; limits are in EUR |
| Invoice later refunded by a credit note | MANUAL_REVIEW | the money may already have been returned |
| `other` category over 200 EUR | MANUAL_REVIEW | conservative reading of rule 4 |

## Result of the committed run

`results.csv` matches the expected answers in `evals/expected.csv` on all 40 decisions,
amounts and categories. This is not proof of generalisation: the expected answers and the prompt
were written for this same set of documents.

## Protection against regressions (bonus)

Implemented:

- unit tests on the limit boundaries, retries and failure handling (no network),
- `tests/test_regression.py` replays the committed model answers and compares every claim with
  `evals/expected.csv`, so a change in the rules that alters any decision fails the tests
  without needing an API key.

To change the prompt or model: run with `--no-cache` (or delete `cache/`, since a new prompt
does not reuse old answers), run `python -m evals.evaluate results.csv`, and accept the change
only with zero new wrong approvals, which the script highlights because they cost money.
Commit the new cache with the change. Next steps would be repeating live runs to measure how
stable the model is, and adding every case a reviewer overrides to the labelled set.

## What I would improve with more time

- A larger and harder labelled set (scans, photos, other currencies, injected instructions);
  40 documents from one batch cannot show how well this generalises.
- A second model pass only for low-confidence or rejected claims.
- Near-duplicate detection (rescans, edited numbers) and a history across months.
- Currency conversion at the document date.
- A small review UI for the `MANUAL_REVIEW` queue.
