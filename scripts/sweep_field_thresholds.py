"""Choose one score threshold per field on development (stage A F1), for later freezing.

    uv run python scripts/sweep_field_thresholds.py runs/<dev-lauf>/candidates.jsonl \
        <gold-folder> --split development --out runs/<dev-lauf>/field-thresholds.json

The run must use a low extraction threshold (e.g. 0.3) so that higher per-field thresholds can be
simulated by filtering. Ties go to the lower threshold. Only use development splits here.
Value normalization defaults to `strict`: the frozen thresholds (docs/manifeste/gliner-field-thresholds-*.json,
14.11.2026) were chosen before `product-lenient-v1` existed, i.e. with strict scoring, like run_eval.sh.
"""
import argparse
import json
from pathlib import Path

from wipro.candidate_postprocess import field_thresholds
from wipro.extraction_scoring import CORE_FIELDS, VALUE_NORMS, score

GRID = tuple(round(0.3 + 0.05 * i, 2) for i in range(14))  # 0.30 .. 0.95


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('candidates', type=Path)
    parser.add_argument('gold', type=Path)
    parser.add_argument('--split', required=True)
    parser.add_argument('--stage', default='A')
    parser.add_argument('--value-norm', choices=VALUE_NORMS, default='strict',
                        help='value normalization for scoring (default strict, as for the frozen thresholds)')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if 'test' in args.split:
        parser.error('Choose thresholds on development only.')
    rows = [json.loads(l) for l in args.candidates.read_text(encoding='utf-8').splitlines() if l.strip()]
    gold = {}
    for path in sorted(args.gold.glob('*.json')):
        doc = json.loads(path.read_text(encoding='utf-8'))
        gold[doc['doc_id']] = doc
    curves = {f: {} for f in CORE_FIELDS}
    for t in GRID:
        results = {}
        for r in rows:
            kept, _ = field_thresholds(r['candidates'], {f: t for f in CORE_FIELDS})
            results[r['doc_id']] = {**r, 'candidates': kept}
        report = score(results, gold, splits=(args.split,), value_norm=args.value_norm)
        for block in report['stages'][args.stage].values():
            for f in CORE_FIELDS:
                if f in block and block[f]['f1'] is not None:
                    curves[f][t] = block[f]['f1']
    best = {}
    for f, curve in curves.items():
        if curve:
            best[f] = max(curve, key=lambda t: (curve[t], -t))
    out = {'split': args.split, 'stage': args.stage, 'value_norm': args.value_norm, 'grid': GRID, 'thresholds': best,
           'f1_at_best': {f: curves[f][t] for f, t in best.items()},
           'curves': {f: {str(t): v for t, v in c.items()} for f, c in curves.items()},
           'source': str(args.candidates)}
    args.out.write_text(json.dumps(out, indent=2) + '\n', encoding='utf-8')
    for f, t in best.items():
        print(f'{f:22} t={t:.2f}  F1={curves[f][t]:.3f}  (at 0.50: {curves[f].get(0.5, float("nan")):.3f})')


if __name__ == '__main__':
    main()
