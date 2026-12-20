"""Recompute V1 metrics and categories from saved hits and frozen question labels."""
import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median


def read(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('retrieval', type=Path)
    parser.add_argument('questions', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    raw = read(args.retrieval)
    rows = [r for r in raw if 'query_id' in r]
    questions = read(args.questions)
    lookup = {q['query_id']: q for q in questions}
    if len(lookup) != len(questions) or len({r['query_id'] for r in rows}) != len(rows):
        raise ValueError('Duplicate question/result IDs')
    if {r['query_id'] for r in rows} != lookup.keys():
        raise ValueError('Question/result ID sets differ')
    groups = defaultdict(list)
    for row in rows:
        gold = set(lookup[row['query_id']]['relevant_doc_ids'])
        ranked = [h['doc_id'] for h in row['hits'][:5]]
        rank = next((i for i, d in enumerate(ranked, 1) if d in gold), None)
        rec = len(gold & set(ranked)) / len(gold) if gold else None
        mrr = (1 / rank if rank else 0.0) if gold else None
        if (rec != row['metrics']['recall_at_5'] or mrr != row['metrics']['mrr_at_5']
                or len(gold) != row['metrics']['relevant_documents']):
            raise ValueError(f"Metric mismatch: {row['query_id']}")
        groups[lookup[row['query_id']]['question_type']].append(row)
    eligible = [r for r in rows if r['metrics']['recall_at_5'] is not None]
    times = sorted(r['elapsed_seconds'] for r in rows)
    pos = (len(times)-1)*.95
    lo = int(pos)
    p95 = times[lo] + (pos-lo)*(times[min(lo+1, len(times)-1)]-times[lo])
    result = {
        'questions': len(rows), 'eligible_questions': len(eligible),
        'recall_at_5': mean(r['metrics']['recall_at_5'] for r in eligible),
        'mrr_at_5': mean(r['metrics']['mrr_at_5'] for r in eligible),
        'latency_seconds': {'median': median(times), 'p95_linear': p95,
                            'mean': mean(times), 'min': min(times), 'max': max(times),
                            'sum': sum(times)},
        'questions_with_duplicate_document_hits': sum(
            len({h['doc_id'] for h in r['hits']}) < len(r['hits']) for r in rows),
        'unique_documents_per_query': dict(sorted(Counter(
            len({h['doc_id'] for h in r['hits']}) for r in rows).items())),
        'gold_sets_larger_than_five': sum(len(set(q['relevant_doc_ids'])) > 5 for q in questions),
        'config_ids': sorted({r['config_id'] for r in rows}),
        'input_sha256': {name: hashlib.sha256(path.read_bytes()).hexdigest()
                         for name, path in [('retrieval.jsonl', args.retrieval),
                                            ('questions.jsonl', args.questions)]},
    }
    for name in ('recall_at_5', 'mrr_at_5'):
        if abs(result[name] - raw[-1]['summary'][name]) > 1e-12:
            raise ValueError('Aggregate summary mismatch')
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out/'analysis.json').write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    with (args.out/'by_question_type.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['question_type','questions','eligible','recall_at_5','mrr_at_5','zero_recall'])
        for category, values in sorted(groups.items()):
            valid = [r for r in values if r['metrics']['recall_at_5'] is not None]
            writer.writerow([category,len(values),len(valid),
                mean(r['metrics']['recall_at_5'] for r in valid) if valid else '',
                mean(r['metrics']['mrr_at_5'] for r in valid) if valid else '',
                sum(r['metrics']['recall_at_5']==0 for r in valid)])
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
