"""Paired bootstrap for retrieval metrics of several runs over the same questions (E51).

    uv run python scripts/bootstrap_retrieval.py --cluster family --reference v1 \
        --run v1=<dir>/v1/retrieval.jsonl --run v2=<dir>/v2/retrieval.jsonl --run v3=<dir>/v3/retrieval.jsonl \
        --out ci.json

Per question: recall_at_5 and mrr_at_5 from the `metrics` of `wipro evaluate` (questions without
relevance labels are left out of these two), and, if a `testkatalog.json` from
`scripts/evaluate_testkatalog.py` lies next to the run, Muss-Recall@5 (`muss_recall`) and whether at
least one Darf-nicht document is in the top 5 (`invalid_doc`).

`--cluster family` draws whole Redwood families (query id `<class>-<area>-<family>-<n>`, e.g.
`Z2-GPU-NFC-04` -> `GPU-NFC`), because questions of the same time line are not independent;
`--cluster question` draws single questions (EnterpriseRAG). Every resample draws the same clusters
for all runs (paired). Reports the mean per run with a percentile interval and the difference of
every run to the reference with its interval and the share of resamples with difference <= 0.
"""
import argparse
import json
import random
import re
from pathlib import Path

METRICS = ('recall_at_5', 'mrr_at_5', 'muss_recall', 'invalid_doc')
FAMILY = re.compile(r'^[A-Z0-9]+-([A-Z]+-[A-Z]+)-\d+$')


def load_run(path: Path) -> dict[str, dict]:
    values = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        row = json.loads(line) if line.strip() else {}
        if 'query_id' in row:
            m = row.get('metrics') or {}
            values[row['query_id']] = {'recall_at_5': m.get('recall_at_5'), 'mrr_at_5': m.get('mrr_at_5'),
                                       'muss_recall': None, 'invalid_doc': None}
    kat = path.parent / 'testkatalog.json'
    if kat.exists():
        for q in json.loads(kat.read_text(encoding='utf-8'))['per_query']:
            if q['query_id'] in values:
                values[q['query_id']]['muss_recall'] = q['recall']
                values[q['query_id']]['invalid_doc'] = float(bool(q['zeitlich'] or q['fachlich']))
    return values


def cluster_of(query_id: str, mode: str) -> str:
    if mode == 'question':
        return query_id
    m = FAMILY.match(query_id)
    if not m:
        raise ValueError(f'{query_id}: no Redwood family in the query id; use --cluster question')
    return m.group(1)


def mean(runs_values: dict, questions: list[str], metric: str):
    xs = [runs_values[q][metric] for q in questions if runs_values[q][metric] is not None]
    return sum(xs) / len(xs) if xs else None


def percentile(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, max(0, int(round(p * (len(xs) - 1)))))]


def bootstrap(runs: dict[str, dict], cluster: str, reference: str, resamples: int = 2000,
              level: float = 0.95, seed: int = 0, metrics: tuple[str, ...] = METRICS) -> dict:
    questions = sorted(next(iter(runs.values())))
    for name, values in runs.items():
        if sorted(values) != questions:
            raise ValueError(f'run {name} has other questions than the first run (not paired)')
    groups: dict[str, list[str]] = {}
    for q in questions:
        groups.setdefault(cluster_of(q, cluster), []).append(q)
    keys = sorted(groups)
    rng = random.Random(seed)
    draws = [[q for k in (rng.choice(keys) for _ in keys) for q in groups[k]] for _ in range(resamples)]
    lo, hi = (1 - level) / 2, 1 - (1 - level) / 2
    result = {'cluster': cluster, 'clusters': len(keys), 'questions': len(questions), 'resamples': resamples,
              'level': level, 'seed': seed, 'reference': reference, 'metrics': {}}
    for metric in metrics:
        point = {name: mean(values, questions, metric) for name, values in runs.items()}
        if all(v is None for v in point.values()):
            continue
        block = {'runs': {}, 'differences': {}}
        samples = {name: [mean(values, d, metric) for d in draws] for name, values in runs.items()}
        for name in runs:
            s = [x for x in samples[name] if x is not None]
            block['runs'][name] = {'mean': point[name], 'interval': [percentile(s, lo), percentile(s, hi)]}
        for name in runs:
            if name == reference:
                continue
            diffs = [a - b for a, b in zip(samples[name], samples[reference]) if a is not None and b is not None]
            block['differences'][f'{name} - {reference}'] = {
                'difference': point[name] - point[reference],
                'interval': [percentile(diffs, lo), percentile(diffs, hi)],
                'share_le_0': sum(d <= 0 for d in diffs) / len(diffs)}
        result['metrics'][metric] = block
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--run', action='append', required=True, help='name=path to retrieval.jsonl (repeatable)')
    parser.add_argument('--cluster', choices=('family', 'question'), required=True)
    parser.add_argument('--reference', help='run the differences refer to (default: first run)')
    parser.add_argument('--resamples', type=int, default=2000)
    parser.add_argument('--level', type=float, default=0.95)
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args(argv)
    runs = {}
    for item in args.run:
        name, _, path = item.partition('=')
        runs[name] = load_run(Path(path))
    reference = args.reference or next(iter(runs))
    result = bootstrap(runs, args.cluster, reference, args.resamples, args.level, args.seed)
    print(f"{result['questions']} questions in {result['clusters']} clusters ({args.cluster}), "
          f"{args.resamples} paired resamples, {args.level:.0%} interval")
    for metric, block in result['metrics'].items():
        print(f'== {metric}')
        for name, r in block['runs'].items():
            print(f"  {name:12} {r['mean']:.4f}  [{r['interval'][0]:.4f}, {r['interval'][1]:.4f}]")
        for name, d in block['differences'].items():
            print(f"  {name:20} {d['difference']:+.4f}  [{d['interval'][0]:+.4f}, {d['interval'][1]:+.4f}]  "
                  f"P(diff<=0)={d['share_le_0']:.3f}")
    if args.out:
        args.out.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
