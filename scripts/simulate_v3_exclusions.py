"""Simulate V3 exclusions of testkatalog 'darf nicht' documents from confirmed values (E46, read-only).

    DATABASE_URL=... PGOPTIONS="-c default_transaction_read_only=on"     uv run python scripts/simulate_v3_exclusions.py runs/<lauf>/candidates.jsonl development         --testkatalog <wipro-rag-datasets>/datasets/redwood-contracts-ext/build/testkatalog

Reads wipro_v3 (typed columns, SUPERSEDES edges) and the confirmed candidates of the given file
(customer, supplier, service period). Validity date of a question: `from <date>?` (Z2), else
`As of <date>`, else `as_of` of questions.jsonl. Reports per reason how many 'darf nicht'
documents a confirmed value could exclude, and 'muss' documents that would be excluded wrongly.
This is a coverage check of the extraction, not V3 itself.
"""
import collections
import datetime
import glob
import json
import os
import re
import sys

import psycopg
from psycopg.rows import dict_row

from wipro.contract_family import derive

KAT = os.path.expanduser(sys.argv[sys.argv.index('--testkatalog') + 1] if '--testkatalog' in sys.argv
                         else '~/wipro-rag-datasets/datasets/redwood-contracts-ext/build/testkatalog')
SPLIT = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith('--') else 'development'
CANDIDATES = sys.argv[1]
DATE = r'(\d{1,2}\s+[A-Za-z]+\s+\d{4})'
OWN = re.compile(r'^redwood inference\b', re.I)
AS_OF = {}
for line in open(os.path.join(os.path.dirname(KAT), 'questions.jsonl'), encoding='utf-8'):
    q = json.loads(line)
    AS_OF[q['query_id']] = q.get('as_of')


def parse(value):
    return datetime.datetime.strptime(' '.join(value.split()), '%d %B %Y').date()


def validity_date(case):
    m = re.search(r'\bfrom\s+' + DATE + r'\s*\?', case['frage']) or re.search(r'\b[Aa]s\s+of\s+' + DATE, case['frage'])
    if m:
        return parse(m.group(1))
    qid = case['id'] if case.get('herkunft') in (None, 'eigen') else case['herkunft']
    return datetime.date.fromisoformat(AS_OF[qid][:10]) if AS_OF.get(qid) else None


conn = psycopg.connect(os.environ['DATABASE_URL'], row_factory=dict_row)
docs = {r['doc_id']: dict(r) for r in conn.execute(
    "select doc_id, document_type, document_identifier, valid_from, valid_to, validity_status, original_text "
    "from documents where doc_id like 'wipro_%'")}
for line in open(CANDIDATES, encoding='utf-8'):
    if '"doc_id": "wipro_' not in line[:120]:
        continue
    row = json.loads(line)
    d = docs[row['doc_id']]
    conf = [c for c in row['candidates'] if c['status'] == 'confirmed']
    d['customers'] = {c['normalized_value'] for c in conf if c['field'] == 'customer_name'}
    d['suppliers'] = {c['normalized_value'] for c in conf if c['field'] == 'supplier_name'}
    period = next((c['normalized_value'] for c in conf if c['field'] == 'service_period'), None)
    d['period'] = tuple(datetime.date.fromisoformat(x) for x in period.split('/')) if period else None
for d in docs.values():
    parties = {c['target']['text'] for c in derive(d['original_text'], d['doc_id'], d['document_type'],
                                                   d['document_identifier'], {}) if c['type'] == 'HAS_PARTY'}
    d['parties'] = {p for p in parties | d.get('customers', set()) | d.get('suppliers', set()) if not OWN.match(p)}
conn.execute("LOAD 'age'")
conn.execute('SET search_path = ag_catalog, "$user", public')
edges = [{k: (json.loads(v) if v is not None else None) for k, v in r.items()} for r in conn.execute(
    "SELECT * FROM cypher('wipro_knowledge', $$ MATCH (s)-[r:SUPERSEDES]->(t) RETURN s.doc_id, t.doc_id, r.scope_kind $$) "
    "AS (s agtype, t agtype, k agtype)")]


def inside(start, end, day):
    return (start is None or start <= day) and (end is None or day < end)


stat = collections.Counter()
for path in sorted(glob.glob(KAT + '/*.json')):
    case = json.load(open(path, encoding='utf-8'))
    if case.get('split') != SPLIT:
        continue
    day = validity_date(case)
    stat['cases'] += 1
    family = {p for d in case['muss'] for p in docs[d]['parties']}
    for d in case['muss']:
        r = docs[d]
        stat['muss'] += 1
        if day and ((r['validity_status'] == 'confirmed' and not inside(r['valid_from'], r['valid_to'], day))
                    or (r.get('period') and not inside(*r['period'], day))):
            stat['muss_wrongly_excluded'] += 1
    for item in case['darf_nicht']:
        r, reason = docs[item['doc_id']], item['grund']
        stat[reason] += 1
        how = None
        if day and r['validity_status'] == 'confirmed' and not inside(r['valid_from'], r['valid_to'], day):
            how = 'Gültigkeit (heute)'
        elif day and r.get('period') and not inside(*r['period'], day):
            how = 'Leistungszeitraum (E46)'
        elif day and any(e['t'] == item['doc_id'] and e['k'] == 'document' for e in edges):
            how = 'Ablösung (heute)'
        elif r['document_type'] == 'draft_amendment':
            how = 'Entwurf (heute)'
        elif reason == 'fachlich' and family and r['parties'] and not (r['parties'] & family):
            how = 'andere Partei (Kunde/Aussteller/Vertragspartei)'
        elif reason == 'fachlich' and r.get('customers') and not (r['customers'] & {c for d in case['muss'] for c in docs[d].get('customers', set())}) and any(docs[d].get('customers') for d in case['muss']):
            how = 'anderer Kunde (heute)'
        else:
            how = 'NICHT (' + str(r['document_type']) + ')'
        stat[(reason, how)] += 1
for key, value in sorted(stat.items(), key=lambda x: str(x[0])):
    print(key, value)
