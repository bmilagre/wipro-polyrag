"""Blind answer rating under E27 (correctness and source support, 0-2 each).

1) Rating sheet from one or more runs (retrieval.jsonl with answers), mixed and without variant:

    python scripts/answer_rating.py bogen --questions fragen.jsonl \\
        --run v1=runs/x/v1/retrieval.jsonl --run v3=runs/x/v3/retrieval.jsonl --out bewertung/

   Writes bogen.md (question, reference, answer, cited sources; per item a blind id), bewertung.csv
   (one row per blind id to fill in) and schluessel.json (blind id -> run and question, technical
   failures, input hashes). Hand bogen.md and bewertung.csv to the raters, keep schluessel.json back.

2) Evaluation, one file per rater; with two raters a consensus file (after clarifying the
   disagreements) is required for the final numbers:

    python scripts/answer_rating.py auswerten bewertung/schluessel.json --questions fragen.jsonl \\
        --bewertung a.csv [--bewertung b.csv --konsens konsens.csv] [--out ergebnis.json]

3) Stratified sample for the main measurement (E56), drawn before any automatic rating:

    python scripts/answer_rating.py stichprobe --seed 20261208 \\
        --redwood-fragen questions.jsonl --redwood-lauf test/v1/retrieval.jsonl \\
        --erag-fragen erag/questions.jsonl --erag-lauf erag/v1/retrieval.jsonl --out stichprobe.json

   Redwood by class (`klasse`), covering every contract family; EnterpriseRAG by `question_type`;
   a disjoint EnterpriseRAG calibration set; for the second rater whole questions (all variants).

Columns of bewertung.csv (separator ';', UTF-8): blind_id; korrektheit; quellenstuetzung;
enthaltung; bemerkung. korrektheit and quellenstuetzung are 0, 1 or 2 (docs/evaluation.md,
"Antwortqualität und Enthaltung"); enthaltung is empty, `berechtigt` or `unnoetig` (the answer
declines; then both scores stay empty). Technical failures (no answer) are not rated but counted.
All rates refer to every intended question of a run, not only the answered ones.
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import random
import re
import sys
from pathlib import Path

SCORES = ('0', '1', '2')
ABSTENTION = ('', 'berechtigt', 'unnoetig')
FIELDS = ('blind_id', 'korrektheit', 'quellenstuetzung', 'enthaltung', 'bemerkung')
SOURCE_CHARS = 1500


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def _questions(path: Path) -> dict[str, dict]:
    return {q['query_id']: q for q in _jsonl(path)}


def _answer_text(record: dict) -> str | None:
    answer = record.get('answer')
    if not isinstance(answer, dict) or answer.get('technical_failure'):
        return None
    text = answer.get('answer')
    return text if isinstance(text, str) and text.strip() else None


def make_sheet(questions: dict, runs: list[tuple[str, Path]], out: Path, seed: int) -> dict:
    items, failures, inputs = [], [], {}
    for label, path in runs:
        inputs[label] = {'path': str(path), 'sha256': _sha(path)}
        seen = set()
        for record in _jsonl(path):
            qid = record.get('query_id')
            if qid is None:
                continue                      # summary line
            if qid not in questions:
                raise ValueError(f'{label}: question {qid} is not in the question file')
            seen.add(qid)
            text = _answer_text(record)
            if text is None:
                failures.append({'run': label, 'query_id': qid,
                                 'reason': (record.get('answer') or {}).get('technical_failure') or 'no answer'})
                continue
            items.append((label, qid, record, text))
        for qid in sorted(set(questions) - seen):
            failures.append({'run': label, 'query_id': qid, 'reason': 'question missing in run'})
    random.Random(seed).shuffle(items)
    out.mkdir(parents=True, exist_ok=True)
    key, md = {}, ['# Bewertungsbogen Antworten (E27)', '',
                   'Korrektheit und Quellenstützung je 0–2, unabhängig voneinander; Enthaltung `berechtigt` '
                   'oder `unnoetig`, dann keine Punkte. Regeln: docs/evaluation.md, Abschnitt '
                   '„Antwortqualität und Enthaltung“. Werte in bewertung.csv eintragen.', '']
    width = len(str(len(items)))
    for n, (label, qid, record, text) in enumerate(items, 1):
        blind = f'B{n:0{width}d}'
        key[blind] = {'run': label, 'query_id': qid}
        q = questions[qid]
        hits = {h['chunk_id']: h for h in record.get('hits', [])}
        md += [f'## {blind}', '', f'**Frage** (Stand {q.get("as_of") or "–"}): {q["query"]}', '',
               f'**Referenz:** {q.get("expected_answer") or "–"}', '']
        md += [f'- {fact}' for fact in q.get('answer_facts') or []]
        md += ['', '**Antwort:**', '', '> ' + text.strip().replace('\n', '\n> '), '']
        answer = record['answer']
        flags = [f'ungültige Zitate {answer["invalid_citations"]}'] if answer.get('invalid_citations') else []
        flags += ['ohne Zitat'] if answer.get('without_citation') else []
        if flags:
            md += [f'*Automatisch geprüft:* {", ".join(flags)}', '']
        md += ['**Quellen im Kontext:**', '']
        for source in answer.get('sources') or []:
            chunk = (hits.get(source['chunk_id']) or {}).get('chunk_text') or '(Text nicht im Lauf gespeichert)'
            cited = ' (zitiert)' if source['label'] in (answer.get('cited') or []) else ''
            excerpt = chunk[:SOURCE_CHARS] + (' …' if len(chunk) > SOURCE_CHARS else '')
            md += [f'<details><summary>[{source["label"]}]{cited}</summary>', '', '```text', excerpt, '```',
                   '', '</details>', '']
    (out / 'bogen.md').write_text('\n'.join(md), encoding='utf-8')
    with open(out / 'bewertung.csv', 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f, delimiter=';')
        writer.writerow(FIELDS)
        writer.writerows([blind, '', '', '', ''] for blind in key)
    meta = {'schema_version': 'answer-rating-key-v1', 'seed': seed, 'questions': len(questions),
            'inputs': inputs, 'items': key, 'technical_failures': failures}
    (out / 'schluessel.json').write_text(json.dumps(meta, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return meta


def read_ratings(path: Path, blind_ids) -> dict[str, dict]:
    with open(path, encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f, delimiter=';'))
    ratings, errors = {}, []
    for row in rows:
        blind = (row.get('blind_id') or '').strip()
        if blind not in blind_ids:
            errors.append(f'{blind or "(leer)"}: unbekannte blind_id')
            continue
        if blind in ratings:
            errors.append(f'{blind}: doppelt')
            continue
        r = {k: (row.get(k) or '').strip() for k in FIELDS}
        if r['enthaltung'] not in ABSTENTION:
            errors.append(f'{blind}: enthaltung muss leer, berechtigt oder unnoetig sein')
        elif r['enthaltung']:
            if r['korrektheit'] or r['quellenstuetzung']:
                errors.append(f'{blind}: bei Enthaltung keine Punkte eintragen')
        elif r['korrektheit'] not in SCORES or r['quellenstuetzung'] not in SCORES:
            errors.append(f'{blind}: korrektheit und quellenstuetzung müssen 0, 1 oder 2 sein')
        ratings[blind] = r
    errors += [f'{blind}: fehlt' for blind in sorted(set(blind_ids) - set(ratings))]
    if errors:
        raise ValueError(f'{path}: ' + '; '.join(errors[:20]) + (' …' if len(errors) > 20 else ''))
    return ratings


def _category(r: dict) -> str:
    return r['enthaltung'] or f'{r["korrektheit"]}/{r["quellenstuetzung"]}'


def weighted_kappa(pairs: list[tuple[int, int]], k: int = 3) -> float | None:
    """Quadratic weighted Cohen's kappa for ordinal scores 0..k-1."""
    if not pairs:
        return None
    n = len(pairs)
    observed = collections.Counter(pairs)
    a = collections.Counter(x for x, _ in pairs)
    b = collections.Counter(y for _, y in pairs)
    w = lambda i, j: (i - j) ** 2 / (k - 1) ** 2
    po = sum(w(i, j) * c for (i, j), c in observed.items()) / n
    pe = sum(w(i, j) * a[i] * b[j] for i in range(k) for j in range(k)) / n / n
    return None if pe == 0 else 1 - po / pe


def agreement(first: dict, second: dict) -> dict:
    out = {}
    for field in ('korrektheit', 'quellenstuetzung'):
        both = [b for b in first if not first[b]['enthaltung'] and not second[b]['enthaltung']]
        pairs = [(int(first[b][field]), int(second[b][field])) for b in both]
        out[field] = {'bewertet_von_beiden': len(pairs),
                      'gleich': sum(x == y for x, y in pairs) / len(pairs) if pairs else None,
                      'kappa_quadratisch': weighted_kappa(pairs)}
    out['enthaltung_gleich'] = sum(first[b]['enthaltung'] == second[b]['enthaltung'] for b in first) / len(first)
    out['abweichungen'] = sorted(b for b in first if _category(first[b]) != _category(second[b]))
    return out


def summarize(key: dict, ratings: dict, questions: dict) -> dict:
    per_run = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    for blind, item in key['items'].items():
        r = ratings[blind]
        klasse = questions[item['query_id']].get('klasse') or '–'
        for group in ('alle', klasse):
            c = per_run[item['run']][group]
            c['bewertet'] += 1
            if r['enthaltung']:
                c[f'enthaltung_{r["enthaltung"]}'] += 1
                continue
            c[f'korrektheit_{r["korrektheit"]}'] += 1
            c[f'quellenstuetzung_{r["quellenstuetzung"]}'] += 1
            c['erfolg'] += r['korrektheit'] == '2' and r['quellenstuetzung'] == '2'
    for failure in key['technical_failures']:
        klasse = questions.get(failure['query_id'], {}).get('klasse') or '–'
        for group in ('alle', klasse):
            per_run[failure['run']][group]['technischer_ausfall'] += 1
    intended = collections.Counter(q.get('klasse') or '–' for q in questions.values())
    intended['alle'] = len(questions)
    result = {}
    for run, groups in sorted(per_run.items()):
        result[run] = {}
        for group, c in sorted(groups.items()):
            n = intended[group]
            result[run][group] = {'fragen': n, **dict(sorted(c.items())),
                                  'erfolgsquote': c['erfolg'] / n if n else None,
                                  'quote_unnoetige_enthaltung': c['enthaltung_unnoetig'] / n if n else None}
    return result


# --- Stratified sample (E56) --------------------------------------------------------------------

FAMILY = re.compile(r'^[A-Z0-9]+-([A-Z]+-[A-Z]+)-\d+$')        # as in bootstrap_retrieval.py


def family(query_id: str) -> str:
    match = FAMILY.match(query_id)
    if not match:
        raise ValueError(f'no contract family in {query_id}')
    return match.group(1)


def allocate(sizes: dict[str, int], n: int) -> dict[str, int]:
    """One slot per stratum, the rest proportional to stratum size (largest remainder).

    Ties go to the larger stratum, then alphabetically; no stratum gets more than it holds."""
    if n < len(sizes):
        raise ValueError(f'{n} slots for {len(sizes)} strata')
    if n > sum(sizes.values()):
        raise ValueError(f'{n} slots for {sum(sizes.values())} items')
    alloc = {s: 1 for s in sizes}
    rest, total = n - len(sizes), sum(sizes.values())
    quota = {s: rest * size / total for s, size in sizes.items()}
    for s in sizes:
        alloc[s] += min(int(quota[s]), sizes[s] - 1)
    order = sorted(sizes, key=lambda s: (-(quota[s] - int(quota[s])), -sizes[s], s))
    while sum(alloc.values()) < n:
        for s in order:
            if sum(alloc.values()) < n and alloc[s] < sizes[s]:
                alloc[s] += 1
    return dict(sorted(alloc.items(), key=lambda kv: (-sizes[kv[0]], kv[0])))


def draw_redwood(pool: list[dict], n: int, rng: random.Random) -> list[str]:
    """Class quota via allocate(); within a class prefer families not yet drawn (rarest class first)."""
    by_class = collections.defaultdict(list)
    for q in sorted(pool, key=lambda q: q['query_id']):
        by_class[q['klasse']].append(q['query_id'])
    quota = allocate({k: len(v) for k, v in by_class.items()}, n)
    picked, per_family = [], collections.Counter()
    for klasse in sorted(quota, key=lambda k: (len(by_class[k]), k)):
        for _ in range(quota[klasse]):
            left = [q for q in by_class[klasse] if q not in picked]
            low = min(per_family[family(q)] for q in left)
            choice = rng.choice([q for q in left if per_family[family(q)] == low])
            picked.append(choice)
            per_family[family(choice)] += 1
    families = {family(q['query_id']) for q in pool}
    if n >= len(families) and set(per_family) != families:
        raise ValueError(f'families not covered: {sorted(families - set(per_family))}')
    return sorted(picked)


def draw_by_type(pool: list[dict], n: int, rng: random.Random, exclude=()) -> list[str]:
    by_type = collections.defaultdict(list)
    for q in sorted(pool, key=lambda q: q['query_id']):
        if q['query_id'] not in exclude:
            by_type[q['question_type']].append(q['query_id'])
    quota = allocate({t: len(v) for t, v in by_type.items()}, n)
    return sorted(q for t in quota for q in rng.sample(by_type[t], quota[t]))


def draw_sample(redwood: list[dict], erag: list[dict], *, redwood_n: int, erag_n: int, calibration_n: int,
                second_redwood: int, second_erag: int, seed: int) -> dict:
    rng = random.Random(seed)
    rw = draw_redwood(redwood, redwood_n, rng)
    er = draw_by_type(erag, erag_n, rng)
    cal = draw_by_type(erag, calibration_n, rng, exclude=set(er))
    second = {'redwood': sorted(rng.sample(rw, second_redwood)),
              'enterpriserag': sorted(rng.sample(er, second_erag))}
    klasse = {q['query_id']: q['klasse'] for q in redwood}
    qtype = {q['query_id']: q['question_type'] for q in erag}
    return {
        'seed': seed,
        'schichten': {
            'redwood_klasse': dict(collections.Counter(klasse[q] for q in rw).most_common()),
            'redwood_familie': dict(sorted(collections.Counter(family(q) for q in rw).items())),
            'enterpriserag': dict(collections.Counter(qtype[q] for q in er).most_common()),
            'kalibrierung': dict(collections.Counter(qtype[q] for q in cal).most_common())},
        'redwood': rw, 'enterpriserag': er, 'kalibrierung': cal, 'zweitbewertung': second}


def _run_ids(path: Path) -> set[str]:
    return {r['query_id'] for r in _jsonl(path) if r.get('query_id')}


def _pool(questions: Path, run: Path) -> list[dict]:
    qs, ids = _questions(questions), _run_ids(run)
    missing = ids - set(qs)
    if missing:
        raise ValueError(f'{run}: {len(missing)} questions not in {questions}')
    return [qs[i] for i in sorted(ids)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    sheet = sub.add_parser('bogen', help='blind rating sheet from runs with answers')
    sheet.add_argument('--questions', type=Path, required=True)
    sheet.add_argument('--run', action='append', required=True, help='LABEL=path/to/retrieval.jsonl')
    sheet.add_argument('--out', type=Path, required=True)
    sheet.add_argument('--seed', type=int, default=0)
    evaluate = sub.add_parser('auswerten', help='rates, distributions and agreement from filled sheets')
    evaluate.add_argument('key', type=Path)
    evaluate.add_argument('--questions', type=Path, required=True)
    evaluate.add_argument('--bewertung', type=Path, action='append', required=True, help='one CSV per rater (max. 2)')
    evaluate.add_argument('--konsens', type=Path, help='CSV after clarifying the disagreements (required with 2 raters)')
    evaluate.add_argument('--out', type=Path)
    sample = sub.add_parser('stichprobe', help='stratified sample of questions (E56)')
    sample.add_argument('--redwood-fragen', type=Path, required=True)
    sample.add_argument('--redwood-lauf', type=Path, required=True, help='run whose questions form the pool')
    sample.add_argument('--erag-fragen', type=Path, required=True)
    sample.add_argument('--erag-lauf', type=Path, required=True)
    sample.add_argument('--seed', type=int, required=True)
    sample.add_argument('--redwood-n', type=int, default=10)
    sample.add_argument('--erag-n', type=int, default=15)
    sample.add_argument('--kalibrierung-n', type=int, default=15)
    sample.add_argument('--zweit-redwood', type=int, default=4)
    sample.add_argument('--zweit-erag', type=int, default=6)
    sample.add_argument('--varianten', type=int, default=3)
    sample.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == 'stichprobe':
        result = draw_sample(_pool(args.redwood_fragen, args.redwood_lauf), _pool(args.erag_fragen, args.erag_lauf),
                             redwood_n=args.redwood_n, erag_n=args.erag_n, calibration_n=args.kalibrierung_n,
                             second_redwood=args.zweit_redwood, second_erag=args.zweit_erag, seed=args.seed)
        n_q = len(result['redwood']) + len(result['enterpriserag'])
        n_second = len(result['zweitbewertung']['redwood']) + len(result['zweitbewertung']['enterpriserag'])
        meta = {'schema_version': 'answer-rating-sample-v1',
                'eingaben': {name: {'path': str(p), 'sha256': _sha(p)} for name, p in
                             (('redwood_fragen', args.redwood_fragen), ('redwood_lauf', args.redwood_lauf),
                              ('erag_fragen', args.erag_fragen), ('erag_lauf', args.erag_lauf))},
                'antworten': {'stichprobe': n_q * args.varianten, 'zweitbewertung': n_second * args.varianten},
                **result}
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        print(f'{n_q} Fragen ({meta["antworten"]["stichprobe"]} Antworten), Zweitbewertung {n_second} Fragen '
              f'({meta["antworten"]["zweitbewertung"]} Antworten), Kalibrierung {len(result["kalibrierung"])} '
              f'-> {args.out}')
        return 0
    if args.command == 'bogen':
        runs = []
        for value in args.run:
            label, sep, path = value.partition('=')
            if not sep or not label or not path:
                parser.error('--run needs LABEL=path')
            runs.append((label, Path(path)))
        if len({label for label, _ in runs}) != len(runs):
            parser.error('run labels must be unique')
        meta = make_sheet(_questions(args.questions), runs, args.out, args.seed)
        print(f'{len(meta["items"])} Antworten im Bogen, {len(meta["technical_failures"])} technische Ausfälle '
              f'-> {args.out}')
        return 0
    key = json.loads(args.key.read_text(encoding='utf-8'))
    questions = _questions(args.questions)
    if len(args.bewertung) > 2:
        parser.error('at most two raters')
    ratings = [read_ratings(path, key['items']) for path in args.bewertung]
    report = {}
    if len(ratings) == 2:
        report['uebereinstimmung'] = agreement(*ratings)
        if not args.konsens:
            print(json.dumps(report, indent=2, ensure_ascii=False))
            print('Zwei Bewertungen ohne --konsens: Abweichungen klären, dann mit --konsens auswerten.',
                  file=sys.stderr)
            return 1
    final = read_ratings(args.konsens, key['items']) if args.konsens else ratings[0]
    report['ergebnis'] = summarize(key, final, questions)
    report['technische_ausfaelle'] = key['technical_failures']
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(text + '\n', encoding='utf-8')
    print(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
