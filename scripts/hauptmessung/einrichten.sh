#!/usr/bin/env bash
# Hauptmessung einrichten (E51): Quellcode einfrieren, Fragedateien bauen. Schreibt nur unter ~/wipro-runs.
#   einrichten.sh <commit12> <src.tar.gz aus git archive>
set -euo pipefail
SHA=${1:?Commit (12 Zeichen) fehlt}; TAR=${2:?Quellarchiv (git archive HEAD) fehlt}
SRC=~/wipro-runs/src/wipro-polyrag-$SHA
DS=~/wipro-runs/src/wipro-rag-datasets-6f4dc66f7d7f/datasets/redwood-contracts-ext/build
ERAG=~/wipro-data/enterpriserag-full/questions.jsonl
H=~/wipro-runs/haupt
if [ ! -d $SRC ]; then mkdir -p $SRC; tar -xzf $TAR -C $SRC; fi
mkdir -p $H/fragen
# waechter.sh startet $H/kette.sh, kette.sh ruft $H/haupt.sh, ram-waechter.sh läuft daneben: alle aus $H
cp "$(dirname "$0")"/{haupt,kette,waechter,zusammenfassen,ram-waechter}.sh $H/
chmod +x $H/*.sh
echo $SHA > $H/COMMIT; echo $DS > $H/DATASET_DIR; echo $ERAG > $H/ERAG_QUESTIONS
python3 - $DS $ERAG $H/fragen <<'PY'
import glob, json, os, sys
ds, erag, out = sys.argv[1:]
split = {}
for p in glob.glob(ds + '/testkatalog/*.json'):
    c = json.load(open(p, encoding='utf-8'))
    split[c.get('query_id') or os.path.basename(p)[:-5]] = c['split']
qs = [json.loads(l) for l in open(ds + '/questions.jsonl', encoding='utf-8')]
dev = sorted((q for q in qs if split[q['query_id']] == 'development'), key=lambda q: q['query_id'])
test = [q for q in qs if split[q['query_id']] == 'test']            # Reihenfolge der Datei, fest
erag_q = [json.loads(l) for l in open(erag, encoding='utf-8')]
def write(name, rows):
    with open(f'{out}/{name}.jsonl', 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    print(f'{name:20} {len(rows)}')
write('entwicklung', dev)
write('aufwaermen', dev[:5])
write('test', test)
for i in range(4):
    write(f'test-{i + 1:02d}', test[i * 49:(i + 1) * 49])
write('erag', erag_q)
for i in range(5):
    write(f'erag-{i + 1:02d}', erag_q[i * 100:(i + 1) * 100])
# Technischer Rauchtest für V3 ohne Stichtag, mit selbst formulierten Fragen (keine Benchmarkfragen)
write('rauchtest-ohne-stichtag', [
    {'query_id': 'SMOKE-01', 'query': 'How do I configure the retry limit for failed webhook deliveries?', 'relevant_doc_ids': [], 'has_retrieval_labels': False},
    {'query_id': 'SMOKE-02', 'query': 'Which team owns the billing service on-call rotation?', 'relevant_doc_ids': [], 'has_retrieval_labels': False}])
PY
sha256sum $H/fragen/*.jsonl > $H/fragen/SHA256SUMS
assert() { [ "$1" = "$2" ] || { echo "FEHLER: $3 ist $1, erwartet $2"; exit 1; }; }
assert $(wc -l < $H/fragen/entwicklung.jsonl) 100 entwicklung
assert $(wc -l < $H/fragen/test.jsonl) 196 test
assert $(cat $H/fragen/test-0?.jsonl | wc -l) 196 test-teile
assert $(cat $H/fragen/erag-0?.jsonl | wc -l) 500 erag-teile
echo "eingerichtet: $H, Quelle $SRC"
