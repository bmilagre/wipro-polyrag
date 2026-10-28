"""Export Z1/F test-case worklists, source texts and extraction templates for manual annotation.

Existing annotation files are never overwritten; rerunning only adds missing files.
"""
import argparse
import json
from hashlib import sha256
from pathlib import Path

from wipro.extraction_schema import annotation_template

CLASSES = {'conflicting_info': 'Z1', 'constrained': 'F'}


def write_new(path, content):
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='') as stream:
        stream.write(content)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('questions_raw', type=Path, help='questions.raw.jsonl from the benchmark export')
    parser.add_argument('corpus', type=Path, help='corpus.jsonl from the same export')
    parser.add_argument('--out', type=Path, default=Path('annotations'))
    args = parser.parse_args()

    questions = [json.loads(line) for line in args.questions_raw.read_text(encoding='utf-8').splitlines() if line]
    cases, numbers = [], {}
    for q in sorted(questions, key=lambda q: q['question_id']):
        cls = CLASSES.get(q['question_type'])
        if cls:
            numbers[cls] = numbers.get(cls, 0) + 1
            cases.append((f'{cls}-{numbers[cls]:02d}', cls, q))
    wanted = {d for _, _, q in cases for d in q['expected_doc_ids']}
    extraction_docs = {d for _, cls, q in cases if cls == 'Z1' for d in q['expected_doc_ids']}

    docs = {}
    with args.corpus.open(encoding='utf-8') as stream:
        for line in stream:
            row = json.loads(line)
            if row['doc_id'] in wanted:
                docs[row['doc_id']] = row
                if len(docs) == len(wanted):
                    break
    missing = wanted - docs.keys()
    if missing:
        raise ValueError(f'Documents missing from corpus: {sorted(missing)}')

    created = 0
    for doc_id, row in docs.items():
        created += write_new(args.out / 'texte' / f'{doc_id}.txt', row['text'])
        if doc_id in extraction_docs:
            template = annotation_template(doc_id, sha256(row['text'].encode('utf-8')).hexdigest())
            template['split'] = 'test'
            created += write_new(args.out / 'extraktion' / f'{doc_id}.json',
                                 json.dumps(template, ensure_ascii=False, indent=2) + '\n')
    for case_id, cls, q in cases:
        case = {
            'id': case_id, 'klasse': cls, 'herkunft': q['question_id'], 'frage': q['question'],
            'benchmark_antwort': q['gold_answer'], 'answer_facts': q['answer_facts'],
            'kandidaten': [{'doc_id': d, 'title': docs[d].get('title'),
                            'source_type': docs[d].get('source_metadata', {}).get('source_type'),
                            'text': f'texte/{d}.txt'} for d in q['expected_doc_ids']],
            'muss': [], 'darf_nicht': [], 'referenzdatum': None,
            'erwartete_antwort': {'kernfakt': '', 'ausgeschlossener_wert': ''},
            'begruendung': '', 'review_status': 'unreviewed', 'reviewer': [], 'review_datum': None,
        }
        created += write_new(args.out / 'testkatalog' / f'{case_id}.json',
                             json.dumps(case, ensure_ascii=False, indent=2) + '\n')
    print(f'{len(cases)} Testfälle, {len(docs)} Dokumente, {len(extraction_docs)} Extraktionsvorlagen; '
          f'{created} Dateien neu angelegt.')


if __name__ == '__main__':
    main()
