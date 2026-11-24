"""Score document form and business category (E42) against the Redwood gold.

    uv run python scripts/score_document_category.py runs/<lauf>/candidates.jsonl <gold-folder> \
        <corpus.jsonl> --split development --out runs/<lauf>/score-document-category-dev.json

The gold keeps one `document_type` label per document, mixing forms and categories. It is mapped
here, without changing the gold files:
- a category label (`wipro.document_category.CATEGORIES`) is the category gold;
- a form label (`chat_thread`, `finance_ticket` ...) means "no category"; its form is the form gold.
Predictions are the typed column values `attribute_projection.project` would write.

Category counts per document: TP = predicted category equals gold, FP = predicted category differs
from gold (including gold "no category"), FN = gold category not predicted. "No category" is
counted separately (correct when both are empty).
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from wipro.attribute_projection import project
from wipro.corpus import read_jsonl
from wipro.document_category import CATEGORIES, FORM_LABELS


def gold_label(path: Path) -> tuple[str, str | None]:
    data = json.loads(path.read_text(encoding='utf-8'))
    values = data['fields'].get('document_type', {}).get('values', [])
    labels = {v['raw_value'] for v in values if v.get('raw_value')}
    if len(labels) > 1:
        raise ValueError(f'{path.name}: several gold document types {sorted(labels)}')
    return data['split'], next(iter(labels), None)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('predictions', type=Path, help='extraction-candidates-v2 JSONL after the rules')
    parser.add_argument('gold', type=Path, help='folder with gold annotation files (*.json)')
    parser.add_argument('corpus', type=Path, help='corpus JSONL (source_metadata.source_type)')
    parser.add_argument('--split', action='append', help='only these splits (repeatable); default all')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()

    gold = {}
    for path in sorted(args.gold.glob('*.json')):
        split, label = gold_label(path)
        if not args.split or split in args.split:
            gold[path.stem] = label
    sources = {d.doc_id: d.source_metadata.get('source_type') for d in read_jsonl(args.corpus) if d.doc_id in gold}
    predicted = {}
    for line in args.predictions.read_text(encoding='utf-8').splitlines():
        if line.strip():
            row = json.loads(line)
            if row['doc_id'] in gold:
                predicted[row['doc_id']] = project(row['candidates'], sources.get(row['doc_id']))
    missing = sorted(set(gold) - set(predicted))
    if missing:
        parser.error(f'{len(missing)} gold documents have no prediction, e.g. {missing[:3]}')

    c = Counter()
    errors, confusion = [], Counter()
    for doc_id, label in sorted(gold.items()):
        p = predicted[doc_id]
        if label is not None and label not in CATEGORIES and label not in FORM_LABELS:
            parser.error(f'{doc_id}: gold label {label!r} is neither a category nor a form label')
        gold_category = label if label in CATEGORIES else None
        gold_form = FORM_LABELS.get(label)
        pred = p['document_type']
        c['documents'] += 1
        if gold_form is not None:
            c['form_gold'] += 1
            c['form_correct'] += p['document_form'] == gold_form
        if gold_category is None and pred is None:
            c['no_category_correct'] += 1
        if gold_category is not None:
            c['gold'] += 1
        if pred is not None:
            c['predictions'] += 1
        if pred is not None and pred == gold_category:
            c['tp'] += 1
        else:
            if pred is not None:
                c['fp'] += 1
            if gold_category is not None:
                c['fn'] += 1
            if pred != gold_category:
                errors.append({'doc_id': doc_id, 'source_type': sources.get(doc_id), 'gold': label,
                               'gold_category': gold_category, 'predicted': pred})
                confusion[(gold_category or '-', pred or '-')] += 1
    c['no_category_gold'] = c['documents'] - c['gold']
    precision = c['tp'] / c['predictions'] if c['predictions'] else None
    recall = c['tp'] / c['gold'] if c['gold'] else None
    report = {
        'splits': args.split or 'all', 'counts': dict(c),
        'category': {'precision': precision, 'recall': recall,
                     'f1': 2 * precision * recall / (precision + recall) if precision and recall else None},
        'no_category_accuracy': c['no_category_correct'] / c['no_category_gold'] if c['no_category_gold'] else None,
        'form_accuracy': c['form_correct'] / c['form_gold'] if c['form_gold'] else None,
        'confusion': [{'gold': g, 'predicted': p, 'documents': n} for (g, p), n in confusion.most_common()],
        'errors': errors,
        'inputs': {'predictions': str(args.predictions), 'gold': str(args.gold), 'corpus': str(args.corpus)},
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('splits', 'counts', 'category', 'no_category_accuracy',
                                             'form_accuracy', 'confusion')}, indent=2))


if __name__ == '__main__':
    main()
