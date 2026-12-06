"""Post-hoc sensitivity analysis of the ablation V3-T on the Redwood test (E52); additional experiment, not E51.

    uv run python scripts/sensitivity_v3t.py --questions <haupt>/fragen/test.jsonl \
        --run v1=<haupt>/test-antworten/gesamt/v1/retrieval.jsonl \
        --run v3=<haupt>/test-antworten/gesamt/v3/retrieval.jsonl \
        --run v3t=<ablation>/v3t-test/gesamt/v3t/retrieval.jsonl \
        --testkatalog annotations/testkatalog <dataset>/testkatalog --out sensitivity.md

Reports from the existing retrieval runs (no new measurement):
1. Recall, MRR, Muss-Recall and the share of questions with a Darf-nicht document for top k = 1, 2, 3, 5
   (the first k hits of the logged top 5), plus "Muss before Darf-nicht": all Muss documents in the
   top 5 and ranked before the first Darf-nicht document.
2. Rank and origin (graph / all_admissible fill) of Darf-nicht hits.
3. Strata: the V3-T rule fires (`admitted_types` logged and not empty) or not.
4. Per-question wins / losses / ties and whether lost relevant documents are Muss or Darf.
5. Paired bootstrap over families and over questions, and an exact sign-flip test over family means.
"""
import argparse
import itertools
import json
import random
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from wipro.testkatalog import load_cases

FAMILY = re.compile(r'^[A-Z0-9]+-([A-Z]+-[A-Z]+)-\d+$')
METRICS = ('recall', 'mrr', 'muss', 'invalid')
LABEL = {'recall': 'Recall', 'mrr': 'MRR', 'muss': 'Muss-Recall', 'invalid': 'Darf-nicht-Anteil'}


def load_rows(path: Path) -> dict[str, dict]:
    rows = (json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip())
    return {r['query_id']: r for r in rows if 'query_id' in r}


class Data:
    def __init__(self, runs, questions, cases):
        self.runs, self.questions, self.cases = runs, questions, cases
        self.qids = sorted(questions)
        for name, rows in runs.items():
            if sorted(rows) != self.qids:
                raise ValueError(f'run {name} has other questions than the question file')
        missing = [q for q in self.qids if q not in cases]
        if missing:
            raise ValueError(f'no testkatalog case for {missing[:5]}')
        self._cache = {}

    def docs(self, run, q, k=5):
        return [h['doc_id'] for h in self.runs[run][q]['hits'][:k]]

    def bad(self, q):
        return {e['doc_id']: e['grund'] for e in self.cases[q].get('darf_nicht', [])}

    def metric(self, run, q, k, name):
        key = (run, q, k)
        if key not in self._cache:
            docs = self.docs(run, q, k)
            rel = set(self.questions[q]['relevant_doc_ids'])
            muss = set(self.cases[q].get('muss', []))
            rank = next((i for i, d in enumerate(docs, 1) if d in rel), None)
            self._cache[key] = {
                'recall': len(set(docs) & rel) / len(rel) if rel else None,
                'mrr': (1 / rank if rank else 0.0) if rel else None,
                'muss': len(muss & set(docs)) / len(muss) if muss else None,
                'invalid': float(any(d in self.bad(q) for d in docs)),
            }
        return self._cache[key][name]

    def muss_first(self, run, q):
        muss, docs = set(self.cases[q].get('muss', [])), self.docs(run, q)
        if not muss:
            return None
        first_bad = next((i for i, d in enumerate(docs) if d in self.bad(q)), len(docs))
        return float(muss <= set(docs) and max(docs.index(d) for d in muss) < first_bad)


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else float('nan')


def family(q):
    return FAMILY.match(q).group(1)


def paired_diff(data, a, b, metric, k, qs):
    pairs = [(data.metric(a, q, k, metric), data.metric(b, q, k, metric)) for q in qs]
    pairs = [p for p in pairs if p[0] is not None]
    return sum(x - y for x, y in pairs) / len(pairs)


def bootstrap(data, a, b, metric, k, cluster, resamples=2000, seed=0):
    groups = defaultdict(list)
    for q in data.qids:
        groups[family(q) if cluster == 'family' else q].append(q)
    keys = sorted(groups)
    rng = random.Random(seed)
    diffs = sorted(paired_diff(data, a, b, metric, k, [q for c in (rng.choice(keys) for _ in keys) for q in groups[c]])
                   for _ in range(resamples))
    return diffs[int(round(0.025 * (resamples - 1)))], diffs[int(round(0.975 * (resamples - 1)))]


def sign_flip(data, a, b, metric, k):
    """Exact two-sided sign-flip test on family mean differences (2^families assignments)."""
    groups = defaultdict(list)
    for q in data.qids:
        groups[family(q)].append(q)
    fd = [paired_diff(data, a, b, metric, k, qs) for qs in groups.values()]
    observed = abs(sum(fd))
    hits = sum(abs(sum(s * d for s, d in zip(signs, fd))) >= observed - 1e-12
               for signs in itertools.product((1, -1), repeat=len(fd)))
    return hits / 2 ** len(fd), sum(d > 1e-12 for d in fd), sum(d < -1e-12 for d in fd)


def report(data, base, new, old):
    runs = (base, old, new)
    qids, out = data.qids, []
    p = out.append
    p(f'## 1. Top k ({len(qids)} questions)\n')
    p('| k | metric | ' + ' | '.join(runs) + f' | {new} - {base} |')
    p('|---|---|' + '---|' * (len(runs) + 1))
    for k in (1, 2, 3, 5):
        for m in METRICS:
            vals = [mean(data.metric(r, q, k, m) for q in qids) for r in runs]
            p(f'| {k} | {LABEL[m]} | ' + ' | '.join(f'{v:.3f}' for v in vals) + f' | {vals[2] - vals[0]:+.3f} |')
    vals = [mean(data.muss_first(r, q) for q in qids) for r in runs]
    p('| 5 | Muss vor Darf-nicht | ' + ' | '.join(f'{v:.3f}' for v in vals) + f' | {vals[2] - vals[0]:+.3f} |')

    p('\n## 2. Darf-nicht hits: rank and origin (top 5)\n')
    for r in runs:
        first, origin = Counter(), Counter()
        only_fill = 0
        for q in qids:
            bad = data.bad(q)
            hits = [h for h in data.runs[r][q]['hits'][:5] if h['doc_id'] in bad]
            for h in hits:
                origin[(h.get('source') or 'vector', bad[h['doc_id']])] += 1
            idx = next((i for i, h in enumerate(data.runs[r][q]['hits'][:5], 1) if h['doc_id'] in bad), None)
            first[idx or 'none'] += 1
            only_fill += bool(hits) and all(h.get('source') == 'all_admissible' for h in hits)
        graph = Counter(sum(h.get('source') == 'graph' for h in data.runs[r][q]['hits']) for q in qids)
        p(f'- {r}: first Darf-nicht rank per question {dict(first)}; hits by origin/reason {dict(origin)}; '
          f'questions with Darf-nicht only from fill {only_fill}; graph hits per question {dict(sorted(graph.items()))}')
    p(f'- per case: Darf-nicht median {statistics.median(len(data.bad(q)) for q in qids)}, '
      f'Muss median {statistics.median(len(data.cases[q].get("muss", [])) for q in qids)}, '
      f'relevant median {statistics.median(len(data.questions[q]["relevant_doc_ids"]) for q in qids)}')

    fires = {q for q in qids if data.runs[new][q].get('v3', {}).get('admitted_types')}
    changed = {q for q in qids if data.docs(new, q) != data.docs(old, q)}
    p(f'\n## 3. Strata (rule fires {len(fires)}, of which other top 5 than {old}: {len(fires & changed)}; '
      f'other top 5 without rule: {len(changed - fires)})\n')
    p('| stratum | n | metric | ' + ' | '.join(runs) + f' | {new} - {base} |')
    p('|---|---|---|' + '---|' * (len(runs) + 1))
    for name, s in (('fires', fires), ('does not fire', set(qids) - fires)):
        for m in METRICS:
            vals = [mean(data.metric(r, q, 5, m) for q in s) for r in runs]
            p(f'| {name} | {len(s)} | {LABEL[m]} | ' + ' | '.join(f'{v:.3f}' for v in vals)
              + f' | {vals[2] - vals[0]:+.3f} |')
    contrib = defaultdict(float)
    for q in qids:
        contrib[(family(q), 'fires' if q in fires else 'not')] += (
            data.metric(new, q, 5, 'recall') - data.metric(base, q, 5, 'recall')) / len(qids)
    p(f'\nContribution to the Recall@5 difference {new} - {base}: '
      + ', '.join(f'{f}/{s} {v:+.3f}' for (f, s), v in sorted(contrib.items(), key=lambda x: x[1])))

    p('\n## 4. Wins / losses / ties per question (top 5; Darf-nicht: lower is better)\n')
    p('| comparison | metric | better | worse | equal |')
    p('|---|---|---|---|---|')
    for a, b in ((new, base), (new, old), (old, base)):
        for m in METRICS:
            sign = -1 if m == 'invalid' else 1
            d = [sign * (data.metric(a, q, 5, m) - data.metric(b, q, 5, m)) for q in qids
                 if data.metric(a, q, 5, m) is not None]
            p(f'| {a} vs {b} | {LABEL[m]} | {sum(x > 1e-12 for x in d)} | {sum(x < -1e-12 for x in d)} '
              f'| {sum(abs(x) <= 1e-12 for x in d)} |')
    moved = Counter()
    for q in qids:
        rel, muss = set(data.questions[q]['relevant_doc_ids']), set(data.cases[q].get('muss', []))
        x, y = set(data.docs(base, q)) & rel, set(data.docs(new, q)) & rel
        for d in x - y:
            moved[f'only {base}: ' + ('Muss' if d in muss else 'Darf')] += 1
        for d in y - x:
            moved[f'only {new}: ' + ('Muss' if d in muss else 'Darf')] += 1
    p(f'\nRelevant documents in the top 5 of only one run: {dict(sorted(moved.items()))}')

    p('\n## 5. Paired bootstrap (95 %, 2000 resamples, seed 0) and exact sign-flip test over families\n')
    p('| difference | metric | k | value | CI family | CI question | p sign-flip | families +/- |')
    p('|---|---|---|---|---|---|---|---|')
    for a, b in ((new, old), (new, base)):
        for m in METRICS:
            for k in (5, 3):
                lf, hf = bootstrap(data, a, b, m, k, 'family')
                lq, hq = bootstrap(data, a, b, m, k, 'question')
                pv, pos, neg = sign_flip(data, a, b, m, k)
                p(f'| {a} - {b} | {LABEL[m]} | {k} | {paired_diff(data, a, b, m, k, qids):+.3f} '
                  f'| [{lf:+.3f}, {hf:+.3f}] | [{lq:+.3f}, {hq:+.3f}] | {pv:.3f} | {pos}/{neg} |')
    return '\n'.join(out) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--questions', type=Path, required=True, help='question file (test.jsonl)')
    parser.add_argument('--run', action='append', required=True, help='name=path to retrieval.jsonl (repeatable)')
    parser.add_argument('--testkatalog', type=Path, nargs='+', required=True)
    parser.add_argument('--base', default='v1')
    parser.add_argument('--old', default='v3')
    parser.add_argument('--new', default='v3t')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args(argv)
    runs = {}
    for item in args.run:
        name, _, path = item.partition('=')
        runs[name] = load_rows(Path(path))
    questions = load_rows(args.questions)
    text = report(Data(runs, questions, load_cases(args.testkatalog)), args.base, args.new, args.old)
    if args.out:
        args.out.write_text(text, encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
