"""Simulate ticket-references-v1 on the Redwood graph and V3 reachability (E49, read-only).

    DATABASE_URL=... PGOPTIONS="-c default_transaction_read_only=on" \
    uv run python scripts/simulate_ticket_references.py development \
        --testkatalog <wipro-rag-datasets>/datasets/redwood-contracts-ext/build/testkatalog

Resolves the Redwood relation rows of runs/full-e24-v2b/relations/merged once with the current rules
(version-edges-v2, contract-family-v1) and once with ticket-references-v1 in addition, without
writing. Reachability as in scripts/simulate_family_graph.py (search B: start at the organizations of
the question, at most three rounds, MENTIONS and organizations/persons not expanded). Reports the
new edges, and per question class the reached 'muss' and 'darf nicht' documents and candidates.
Optional --relations <path> for another relation file.
"""
import collections
import glob
import json
import os
import re
import sys

import psycopg
from psycopg.rows import dict_row

from wipro.relation_resolution import Resolver, canonical

KAT = os.path.expanduser(sys.argv[sys.argv.index('--testkatalog') + 1] if '--testkatalog' in sys.argv
                         else '~/wipro-rag-datasets/datasets/redwood-contracts-ext/build/testkatalog')
RELATIONS = (sys.argv[sys.argv.index('--relations') + 1] if '--relations' in sys.argv
             else 'runs/full-e24-v2b/relations/merged/relations.jsonl')
SPLIT = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith('--') else 'development'
OWN = re.compile(r'^redwood inference\b', re.I)
BEFORE = ('version-edges-v2', 'contract-family-v1')
AFTER = BEFORE + ('ticket-references-v1',)

conn = psycopg.connect(os.environ['DATABASE_URL'], row_factory=dict_row)
documents = [dict(r) for r in conn.execute(
    "select doc_id, title, original_text, original_text_sha256, document_form, document_type, document_identifier, "
    "attributes from documents where doc_id like 'wipro_%'")]
titles = {d['doc_id']: d['title'] for d in documents}
rows = {}
for line in open(RELATIONS, encoding='utf-8'):
    if '"doc_id": "wipro_' in line[:200]:
        row = json.loads(line)
        rows[row['doc_id']] = row
chunks = collections.defaultdict(list)
for r in conn.execute("select doc_id, chunk_id, char_start, char_end from chunks where doc_id like 'wipro_%'"):
    chunks[r['doc_id']].append(r)


def build(rules):
    resolver = Resolver(documents, 'wipro_knowledge', rules)
    edges = []
    for d in documents:
        _, found = resolver.resolve(rows[d['doc_id']], d, chunks[d['doc_id']], {'run_id': 'sim'})
        edges += found
    return edges


def reach(edges, names):
    adjacency = collections.defaultdict(list)
    for e in edges:
        adjacency[e['source']].append((e['type'], e['target_node']))
        adjacency[e['target']].append((e['type'], e['source_node']))
    wanted = {canonical(n) for n in names}
    start = {e['target'] for e in edges if e['target_node']['kind'] == 'Organization'
             and canonical(e['target_node']['name']) in wanted}
    found, visited, frontier = set(), set(start), set(start)
    for _ in range(3):
        following = set()
        for node in frontier:
            for kind, other in adjacency[node]:
                if other.get('doc_id'):
                    found.add(other['doc_id'])
                if other['entity_id'] in visited or kind == 'MENTIONS' or other['kind'] in ('Organization', 'Person'):
                    continue
                visited.add(other['entity_id'])
                following.add(other['entity_id'])
        frontier = following
    return found


before, after = build(BEFORE), build(AFTER)
new = [e for e in after if e['edge_id'] not in {b['edge_id'] for b in before}]
print('neue Kanten:', len(new), dict(collections.Counter(e['type'] for e in new)))
for e in sorted(new, key=lambda e: (e['owner_doc_id'], e['target_node']['doc_id'])):
    print('   ', titles[e['owner_doc_id']][:60], '->', e['target_node']['name'][:70])
party_names = {e['source_node']['entity_id']: set() for e in after if e['type'] == 'HAS_PARTY'}
for e in after:
    if e['type'] == 'HAS_PARTY' and not OWN.match(e['target_node']['name']):
        party_names[e['source_node']['entity_id']].add(e['target_node']['name'])
contract_of_doc = {e['owner_doc_id']: e['target'] for e in after if e['type'] == 'DESCRIBES'}
stat = collections.defaultdict(collections.Counter)
for path in sorted(glob.glob(KAT + '/*.json')):
    case = json.load(open(path, encoding='utf-8'))
    if case['split'] != SPLIT:
        continue
    muss = set(case['muss'])
    darf_nicht = {d if isinstance(d, str) else d['doc_id'] for d in case.get('darf_nicht') or []}
    names = set()
    for d in muss:
        names |= party_names.get(contract_of_doc.get(d), set())
    name = os.path.splitext(os.path.basename(path))[0]
    klasse = case.get('klasse') or name.split('-')[0]
    if not names:
        stat[klasse]['ohne_organisation'] += 1
        continue
    stat[klasse]['fragen'] += 1
    for label, edges in (('vorher', before), ('nachher', after)):
        found = reach(edges, names)
        stat[klasse][f'{label} muss'] += len(muss & found)
        stat[klasse][f'{label} darf_nicht'] += len(darf_nicht & found)
        stat[klasse][f'{label} kandidaten'] += len(found)
    stat[klasse]['muss gesamt'] += len(muss)
    stat[klasse]['darf_nicht gesamt'] += len(darf_nicht)
    if klasse == 'W':
        print(name, 'muss erreicht vorher/nachher:', len(muss & reach(before, names)), '/',
              len(muss & reach(after, names)), 'von', len(muss))
print(f'Split {SPLIT}: Graphsuche erreicht (Summe über Fragen)')
keys = ['fragen', 'muss gesamt', 'vorher muss', 'nachher muss', 'darf_nicht gesamt', 'vorher darf_nicht',
        'nachher darf_nicht', 'vorher kandidaten', 'nachher kandidaten', 'ohne_organisation']
print(f"{'Klasse':8}" + ''.join(f'{k:>20}' for k in keys))
total = collections.Counter()
for klasse in sorted(stat):
    total.update(stat[klasse])
    print(f'{klasse:8}' + ''.join(f'{stat[klasse][k]:>20}' for k in keys))
print(f"{'alle':8}" + ''.join(f'{total[k]:>20}' for k in keys))
