"""Evaluate a retrieval run against testkatalog cases (Muss / Darf-nicht).

    uv run python scripts/evaluate_testkatalog.py runs/v1-<zeit>/retrieval.jsonl \
        annotations/testkatalog <wipro-rag-datasets>/datasets/redwood-contracts-ext/build/testkatalog \
        --out runs/v1-<zeit>/testkatalog.json

Prints the per-class summary; --out additionally writes per-query details.
"""
import argparse
import json
from pathlib import Path

from wipro.testkatalog import evaluate, load_cases


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("retrieval", type=Path, help="retrieval.jsonl from `wipro evaluate`")
    parser.add_argument("testkatalog", type=Path, nargs="+", help="one or more testkatalog folders")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.retrieval.read_text(encoding="utf-8").splitlines() if line.strip()]
    result = evaluate(rows, load_cases(args.testkatalog))
    if args.out:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"summary_by_split": result["summary_by_split"],
                      "unmatched_cases": len(result["unmatched_cases"])},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
