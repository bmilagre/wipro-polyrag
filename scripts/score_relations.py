"""Score AMENDS/SUPERSEDES relation candidates against the Redwood relation gold (E44).

    uv run python scripts/score_relations.py \
        --relations runs/rel36-e24/relations/merged/relations.jsonl \
        --corpus data/rel36-e24/corpus.jsonl \
        --attributes runs/rel36-e24/attributes/confirmed/candidates.jsonl \
        --gold <wipro-rag-datasets>/datasets/redwood-contracts-ext/build/relations.jsonl \
        --split development --out runs/rel36-e24/score-relations-dev.json

`--relations`, `--corpus` and `--attributes` can be repeated (e.g. the 36 relation-gold documents
plus the 281 Redwood documents of the main run). Gold (Relationsgold 1.0.0, dataset 0.6.0) has
one coverage row per document: `positive` rows carry directed edges source -> affected target
with type, target reference and target document; `negative` rows have none; `unreviewed` rows
are neither positive nor negative and are skipped.

Each relation document is checked exactly like `wipro sync-graph` (`relation_resolution.Resolver`:
relation checks, endpoint resolution via title, doc_id and confirmed `document_identifier`). A
single chunk covers each document, so the chunk-reference check never fails here.

An edge is (source document, type, target), the target being the gold target document or, for an
external target, the canonical target reference. Two levels:
- candidate: any non-rejected candidate of the type whose target resolves to the gold target
  document or whose target text equals the gold target reference (canonical form);
- confirmed: a candidate with status `confirmed` whose target resolves to the gold target.
Predicted edges of the scored types from positive or negative documents that are not gold edges
are false positives. Also reported: correct target with the other type, and the open checks of
gold edges that were found but not confirmed.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from wipro.config import text_hash
from wipro.corpus import read_jsonl
from wipro.relation_resolution import Resolver, canonical

TYPES = ('AMENDS', 'SUPERSEDES')


def load_jsonl(paths):
    rows = {}
    for path in paths:
        for line in Path(path).read_text(encoding='utf-8').splitlines():
            if line.strip():
                row = json.loads(line)
                rows[row['doc_id'] if 'doc_id' in row else row['source_doc_id']] = row
    return rows


def resolver_documents(corpus, attributes):
    documents = []
    for doc in corpus.values():
        values = {}
        row = attributes.get(doc.doc_id)
        if row:
            for i, c in enumerate(row['candidates']):
                if c['field'] == 'document_identifier' and c['status'] == 'confirmed':
                    values[str(i)] = c
        documents.append({'doc_id': doc.doc_id, 'title': doc.title, 'original_text': doc.text,
                          'original_text_sha256': text_hash(doc.text),
                          'attributes': {'schema_version': 'extraction-jsonb-v1', 'text_sha256': text_hash(doc.text),
                                         'values': values}})
    return documents


def target_key(candidate):
    resolved = candidate.get('resolved_target') or {}
    if resolved.get('doc_id'):
        return resolved['doc_id']
    return 'ref:' + canonical(candidate['target'].get('text') or '')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--relations', action='append', required=True, help='relation-candidates-v1 JSONL')
    parser.add_argument('--corpus', action='append', required=True)
    parser.add_argument('--attributes', action='append', default=[],
                        help='extraction-candidates-v2 JSONL with confirmed document_identifier (aliases)')
    parser.add_argument('--gold', type=Path, required=True)
    parser.add_argument('--split', action='append', help='only these splits (repeatable); default all')
    parser.add_argument('--rule', action='append', default=[], help='resolver rule, e.g. version-edges-v2')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()

    corpus = {}
    for path in args.corpus:
        corpus.update({d.doc_id: d for d in read_jsonl(Path(path))})
    relations = load_jsonl(args.relations)
    attributes = load_jsonl(args.attributes)
    resolver = Resolver(resolver_documents(corpus, attributes), 'score', tuple(args.rule))
    gold_rows = [json.loads(line) for line in args.gold.read_text(encoding='utf-8').splitlines() if line.strip()]
    gold_rows = [g for g in gold_rows if g['status'] in ('positive', 'negative')
                 and (not args.split or g['split'] in args.split)]
    missing = [g['source_doc_id'] for g in gold_rows if g['source_doc_id'] not in relations]
    if missing:
        parser.error(f'{len(missing)} scored gold documents have no relation row, e.g. {missing[:3]}')

    counts = {level: {t: Counter() for t in TYPES} for level in ('candidate', 'confirmed')}
    findings, open_checks, wrong_type = [], Counter(), Counter()
    for g in gold_rows:
        doc_id = g['source_doc_id']
        doc = corpus[doc_id]
        if text_hash(doc.text) != g['text_sha256']:
            raise SystemExit(f'{doc_id}: corpus text differs from the gold text hash')
        document = {'doc_id': doc_id, 'original_text': doc.text, 'original_text_sha256': text_hash(doc.text)}
        chunk = {'chunk_id': doc_id + ':all', 'char_start': 0, 'char_end': len(doc.text)}
        payload, _ = resolver.resolve(relations[doc_id], document, [chunk], {})
        gold = {(r['type'], r['target_doc_id'] or 'ref:' + canonical(r['target_reference'])): r
                for r in g['relations'] if r['type'] in TYPES}
        gold_targets = {target for _, target in gold}
        refs = {('ref:' + canonical(r['target_reference'])): (r['target_doc_id'] or 'ref:' + canonical(r['target_reference']))
                for r in g['relations']}
        predicted = {'candidate': {}, 'confirmed': {}}
        for c in payload['candidates']:
            if c['type'] not in TYPES or c['status'] == 'rejected':
                continue
            key = target_key(c)
            key = refs.get(key, key)   # target text equal to the gold reference counts as that target
            predicted['candidate'].setdefault((c['type'], key), c)
            if c['status'] == 'confirmed' and (c.get('resolved_target') or {}).get('doc_id'):
                predicted['confirmed'].setdefault((c['type'], c['resolved_target']['doc_id']), c)
        for level, edges in predicted.items():
            for (t, target), c in edges.items():
                hit = (t, target) in gold
                counts[level][t]['tp' if hit else 'fp'] += 1
                if not hit:
                    if target in gold_targets:
                        wrong_type[(level, t)] += 1
                    findings.append({'level': level, 'kind': 'fp', 'doc_id': doc_id, 'family': g['family'],
                                     'gold_status': g['status'], 'type': t, 'target': target,
                                     'evidence': c['evidence'].get('text', '')[:300]})
            for (t, target), r in gold.items():
                if (t, target) not in edges:
                    counts[level][t]['fn'] += 1
                    entry = {'level': level, 'kind': 'fn', 'doc_id': doc_id, 'family': g['family'], 'type': t,
                             'target': target, 'scope': r['scope'], 'evidence': r['evidence'][0]['text'][:300]}
                    if level == 'confirmed' and (t, target) in predicted['candidate']:
                        issues = predicted['candidate'][(t, target)]['validation']['issues']
                        entry['open_checks'] = issues
                        open_checks.update(issues)
                    findings.append(entry)
    def metrics(c):
        p = c['tp'] / (c['tp'] + c['fp']) if c['tp'] + c['fp'] else None
        r = c['tp'] / (c['tp'] + c['fn']) if c['tp'] + c['fn'] else None
        return {**dict(c), 'precision': p, 'recall': r}
    report = {'splits': args.split or 'all', 'rules': args.rule,
              'documents': Counter(g['status'] for g in gold_rows),
              'gold_edges': Counter(r['type'] for g in gold_rows for r in g['relations'] if r['type'] in TYPES),
              'levels': {level: {t: metrics(c) for t, c in by_type.items()}
                         | {'all': metrics(sum(by_type.values(), Counter()))}
                         for level, by_type in counts.items()},
              'right_target_other_type': {f'{level}:{t}': n for (level, t), n in wrong_type.items()},
              'open_checks_of_found_gold_edges': dict(open_checks.most_common()),
              'findings': findings}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'findings'}, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
