"""Score extraction candidates against gold annotations (TF1, stages A/B per E36).

    uv run python scripts/score_extraction.py runs/<lauf>/candidates.jsonl \
        <wipro-rag-datasets>/datasets/redwood-contracts-ext/build/extraktion \
        --split test --out runs/<lauf>/tf1-redwood.json

Gold folders: Redwood `build/extraktion`, CUAD `<out>/extraktion` (span mode, E34) or
`annotations/extraktion`. Report each gold source separately. Prints F1 per stage, block and field;
--out writes the full counts.
"""
import argparse
import json
from pathlib import Path

from wipro.extraction_scoring import DEFAULT_ROLE_WORDS, DEFAULT_VALUE_NORM, VALUE_NORMS, score
from wipro.extraction_schema import DEFAULT_LABELS_PACK, LABELS_PACKS, load_labels_pack


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('predictions', type=Path, help='extraction-candidates-v2 JSONL')
    parser.add_argument('gold', type=Path, help='folder with gold annotation files (*.json)')
    parser.add_argument('--split', action='append', help='only these splits (repeatable); default all')
    parser.add_argument('--labels-pack', choices=LABELS_PACKS,
                        help='fields to score; inferred from versioned rows, otherwise the nine TF1 fields')
    parser.add_argument('--overlap', type=float, default=0.5, help='span mode: share of predicted characters inside gold')
    parser.add_argument('--role-words', type=Path, help='file with one role word per line (span mode, organization_name)')
    parser.add_argument('--value-norm', choices=VALUE_NORMS, default=DEFAULT_VALUE_NORM,
                        help='product-lenient-v1 (official, product rule product-v2) or strict (results before 2026-11-15)')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    if not 0 < args.overlap <= 1:
        parser.error('--overlap must be in (0, 1].')

    results = {}
    for line in args.predictions.read_text(encoding='utf-8').splitlines():
        if line.strip():
            row = json.loads(line)
            if row['doc_id'] in results:
                parser.error(f"duplicate prediction for {row['doc_id']}")
            results[row['doc_id']] = row
    gold = {}
    for path in sorted(args.gold.glob('*.json')):
        doc = json.loads(path.read_text(encoding='utf-8'))
        gold[doc['doc_id']] = doc
    if not gold:
        parser.error(f'no gold files in {args.gold}')
    profiles = {r['labels_pack'] for r in results.values() if r.get('labels_pack')}
    if args.labels_pack is None and len(profiles) > 1:
        parser.error('Mixed labels packs; select --labels-pack explicitly.')
    profile = args.labels_pack or (next(iter(profiles)) if profiles else DEFAULT_LABELS_PACK)
    if profile not in LABELS_PACKS:
        parser.error(f'Unknown labels pack in predictions: {profile}')
    fields = tuple(load_labels_pack(profile))
    role_words = DEFAULT_ROLE_WORDS
    if args.role_words:
        role_words = frozenset(w.strip().casefold() for w in args.role_words.read_text(encoding='utf-8').splitlines() if w.strip())

    report = score(results, gold, overlap=args.overlap, role_words=role_words,
                   splits=tuple(args.split) if args.split else None, value_norm=args.value_norm, fields=fields)
    report['labels_pack'] = profile
    report['inputs'] = {'predictions': str(args.predictions), 'gold': str(args.gold)}
    if args.out:
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    fmt = lambda x: '   –  ' if x is None else f'{x:6.3f}'
    print(f"documents {report['documents']}, missing predictions {len(report['missing_predictions'])}")
    for stage, blocks in report['stages'].items():
        for block, fields in blocks.items():
            print(f'\n[{stage}] {block}')
            print(f"  {'field':30} {'P':>6} {'R':>6} {'F1':>6}  pred  gold  invalid  unscored")
            for field, m in fields.items():
                print(f"  {field:30} {fmt(m['precision'])} {fmt(m['recall'])} {fmt(m['f1'])}"
                      f"  {m['predictions']:4}  {m['gold']:4}  {m['invalid_evidence']:7}  {m['unscored_predictions']:8}")


if __name__ == '__main__':
    main()
