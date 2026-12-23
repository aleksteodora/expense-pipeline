"""Command line entry point: python -m expense_pipeline"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from pathlib import Path

from .extractor import Extractor
from .llm import FatalLLMError, GeminiClient, RateLimiter
from .loader import load_claims
from .pipeline import run, write_audit, write_results

DEFAULT_MODEL = "gemini-flash-lite-latest"


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, separator, value = line.partition("=")
        if separator and not key.strip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path, default=Path("results.csv"))
    parser.add_argument("--audit", type=Path, default=Path("output/audit.json"))
    parser.add_argument("--cache", type=Path, default=Path("cache"))
    parser.add_argument("--rpm", type=int, default=12, help="requests per minute (free tier: ~15)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--no-cache", action="store_true", help="ask the model again")
    mode.add_argument("--replay", action="store_true", help="offline, cached answers only")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # legacy Windows code pages

    load_dotenv(Path(".env"))
    model = os.environ.get("GEMINI_MODEL", DEFAULT_MODEL)
    client = None
    if not args.replay:
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            print("GEMINI_API_KEY is not set (see README.md), or use --replay.", file=sys.stderr)
            return 2
        client = GeminiClient(key, model, RateLimiter(args.rpm))

    try:
        claims = load_claims(args.data / "claims.csv")
    except (OSError, ValueError, ArithmeticError) as exc:
        print(f"Cannot read the claims: {exc}", file=sys.stderr)
        return 2
    extractor = Extractor(client, model, args.cache, use_cache=not args.no_cache)
    try:
        results = run(claims, args.data / "documents", extractor)
    except FatalLLMError as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 2

    failed = sum(any(f.rule == "processing" for f in r.findings) for r in results)
    if failed == len(results) and results:
        print("Every document failed; existing results were left untouched.", file=sys.stderr)
        return 1
    write_results(results, args.out)
    write_audit(results, args.audit, model)
    counts = Counter(r.decision.value for r in results)
    print(f"\n{len(results)} claims: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    print(f"Model answers: {extractor.live_answers} live, "
          f"{extractor.cached_answers} from cache")
    print(f"Results: {args.out}   Audit trail: {args.audit}")
    if failed:
        print(f"WARNING: {failed} document(s) could not be processed; run again to retry them.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
