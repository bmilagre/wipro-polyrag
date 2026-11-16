"""Paired bootstrap over documents for macro-F1 of several extraction runs (TF1, value mode).

    uv run python scripts/bootstrap_extraction.py <gold dir> --split test \
        --run gliner=runs/a/final.jsonl --run slm=runs/b/final.jsonl --out ci.json

Every resample draws the same documents for all runs (paired), sums the per-document counts
(the same counts `score_extraction.py` uses) and recomputes F1 per field and the macro over the
nine core fields. Reports the macro-F1 with a percentile interval per run and the difference of
every run to the first run (`--reference` to choose another), with the share of resamples in
which the difference is <= 0. Fields without gold in a resample count as F1 0, as in the summaries.
"""
import argparse
import json
import random
from pathlib import Path

from wipro.extraction_scoring import CORE_FIELDS, DEFAULT_VALUE_NORM, VALUE_NORMS, score

KEYS = ('predictions', 'pred_hits', 'gold', 'gold_hits')


def load_jsonl(path: Path) -> dict:
    rows = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.strip():
            row = json.loads(line)
            rows[row['doc_id']] = row
    return rows


def per_doc_counts(results: dict, gold: dict, stage: str, value_norm: str) -> dict:
    out = {}
    for doc_id, g in gold.items():
        rep = score({doc_id: results[doc_id]} if doc_id in results else {}, {doc_id: g}, value_norm=value_norm)
        block = next(iter(rep['stages'][stage].values()), {})
        out[doc_id] = {f: tuple(block[f][k] for k in KEYS) if f in block else (0, 0, 0, 0) for f in CORE_FIELDS}
    return out


def macro(counts: dict, docs: list[str]) -> float:
    total = 0.0
    for f in CORE_FIELDS:
        pr = ph = go = gh = 0
        for d in docs:
            a, b, c, e = counts[d][f]
            pr += a; ph += b; go += c; gh += e
        p = ph / pr if pr else None
        r = gh / go if go else None
        if p is not None and r is not None and p + r:
            total += 2 * p * r / (p + r)
    return total / len(CORE_FIELDS)


def interval(values: list[float], level: float) -> tuple[float, float]:
    v = sorted(values)
    lo = v[int((1 - level) / 2 * len(v))]
    hi = v[min(len(v) - 1, int((1 + level) / 2 * len(v)))]
    return lo, hi


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('gold', type=Path)
    parser.add_argument('--run', action='append', required=True, help='name=path to candidates JSONL (repeatable)')
    parser.add_argument('--split', default='test')
    parser.add_argument('--stage', default='A', choices=('A', 'B'))
    parser.add_argument('--value-norm', choices=VALUE_NORMS, default=DEFAULT_VALUE_NORM)
    parser.add_argument('--reference', help='run name the differences refer to (default: first run)')
    parser.add_argument('--resamples', type=int, default=2000)
    parser.add_argument('--level', type=float, default=0.95)
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()

    gold = {}
    for path in sorted(args.gold.glob('*.json')):
        doc = json.loads(path.read_text(encoding='utf-8'))
        if doc.get('split') == args.split:
            gold[doc['doc_id']] = doc
    if not gold:
        parser.error(f'no gold documents for split {args.split}')
    runs = dict(r.split('=', 1) for r in args.run)
    ref = args.reference or next(iter(runs))
    if ref not in runs:
        parser.error(f'unknown reference {ref}')
    counts = {n: per_doc_counts(load_jsonl(Path(p)), gold, args.stage, args.value_norm) for n, p in runs.items()}
    docs = sorted(gold)
    point = {n: macro(c, docs) for n, c in counts.items()}
    rng = random.Random(args.seed)
    samples = {n: [] for n in runs}
    for _ in range(args.resamples):
        draw = [docs[rng.randrange(len(docs))] for _ in docs]
        for n, c in counts.items():
            samples[n].append(macro(c, draw))
    report = {'split': args.split, 'stage': args.stage, 'value_norm': args.value_norm, 'documents': len(docs),
              'resamples': args.resamples, 'level': args.level, 'seed': args.seed, 'reference': ref,
              'runs': {n: str(p) for n, p in runs.items()}, 'macro_f1': {}, 'difference_to_reference': {}}
    print(f'{args.split}, stage {args.stage}, {len(docs)} documents, {args.resamples} paired resamples, '
          f'{args.level:.0%} interval, value_norm {args.value_norm}')
    for n in runs:
        lo, hi = interval(samples[n], args.level)
        report['macro_f1'][n] = {'point': point[n], 'low': lo, 'high': hi}
        print(f'  {n:34} macro {point[n]:.4f}  [{lo:.4f}, {hi:.4f}]')
    for n in runs:
        if n == ref:
            continue
        diff = [a - b for a, b in zip(samples[n], samples[ref])]
        lo, hi = interval(diff, args.level)
        share = sum(1 for d in diff if d <= 0) / len(diff)
        report['difference_to_reference'][n] = {'point': point[n] - point[ref], 'low': lo, 'high': hi,
                                                'share_not_better': share}
        print(f'  {n + " - " + ref:60} {point[n] - point[ref]:+.4f}  [{lo:+.4f}, {hi:+.4f}]  P(diff<=0)={share:.3f}')
    if args.out:
        args.out.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
