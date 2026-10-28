"""Compare two saved retrieval runs: identical rankings per question and latency spread."""
import argparse
import json
from pathlib import Path
from statistics import mean, median


def read(path):
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return {r['query_id']: r for r in rows if 'query_id' in r}


def latency(rows):
    times = sorted(r['elapsed_seconds'] for r in rows.values())
    pos = (len(times)-1)*.95
    lo = int(pos)
    p95 = times[lo] + (pos-lo)*(times[min(lo+1, len(times)-1)]-times[lo])
    return {'median': median(times), 'p95_linear': p95, 'mean': mean(times),
            'min': min(times), 'max': max(times), 'sum': sum(times)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('first', type=Path)
    parser.add_argument('second', type=Path)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    a, b = read(args.first), read(args.second)
    if a.keys() != b.keys():
        raise ValueError('Question ID sets differ')
    order_diff, metric_diff, max_sim_delta = [], [], 0.0
    for qid in sorted(a):
        ha, hb = a[qid]['hits'], b[qid]['hits']
        if [h['chunk_id'] for h in ha] != [h['chunk_id'] for h in hb]:
            order_diff.append(qid)
        else:
            max_sim_delta = max([max_sim_delta] + [abs(x['cosine_similarity'] - y['cosine_similarity'])
                                                   for x, y in zip(ha, hb)])
        if a[qid]['metrics'] != b[qid]['metrics']:
            metric_diff.append(qid)
    result = {
        'questions': len(a),
        'identical_chunk_rankings': len(a) - len(order_diff),
        'differing_chunk_rankings': order_diff,
        'differing_metrics': metric_diff,
        'max_cosine_similarity_delta_on_identical_rankings': max_sim_delta,
        'config_ids': {'first': sorted({r['config_id'] for r in a.values()}),
                       'second': sorted({r['config_id'] for r in b.values()})},
        'latency_seconds': {'first': latency(a), 'second': latency(b)},
    }
    text = json.dumps(result, indent=2)+'\n'
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out/'comparison.json').write_text(text)
    print(text, end='')


if __name__ == '__main__':
    main()
