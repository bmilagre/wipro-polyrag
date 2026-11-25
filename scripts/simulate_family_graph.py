"""Simulate the Redwood graph with and without contract-family-v1 and V3 reachability (E47, read-only).

    DATABASE_URL=... PGOPTIONS="-c default_transaction_read_only=on"     uv run python scripts/simulate_family_graph.py development         --testkatalog <wipro-rag-datasets>/datasets/redwood-contracts-ext/build/testkatalog

Resolves the Redwood relation rows of runs/full-e24-v2b/relations/merged with the stored
documents and chunks, once with version-edges-v1 and once with version-edges-v1 and
contract-family-v1, without writing. Reachability follows search B of docs/v3-retrieval.md: start at
the organizations of the question, at most three rounds, MENTIONS and organizations/persons are
not expanded. Reports edges, connected documents, HAS_PARTY edges and reached 'muss' documents.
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
SPLIT = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith('--') else 'development'
OWN = re.compile(r'^redwood inference\b', re.I)
conn = psycopg.connect(os.environ['DATABASE_URL'], row_factory=dict_row)
documents = [dict(r) for r in conn.execute(
    "select doc_id, title, original_text, original_text_sha256, document_type, document_identifier, attributes "
    "from documents where doc_id like 'wipro_%'")]
rows = {}
for line in open('runs/full-e24-v2b/relations/merged/relations.jsonl', encoding='utf-8'):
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
    """Bruno's search B: start at organization nodes with these names; MENTIONS and
    organizations/persons are not expanded; up to three rounds; documents reached are candidates."""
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
    return found, len(start)


before = build(('version-edges-v1',))
after = build(('version-edges-v1', 'contract-family-v1'))
count = lambda edges: dict(collections.Counter(e['type'] for e in edges))
print('Kanten vorher:', count(before))
print('Kanten nachher:', count(after))
connected = lambda edges: len({e['owner_doc_id'] for e in edges} | {e['target_node'].get('doc_id') for e in edges} - {None})
print('verbundene Redwood-Dokumente vorher/nachher:', connected(before), connected(after))
parties = collections.Counter((e['source_node']['name'], e['target_node']['name'], e['role'])
                              for e in after if e['type'] == 'HAS_PARTY')
print('HAS_PARTY (Vertrag, Partei, Rolle):', len(parties))
for key in sorted(parties):
    print('   ', *key)
party_names = {e['source_node']['entity_id']: set() for e in after if e['type'] == 'HAS_PARTY'}
for e in after:
    if e['type'] == 'HAS_PARTY' and not OWN.match(e['target_node']['name']):
        party_names[e['source_node']['entity_id']].add(e['target_node']['name'])
contract_of_doc = {e['owner_doc_id']: e['target'] for e in after if e['type'] == 'DESCRIBES'}
stat = collections.Counter()
for path in sorted(glob.glob(KAT + '/*.json')):
    case = json.load(open(path, encoding='utf-8'))
    if case['split'] != SPLIT:
        continue
    names = set()
    for d in case['muss']:
        names |= party_names.get(contract_of_doc.get(d), set())
    if not names:
        stat['ohne_organisation'] += 1
        continue
    for label, edges in (('vorher', before), ('nachher', after)):
        found, starts = reach(edges, names)
        stat[(label, 'muss')] += len(case['muss'])
        stat[(label, 'muss_erreicht')] += len(set(case['muss']) & found)
        stat[(label, 'kandidaten')] += len(found)
    stat['fragen'] += 1
for key, value in sorted(stat.items(), key=lambda x: str(x[0])):
    print(key, value)
