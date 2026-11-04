"""Validate manual annotations; with --write, fill missing evidence offsets from the quoted text."""
import argparse
import json
from datetime import date
from hashlib import sha256
from pathlib import Path

from wipro.extraction_schema import FIELD_NAMES, REVIEW_STATUSES

CORE_FIELDS = ('document_type', 'document_identifier', 'document_version', 'effective_date',
               'expiration_date', 'organization_name', 'customer_name', 'product_name',
               'supersedes_reference')
REASONS = ('zeitlich', 'fachlich')


def fill_evidence(source, ev, where, errors):
    text = ev.get('text')
    if not text:
        errors.append(f'{where}: evidence ohne text')
        return
    if 'start' not in ev:
        hits = [i for i in range(len(source)) if source.startswith(text, i)]
        if len(hits) != 1:
            errors.append(f'{where}: "{text[:40]}" kommt {len(hits)}x vor; start von Hand setzen')
            return
        ev['start'] = hits[0]
    ev.setdefault('end', ev['start'] + len(text))
    if source[ev['start']:ev['end']] != text:
        errors.append(f'{where}: source[{ev["start"]}:{ev["end"]}] != "{text[:40]}"')


def check_extraction(path, texts, errors, stats):
    ann = json.loads(path.read_text(encoding='utf-8'))
    with open(texts / f'{ann["doc_id"]}.txt', encoding='utf-8', newline='') as stream:
        source = stream.read()
    if sha256(source.encode('utf-8')).hexdigest() != ann['text_sha256']:
        errors.append(f'{path.name}: Text-Hash stimmt nicht')
    if set(ann['fields']) != set(FIELD_NAMES):
        errors.append(f'{path.name}: Feldmenge weicht vom Schema ab')
    for name, field in ann['fields'].items():
        status, values = field.get('review_status'), field.get('values', [])
        if status not in REVIEW_STATUSES:
            errors.append(f'{path.name}/{name}: ungültiger review_status {status!r}')
        if status == 'present' and not values:
            errors.append(f'{path.name}/{name}: present ohne Wert')
        if status in ('not_stated', 'unreviewed') and values:
            errors.append(f'{path.name}/{name}: {status} mit Werten')
        for i, value in enumerate(values):
            where = f'{path.name}/{name}[{i}]'
            for key in ('raw_value', 'subject', 'origin', 'assertion_status'):
                if not value.get(key):
                    errors.append(f'{where}: {key} fehlt')
            if value.get('origin') != 'source_metadata' and not value.get('evidence'):
                errors.append(f'{where}: evidence fehlt')
            for ev in value.get('evidence', []):
                fill_evidence(source, ev, where, errors)
        if name in CORE_FIELDS:
            stats[status] = stats.get(status, 0) + 1
    return ann


def check_case(path, errors):
    case = json.loads(path.read_text(encoding='utf-8'))
    if case['review_status'] == 'unreviewed':
        return case
    muss = set(case['muss'])
    darf_nicht = {d['doc_id'] for d in case['darf_nicht']}
    if muss & darf_nicht:
        errors.append(f'{path.name}: Dokument zugleich Muss und Darf-nicht')
    if case['klasse'] == 'Z1' and case['review_status'] != 'ambiguous' and not (muss and darf_nicht):
        errors.append(f'{path.name}: Z1 braucht Muss und Darf-nicht')
    for d in case['darf_nicht']:
        if d.get('grund') not in REASONS:
            errors.append(f'{path.name}: Darf-nicht {d.get("doc_id")} ohne Grund zeitlich/fachlich')
    if case['referenzdatum']:
        date.fromisoformat(case['referenzdatum'])
    for key in ('begruendung', 'reviewer', 'review_datum'):
        if not case[key]:
            errors.append(f'{path.name}: {key} fehlt')
    return case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dir', type=Path, default=Path('annotations'))
    parser.add_argument('--write', action='store_true', help='ergänzte Offsets zurückschreiben')
    args = parser.parse_args()
    errors, stats = [], {}
    for path in sorted((args.dir / 'extraktion').glob('*.json')):
        ann = check_extraction(path, args.dir / 'texte', errors, stats)
        if args.write:
            path.write_text(json.dumps(ann, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    cases = [check_case(p, errors) for p in sorted((args.dir / 'testkatalog').glob('*.json'))]
    reviewed = sum(c['review_status'] != 'unreviewed' for c in cases)
    print(f'Testfälle geprüft: {reviewed}/{len(cases)}; Kernfelder: {stats}')
    for e in errors:
        print('FEHLER', e)
    raise SystemExit(1 if errors else 0)


if __name__ == '__main__':
    main()
