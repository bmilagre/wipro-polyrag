"""Read-only what-if: V3 evaluate with the version edges of version-edges-v2 laid over AGE in memory.

Existing edges keep their identity and get `changed_terms`; edges new under v2 (the Kaldera notice)
are added to `version_edges`. Nothing is written; graph reachability is unchanged.
"""
import collections, json, os, sys
import psycopg
from psycopg.rows import dict_row
from wipro.relation_resolution import Resolver
from wipro import graph_store, cli

conn = psycopg.connect(os.environ['DATABASE_URL'], row_factory=dict_row)
documents = [dict(r) for r in conn.execute(
    "select doc_id, title, original_text, original_text_sha256, document_type, document_identifier, attributes "
    "from documents where doc_id like 'wipro_%'")]
rows = {}
for line in open('runs/full-e24-v2b/relations/merged/relations.jsonl', encoding='utf-8'):
    if '"doc_id": "wipro_' in line[:200]:
        row = json.loads(line); rows[row['doc_id']] = row
chunks = collections.defaultdict(list)
for r in conn.execute("select doc_id, chunk_id, char_start, char_end from chunks where doc_id like 'wipro_%'"):
    chunks[r['doc_id']].append(r)
conn.close()
resolver = Resolver(documents, 'wipro_knowledge', ('version-edges-v2', 'contract-family-v1'))
SIM = {}
for d in documents:
    for e in resolver.resolve(rows[d['doc_id']], d, chunks[d['doc_id']], {'run_id': 'sim'})[1]:
        if e['type'] in ('AMENDS', 'SUPERSEDES'):
            SIM[e['edge_id']] = {'type': e['type'], 'edge_id': e['edge_id'], 'scope': e['scope'],
                                 'scope_kind': e.get('scope_kind'), 'changed_terms': e.get('changed_terms'),
                                 'conditions': e['conditions'], 'valid_from': e['valid_from'] or None,
                                 'valid_to': e['valid_to'] or None, 'source_doc_id': e['owner_doc_id'],
                                 'target_doc_id': e['target_node']['doc_id']}
print('simulated version edges:', len(SIM), file=sys.stderr, flush=True)
original = graph_store.GraphReader.version_edges


def version_edges(self, doc_ids):
    stored = {e['edge_id']: e for e in original(self, doc_ids)}
    wanted = set(doc_ids)
    for edge_id, e in SIM.items():
        if e['source_doc_id'] in wanted or e['target_doc_id'] in wanted:
            stored[edge_id] = {**stored.get(edge_id, {}), **e}
    return list(stored.values())


graph_store.GraphReader.version_edges = version_edges
sys.argv = ['wipro', 'evaluate', '--variant', 'v3', sys.argv[1]]
cli.main()
