"""Compare evaluation runs with answers (one folder per variant: retrieval.jsonl, testkatalog.json).

    python scripts/compare_v3_runs.py results/v3-dev-20261127 results/v3-dev-20261125/fragen-entwicklung.jsonl \\
        v1 v2 v3 v3-a1 v3-a2

Answer columns are a rough word check against `answer_facts` ("must state X" / "must not state Y"),
not a rating under E27. Prints a Markdown table.
"""
import json, re, statistics as st, sys
from pathlib import Path
base = Path(sys.argv[1]); qfile = sys.argv[2]; variants = sys.argv[3:]
Q = {json.loads(l)['query_id']: json.loads(l) for l in open(qfile, encoding='utf-8') if l.strip()}
MUST = re.compile(r'must (?:state|name|give|mention|include) (.+?)(?: as\b.*)?\.?$', re.I)
NOT = re.compile(r'must not (?:state|name|give|present) (.+?)(?: as\b.*)?\.?$', re.I)
def lits(facts, rx):
    out = []
    for f in facts:
        if rx is MUST and 'must not' in f.lower(): continue
        m = rx.search(f.strip())
        if m: out.append(m.group(1).strip().strip('"\''))
    return out
norm = lambda s: re.sub(r'\s+', ' ', re.sub(r'\$?\\times\$?', '×', s).casefold())  # LaTeX × from the generator
print('| Variante | Recall@5 | MRR@5 | Muss-Recall | Fragen mit ungültigem Dok. | zeitlich ungültig/Frage | Anteil veraltet | erwartete Werte genannt | ungültige Werte genannt | ohne/ungültige Quelle | Retrieval Median | Antwort Median |')
print('|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|')
for v in variants:
    d = base / v
    rows = [json.loads(l) for l in open(d / 'retrieval.jsonl', encoding='utf-8') if l.strip()]
    summ = rows[-1]['summary']; rows = [r for r in rows if 'query_id' in r]
    tk = json.load(open(d / 'testkatalog.json', encoding='utf-8'))['per_query']
    exp_hit = exp_n = bad_hit = bad_n = nocite = 0
    for r in rows:
        a = norm((r.get('answer') or {}).get('answer') or '')
        facts = Q[r['query_id']]['answer_facts']
        for x in lits(facts, MUST): exp_n += 1; exp_hit += norm(x) in a
        for x in lits(facts, NOT): bad_n += 1; bad_hit += norm(x) in a
        an = r.get('answer') or {}
        nocite += bool(an.get('without_citation') or an.get('invalid_citations') or an.get('technical_failure'))
    secs = [r['answer']['answer_seconds'] for r in rows                      # questions without answer: skipped
            if isinstance(r.get('answer'), dict) and r['answer'].get('answer_seconds') is not None]
    print(f"| {v} | {summ['recall_at_5']:.3f} | {summ['mrr_at_5']:.3f} | {st.mean(q['recall'] for q in tk):.3f} | "
          f"{sum(1 for q in tk if q['zeitlich'] or q['fachlich'])} ({sum(1 for q in tk if q['zeitlich'] or q['fachlich'])/len(tk):.0%}) | "
          f"{st.mean(q['zeitlich'] for q in tk):.2f} | {st.mean(q['stale_share'] for q in tk):.2f} | {exp_hit}/{exp_n} | {bad_hit}/{bad_n} | {nocite} | "
          f"{st.median(r['elapsed_seconds'] for r in rows):.1f} s | "
          + (f"{st.median(secs):.0f} s |" if secs else '– |'))
