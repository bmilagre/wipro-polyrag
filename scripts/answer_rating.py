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
        --bewertung a.csv [--bewertung b.csv --konsens konsens.csv] [--auto auto.csv] [--out ergebnis.json]

   The second rater may cover only a part of the answers; the consensus then replaces exactly
   those rows of the first rater. With --auto the report adds the validation against this human
   reference and the success rates of the automatic rating with paired bootstrap.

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
import importlib.util
import json
import random
import re
import sys
import time
import urllib.error
import urllib.request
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


def make_sheet(questions: dict, runs: list[tuple[str, Path]], out: Path, seed: int, only: set | None = None) -> dict:
    items, failures, inputs = [], [], {}
    for label, path in runs:
        inputs[label] = {'path': str(path), 'sha256': _sha(path)}
        seen, all_ids = set(), set()
        for record in _jsonl(path):
            qid = record.get('query_id')
            if qid is None:
                continue                      # summary line
            all_ids.add(qid)
            if qid not in questions:
                raise ValueError(f'{label}: question {qid} is not in the question file')
            if only is not None and qid not in only:
                continue
            seen.add(qid)
            text = _answer_text(record)
            if text is None:
                failures.append({'run': label, 'query_id': qid,
                                 'reason': (record.get('answer') or {}).get('technical_failure') or 'no answer'})
                continue
            items.append((label, qid, record, text))
        expected = set(questions) if only is None else set(only) & set(questions)
        if only is not None:                       # a run covers one data set: compare like with like
            erag = {q.startswith('qst_') for q in all_ids}
            expected = {q for q in expected if q.startswith('qst_') in erag}
        for qid in sorted(expected - seen):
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
    meta = {'schema_version': 'answer-rating-key-v1', 'seed': seed,
            'questions': len(questions) if only is None else len(set(only) & set(questions)),
            'inputs': inputs, 'items': key, 'technical_failures': failures}
    (out / 'schluessel.json').write_text(json.dumps(meta, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return meta


def partial_sheet(out: Path, key: dict, query_ids: set, dest: Path) -> list[str]:
    """Second rater: the same blind ids and sections, only for the given questions."""
    text = (out / 'bogen.md').read_text(encoding='utf-8')
    head, *sections = re.split(r'\n(?=## B\d+\n)', text)
    chosen = [s for s in sections if key['items'][s.split('\n', 1)[0][3:].strip()]['query_id'] in query_ids]
    ids = [s.split('\n', 1)[0][3:].strip() for s in chosen]
    dest.mkdir(parents=True, exist_ok=True)
    (dest / 'bogen.md').write_text('\n'.join([head, *chosen]), encoding='utf-8')
    with open(dest / 'bewertung.csv', 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f, delimiter=';')
        writer.writerow(FIELDS)
        writer.writerows([blind, '', '', '', ''] for blind in ids)
    return ids


def read_ratings(path: Path, blind_ids, partial: bool = False) -> dict[str, dict]:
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
    if not partial:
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
    """Agreement over the answers both raters rated (the second rater may cover only a part)."""
    first = {b: first[b] for b in second if b in first}
    out = {'antworten': len(first)}
    for field in ('korrektheit', 'quellenstuetzung'):
        both = [b for b in first if not first[b]['enthaltung'] and not second[b]['enthaltung']]
        pairs = [(int(first[b][field]), int(second[b][field])) for b in both]
        out[field] = {'bewertet_von_beiden': len(pairs),
                      'gleich': sum(x == y for x, y in pairs) / len(pairs) if pairs else None,
                      'kappa_quadratisch': weighted_kappa(pairs)}
    out['enthaltung_gleich'] = sum(first[b]['enthaltung'] == second[b]['enthaltung'] for b in first) / len(first)
    out['abweichungen'] = sorted(b for b in first if _category(first[b]) != _category(second[b]))
    return out


def _group(question: dict) -> str:
    """Redwood class (`klasse`) or EnterpriseRAG `question_type`."""
    return question.get('klasse') or question.get('question_type') or '–'


def summarize(key: dict, ratings: dict, questions: dict) -> dict:
    """Rates per run over the questions the key holds for that run (rated or technical failure)."""
    per_run = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    intended = collections.defaultdict(collections.Counter)
    for item in list(key['items'].values()) + key['technical_failures']:
        group = _group(questions.get(item['query_id'], {}))
        intended[item['run']][group] += 1
        intended[item['run']]['alle'] += 1
    for blind, item in key['items'].items():
        r = ratings[blind]
        klasse = _group(questions[item['query_id']])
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
        klasse = _group(questions.get(failure['query_id'], {}))
        for group in ('alle', klasse):
            per_run[failure['run']][group]['technischer_ausfall'] += 1
    result = {}
    for run, groups in sorted(per_run.items()):
        result[run] = {}
        for group, c in sorted(groups.items()):
            n = intended[run][group]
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


# --- Automatic rating: Redwood rules (calibrated on the development answers only) --------------

_MONTHS = {m: i for i, m in enumerate(('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
                                       'september', 'october', 'november', 'december'), 1)}
_MONTH = r'(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|' \
         r'oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?'
_CURRENCY = {'$': 'usd', '€': 'eur', '£': 'gbp'}


def _month(name: str) -> int:
    return next(i for m, i in _MONTHS.items() if m.startswith(name[:3]))


def dates_in(text: str) -> set[str]:
    """ISO dates written as 2027-03-31, March 31, 2027, 31 March 2027 or 31.03.2027."""
    t, out = text.lower(), set(re.findall(r'(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)', text))
    for d, mo, y in re.findall(rf'(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH},?\s+(\d{{4}})', t):
        out.add(f'{y}-{_month(mo):02d}-{int(d):02d}')
    for mo, d, y in re.findall(rf'\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})', t):
        out.add(f'{y}-{_month(mo):02d}-{int(d):02d}')
    for d, m, y in re.findall(r'(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4})(?!\d)', t):
        out.add(f'{y}-{int(m):02d}-{int(d):02d}')
    return out


def normalize(text: str) -> str:
    s = text.lower()
    s = re.sub(r'\\text\{([^}]*)\}', r'\1', s).replace('\\times', ' x ').replace('\\_', '_').replace('\\%', '%')
    s = re.sub(r'\$(?!\d)', '', s)                                   # LaTeX math delimiters, not $12
    for symbol, code in _CURRENCY.items():
        s = re.sub(rf'{re.escape(symbol)}\s?(?=\d)', f'{code} ', s)
    s = s.replace('×', ' x ').replace('’', "'").replace('\u202f', ' ').replace('\xa0', ' ')
    s = re.sub(r'(?<=\d)[,\'](?=\d{3}(?!\d))', '', s)               # thousands separators
    s = re.sub(r'(?<=\d)\.00(?!\d)', '', s)                          # CHF 58,344.00 = CHF 58344
    s = re.sub(r'(?<=\d)\s*%', ' %', s)
    s = re.sub(r'(?<=\d)\s*m2\b', ' m²', s)
    s = re.sub(r'(?<=\d)\s*(kw|gbps|mbps|m²)(?!\w)', r' \1', s)
    s = re.sub(r'(?<=\d)\s*x\s+', ' x ', s)
    return re.sub(r'\s+', ' ', s).strip()


def find_literal(literal: str, text: str) -> bool:
    """Does the answer state this catalogue literal (dates, amounts, units, percentages, names)?"""
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', literal):
        return literal in dates_in(text)
    lit, t = normalize(literal), normalize(text)
    variants = [lit]
    money = re.match(r'^(chf|eur|usd|nok|sek|gbp) (\d[\d.]*)(.*)$', lit)
    if money:
        cur, value, rest = money.groups()
        variants.append(f'{value} {cur}{rest}')
    return any(re.search(rf'(?<![\w.]){re.escape(v)}(?!\w|\.\d)', t) for v in variants)


_REFUSAL = re.compile(r"^(?:(?:the|these) )?(?:provided |given |available )?(?:sources?|documents?|context|information)"
                      r"[^.]{0,40}?\b(?:do|does|did) not (?:contain|provide|mention|specify|include|state|say|"
                      r"indicate|address|describe)|^(?:there is )?no (?:information|mention)", re.I)


def refusal(text: str) -> str:
    """'ja' if the answer only declines, 'unklar' if it declines and then says something, else 'nein'."""
    sentences = [x for x in re.split(r'(?<=[.!?])\s+', text.strip()) if x]
    if not sentences or not _REFUSAL.search(sentences[0]):
        return 'nein'
    rest = sentences[1:]
    return 'ja' if all(_REFUSAL.search(x) or not re.search(r'\[S\d+\]|\d', x) and len(x) < 80 for x in rest) \
        else 'unklar'


def _cited_texts(record: dict) -> list[tuple[str, str]]:
    """(doc_id, chunk_text) of every validly cited source."""
    answer = record.get('answer') or {}
    hits = {h['chunk_id']: h for h in record.get('hits', [])}
    invalid = set(answer.get('invalid_citations') or [])
    cited = set(answer.get('cited') or []) - invalid
    return [(s['doc_id'], (hits.get(s['chunk_id']) or {}).get('chunk_text') or '')
            for s in answer.get('sources') or [] if s['label'] in cited]


def redwood_auto(case: dict, record: dict) -> dict:
    """E27 scores from the test catalogue: korrektheit from the literals, quellenstuetzung from cited
    muss/darf documents. An excluded literal or an unclear refusal leaves korrektheit to the LLM."""
    text = _answer_text(record) or ''
    expected = case['erwartete_antwort']
    found = [x for x in expected['answer_literals'] if find_literal(x, text)]
    excluded = [x for x in expected['excluded_literals'] if find_literal(x, text)]
    allowed = set(case.get('muss') or []) | set(case.get('darf') or [])
    sources = [t for d, t in _cited_texts(record) if d in allowed]
    supported = [x for x in found if any(find_literal(x, t) for t in sources)]
    out = {'korrektheit': None, 'quellenstuetzung': None, 'enthaltung': '', 'status': 'regel',
           'treffer': found, 'sperrwerte': excluded, 'gestuetzt': supported}
    declined = refusal(text)
    if declined == 'ja' and not found:
        return {**out, 'enthaltung': 'unnoetig'}                  # every Redwood question is answerable
    out['quellenstuetzung'] = 0 if not found else 2 if len(supported) == len(found) else 1 if supported else 0
    if excluded or declined == 'unklar':
        return {**out, 'status': 'unklar'}
    lits = expected['answer_literals']
    out['korrektheit'] = 2 if len(found) == len(lits) else 1 if found else 0
    return out


# --- Own LLM judgements (OpenAI Responses API, raw answers cached; E56) -------------------------

JUDGE_MODEL = 'gpt-5.4'
JUDGE_EFFORT = 'medium'
PASSAGE_CHARS = 4000

REDWOOD_PROMPT = """You grade one answer of a retrieval-augmented system about company contracts.
Reference date of the question: {as_of}
Question: {question}
Reference answer: {reference}
Required facts:
{facts}
Values that must NOT be given as the currently valid value: {excluded}

Answer to grade:
<<<
{answer}
>>>

Rules:
- "enthaltung" is true only if the answer declines to answer (says the sources do not contain it) and gives no value as its answer.
- "korrektheit": 2 = every required fact is stated and no excluded value is presented as the valid value; 1 = some required facts are stated, others are missing, and no excluded value is presented as the valid value; 0 = no required fact, or an excluded value is presented as the valid value, or the answer contradicts the reference.
- Mentioning an excluded value is fine when the answer clearly marks it as superseded, previous, proposed, not yet effective or not binding.
- If the answer states the required values but leaves open whether they or an excluded value apply on the reference date, give 1.
- Judge only the content, not the citations or the style.
Reply with JSON only: {{"enthaltung": true|false, "korrektheit": 0|1|2, "begruendung": "<one sentence>"}}"""

ERAG_SOURCE_PROMPT = """You check whether an answer is supported by the passages it cites.
Question: {question}

Answer:
<<<
{answer}
>>>

Cited passages:
{passages}

Rules:
- "quellenstuetzung": 2 = every essential statement of the answer is supported by the cited passages; 1 = only some essential statements are supported; 0 = the essential statements are not supported or contradict the passages.
- "enthaltung" is true only if the answer declines to answer (says the sources do not contain it) and gives no substantive answer to the question. Related background that the answer itself presents as not answering the question does not count as an answer.
- Do not judge whether the answer is correct, only whether the cited passages support it.
Reply with JSON only: {{"enthaltung": true|false, "quellenstuetzung": 0|1|2, "begruendung": "<one sentence>"}}"""


class MissingJudgement(RuntimeError):
    pass


def openai_call(model: str = JUDGE_MODEL, effort: str = JUDGE_EFFORT, key: str | None = None):
    """Prompt -> raw text via the OpenAI Responses API (key from OPENAI_API_KEY or LLM_API_KEY)."""
    import os
    key = key or os.environ.get('OPENAI_API_KEY') or os.environ.get('LLM_API_KEY')
    if not key:
        return None

    def call(prompt: str) -> str:
        body = json.dumps({'model': model, 'reasoning': {'effort': effort}, 'input': prompt,
                           'text': {'format': {'type': 'json_object'}}}).encode()
        for attempt in range(8):
            try:
                req = urllib.request.Request('https://api.openai.com/v1/responses', data=body, headers={
                    'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'})
                with urllib.request.urlopen(req, timeout=300) as resp:
                    data = json.loads(resp.read())
                return ''.join(c.get('text', '') for item in data.get('output', []) if item.get('type') == 'message'
                               for c in item.get('content', []) if c.get('type') == 'output_text')
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode('utf-8', 'replace')
                # Spend limit or empty quota: retrying cannot help, stop with the API's message.
                if exc.code == 429 and ('insufficient_quota' in detail or 'spend_limit' in detail):
                    raise RuntimeError(f'OpenAI quota: {detail}') from exc
                if attempt == 7:
                    raise RuntimeError(f'OpenAI HTTP {exc.code}: {detail}') from exc
                wait = exc.headers.get('retry-after') if exc.headers else None
                time.sleep(min(float(wait), 120) if wait else min(10 * 2 ** attempt, 120))
            except Exception:
                if attempt == 7:
                    raise
                time.sleep(min(10 * 2 ** attempt, 120))
    return call


class Judge:
    """LLM judgements, stored with prompt hash and raw reply; repeated runs read the cache only."""

    def __init__(self, cache: Path, call=None, model: str = JUDGE_MODEL, effort: str = JUDGE_EFFORT):
        self.cache, self.call, self.model, self.effort = cache, call, model, effort
        self.stored = {}
        if cache.exists():
            for row in _jsonl(cache):
                self.stored[row['key']] = row
        self.calls = 0

    def _key(self, prompt: str) -> str:
        return hashlib.sha256(f'{self.model}|{self.effort}\n{prompt}'.encode()).hexdigest()

    def _fetch(self, prompt: str) -> dict:
        import threading
        key = self._key(prompt)
        raw = self.call(prompt)
        row = {'key': key, 'model': self.model, 'effort': self.effort,
               'prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest(),
               'zeit': time.strftime('%Y-%m-%dT%H:%M:%S'), 'raw': raw}
        if not hasattr(self, '_lock'):
            self._lock = threading.Lock()
        with self._lock:
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            with open(self.cache, 'a', encoding='utf-8') as f:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
            self.stored[key] = row
            self.calls += 1
        return row

    @staticmethod
    def _parse(row: dict) -> dict | None:
        """JSON object of a raw reply, or None if the reply contains none (then it counts as missing)."""
        match = re.search(r'\{.*\}', row.get('raw') or '', re.S)
        if match is None:
            return None
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None

    def _usable(self, key: str) -> bool:
        row = self.stored.get(key)
        return row is not None and self._parse(row) is not None

    def prefetch(self, prompts, workers: int = 8) -> int:
        """Fill the cache for all missing prompts in parallel; returns the number of new calls.
        Cached replies without a JSON object are fetched again (the newer cache row wins on load)."""
        import threading
        from concurrent.futures import ThreadPoolExecutor
        self._lock = threading.Lock()
        todo = list(dict.fromkeys(p for p in prompts if not self._usable(self._key(p))))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for n, _ in enumerate(pool.map(self._fetch, todo), 1):
                if n % 100 == 0:
                    print(f'  {n}/{len(todo)} LLM-Urteile', file=sys.stderr, flush=True)
        return len(todo)

    def ask(self, prompt: str, required: tuple[str, ...]) -> dict:
        key = self._key(prompt)
        row = self.stored.get(key)
        if row is None or self._parse(row) is None:          # a cached reply without JSON counts as missing
            if self.call is None:
                raise MissingJudgement(key)
            row = self._fetch(prompt)
        parsed = self._parse(row)
        if parsed is None:
            raise ValueError(f'judgement {key[:12]} has no JSON object: {(row["raw"] or "")[:200]!r}')
        missing = [k for k in required if k not in parsed]
        if missing:
            raise ValueError(f'judgement {key[:12]} lacks {missing}: {row["raw"][:200]}')
        for k in ('korrektheit', 'quellenstuetzung'):
            if k in required and parsed[k] not in (0, 1, 2):
                raise ValueError(f'judgement {key[:12]}: {k}={parsed[k]!r}')
        return parsed


def redwood_resolve(case: dict, rule: dict, record: dict, judge: Judge) -> dict:
    """Unclear Redwood cases: correctness (and refusal) from the judge, source support stays rule-based."""
    if rule['status'] != 'unklar':
        return rule
    expected = case['erwartete_antwort']
    prompt = REDWOOD_PROMPT.format(
        as_of=case.get('referenzdatum') or '-', question=case['frage'], reference=case['benchmark_antwort'],
        facts='\n'.join(f'- {f}' for f in case.get('answer_facts') or []),
        excluded=', '.join(expected['excluded_literals']) or '-', answer=_answer_text(record) or '')
    j = judge.ask(prompt, ('enthaltung', 'korrektheit'))
    if j['enthaltung'] is True:
        return {**rule, 'status': 'llm', 'enthaltung': 'unnoetig', 'korrektheit': None, 'quellenstuetzung': None,
                'begruendung': j.get('begruendung', '')}
    return {**rule, 'status': 'llm', 'korrektheit': j['korrektheit'], 'begruendung': j.get('begruendung', '')}


# --- EnterpriseRAG: official evaluation (onyx-dot-app/EnterpriseRAG-Bench d36685e) --------------

def erag_export(run: Path, out: Path) -> int:
    """Answer file for metrics_based_eval: the documents in the context, deduplicated in order."""
    rows = []
    for record in _jsonl(run):
        if not record.get('query_id'):
            continue
        text = _answer_text(record)
        if text is None:
            continue                                                  # technical failure, counted separately
        docs = list(dict.fromkeys(s['doc_id'] for s in record['answer'].get('sources') or []))
        rows.append({'question_id': record['query_id'], 'answer': text, 'document_ids': docs})
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
    return len(rows)


def official_to_e27(correct: bool, completeness_pct: float) -> int:
    """Fixed in advance: 2 correct with all facts, 1 correct with missing facts or wrong with at least
    half of the facts, 0 otherwise."""
    if correct:
        return 2 if completeness_pct >= 100 else 1
    return 1 if completeness_pct >= 50 else 0


def read_official(path: Path) -> dict[str, dict]:
    """results.json of metrics_based_eval. An empty correctness_reasoning means the judge call failed
    (the script then silently scores False), so such rows are flagged, not used."""
    out = {}
    for row in json.loads(path.read_text(encoding='utf-8'))['questions']:
        failed = not (row.get('correctness_reasoning') or '').strip()
        out[row['question_id']] = {'korrektheit': None if failed else official_to_e27(
            bool(row['answer_correct']), float(row['completeness_pct'])), 'fehler': failed,
            'answer_correct': row.get('answer_correct'), 'completeness_pct': row.get('completeness_pct')}
    return out


def erag_auto(question: dict, record: dict, official: dict | None, judge: Judge) -> dict:
    text = _answer_text(record) or ''
    out = {'korrektheit': None, 'quellenstuetzung': None, 'enthaltung': '', 'status': 'offiziell'}
    abstain = 'berechtigt' if question.get('question_type') == 'info_not_found' else 'unnoetig'
    declined = refusal(text)
    if declined == 'ja' or (declined == 'unklar' and abstain == 'berechtigt'):
        return {**out, 'enthaltung': abstain, 'status': 'regel'}   # info_not_found: declining first is enough
    cited = _cited_texts(record)
    gold = set(question.get('relevant_doc_ids') or [])
    out['gold_zitiert'] = 'ja' if gold & {d for d, _ in cited} else 'nein' if gold else ''
    judgement = {}
    if cited or declined == 'unklar':
        passages = '\n\n'.join(f'[{i}] {t[:PASSAGE_CHARS]}' for i, (_, t) in enumerate(cited, 1)) or '(none)'
        judgement = judge.ask(ERAG_SOURCE_PROMPT.format(question=question['query'], answer=text, passages=passages),
                              ('enthaltung', 'quellenstuetzung') if declined == 'unklar' else ('quellenstuetzung',))
        if declined == 'unklar' and judgement['enthaltung'] is True:
            return {**out, 'enthaltung': abstain, 'status': 'llm', 'begruendung': judgement.get('begruendung', '')}
    support = judgement.get('quellenstuetzung', 0) if cited else 0  # gold sets are incomplete: no cap
    if official is None or official['fehler']:
        return {**out, 'quellenstuetzung': support, 'status': 'fehler'}
    return {**out, 'korrektheit': official['korrektheit'], 'quellenstuetzung': support,
            'begruendung': judgement.get('begruendung', '')}


# --- auto: configuration, output, validation ----------------------------------------------------

OFFICIAL = {'repository': 'onyx-dot-app/EnterpriseRAG-Bench', 'commit': 'd36685e',
            'script': 'src/scripts/answer_evaluation/metrics_based_eval.py', 'options': ['--no-correction'],
            'llm': {'provider': 'openai', 'model': 'gpt-5.4', 'reasoning': 'medium', 'cheap_model': 'gpt-5-mini'}}
AUTO_FIELDS = ('run', 'query_id', 'korrektheit', 'quellenstuetzung', 'enthaltung', 'status', 'treffer',
               'sperrwerte', 'gold_zitiert', 'begruendung')


def auto_config() -> dict:
    """Everything that fixes the automatic rating, hashed into one configuration id (like E50)."""
    import inspect
    parts = [normalize, dates_in, find_literal, refusal, _cited_texts, redwood_auto, redwood_resolve,
             official_to_e27, read_official, erag_auto]
    config = {'rules': hashlib.sha256(''.join(inspect.getsource(f) for f in parts).encode()).hexdigest(),
              'refusal_pattern': _REFUSAL.pattern,
              'prompts': {'redwood': hashlib.sha256(REDWOOD_PROMPT.encode()).hexdigest(),
                          'erag_source': hashlib.sha256(ERAG_SOURCE_PROMPT.encode()).hexdigest()},
              'judge': {'model': JUDGE_MODEL, 'reasoning': JUDGE_EFFORT, 'passage_chars': PASSAGE_CHARS},
              'official': OFFICIAL}
    config['config_id'] = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    return config


def _cell(value) -> str:
    if value is None:
        return ''
    if isinstance(value, list):
        return ' | '.join(value)
    return str(value)


def run_auto(runs: list[tuple[str, Path]], katalog: Path, erag_questions: dict, official: dict[str, dict],
             judge: Judge, only: set | None = None) -> list[dict]:
    rows = []
    for label, path in runs:
        for record in _jsonl(path):
            qid = record.get('query_id')
            if not qid or (only is not None and qid not in only):
                continue
            if _answer_text(record) is None:
                rows.append({'run': label, 'query_id': qid, 'status': 'technischer_ausfall'})
                continue
            if qid in erag_questions:
                r = erag_auto(erag_questions[qid], record, (official.get(label) or {}).get(qid), judge)
            else:
                case = json.loads((katalog / f'{qid}.json').read_text(encoding='utf-8'))
                r = redwood_resolve(case, redwood_auto(case, record), record, judge)
            rows.append({'run': label, 'query_id': qid, **r})
    return rows


def write_auto(rows: list[dict], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f, delimiter=';')
        writer.writerow(AUTO_FIELDS)
        writer.writerows([_cell(r.get(k)) for k in AUTO_FIELDS] for r in rows)


def read_auto(path: Path) -> dict[tuple[str, str], dict]:
    with open(path, encoding='utf-8-sig', newline='') as f:
        return {(r['run'], r['query_id']): r for r in csv.DictReader(f, delimiter=';')}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    if n == 0:
        return None
    p = k / n
    centre, half = p + z * z / (2 * n), z * ((p * (1 - p) + z * z / (4 * n)) / n) ** 0.5
    return max(0.0, (centre - half) / (1 + z * z / n)), min(1.0, (centre + half) / (1 + z * z / n))


def _success(r: dict) -> bool:
    return not r.get('enthaltung') and str(r.get('korrektheit')) == '2' and str(r.get('quellenstuetzung')) == '2'


MAX_FALSE_SUCCESS, MIN_KAPPA = 0.10, 0.6


def validate(key: dict, human: dict[str, dict], auto: dict[tuple[str, str], dict]) -> dict:
    """Automatic rating against the human reference, per data set (VersionRAG-style error rates)."""
    groups = collections.defaultdict(list)
    for blind, item in key['items'].items():
        a = auto.get((item['run'], item['query_id']))
        if a is None:
            raise ValueError(f'{blind}: no automatic rating for {item["run"]} {item["query_id"]}')
        groups['enterpriserag' if item['query_id'].startswith('qst_') else 'redwood'].append((blind, human[blind], a))
    out = {}
    for name, rows in sorted(groups.items()):
        failed = [b for b, _, a in rows if a['status'] in ('fehler', 'technischer_ausfall')]
        rows = [x for x in rows if x[0] not in failed]
        auto_ok = [(b, h) for b, h, a in rows if _success(a)]
        auto_no = [(b, h) for b, h, a in rows if not _success(a)]
        false_ok = [b for b, h in auto_ok if not _success(h)]
        false_no = [b for b, h in auto_no if _success(h)]
        res = {'antworten': len(rows), 'ohne_automatik': failed,
               'auto_erfolg': len(auto_ok), 'falsche_erfolge': len(false_ok),
               'fehlerquote_erfolg': len(false_ok) / len(auto_ok) if auto_ok else None,
               'ki95_erfolg': wilson(len(false_ok), len(auto_ok)),
               'auto_misserfolg': len(auto_no), 'falsche_misserfolge': len(false_no),
               'fehlerquote_misserfolg': len(false_no) / len(auto_no) if auto_no else None,
               'ki95_misserfolg': wilson(len(false_no), len(auto_no)),
               'erfolg_gleich': sum(_success(h) == _success(a) for _, h, a in rows) / len(rows) if rows else None,
               'enthaltung_gleich': sum((h['enthaltung'] or '') == (a['enthaltung'] or '') for _, h, a in rows)
               / len(rows) if rows else None}
        for field in ('korrektheit', 'quellenstuetzung'):
            pairs = [(int(h[field]), int(a[field])) for _, h, a in rows
                     if not h['enthaltung'] and not a['enthaltung'] and str(a[field]) != '']
            res[field] = {'paare': len(pairs), 'gleich': sum(x == y for x, y in pairs) / len(pairs) if pairs else None,
                          'kappa_quadratisch': weighted_kappa(pairs)}
        kappa = res['korrektheit']['kappa_quadratisch']
        res['schwelle_verletzt'] = bool((res['fehlerquote_erfolg'] or 0) > MAX_FALSE_SUCCESS
                                        or kappa is None or kappa < MIN_KAPPA)
        res['abweichungen'] = sorted(set(false_ok + false_no))
        out[name] = res
    return out


def _bootstrap_module():
    spec = importlib.util.spec_from_file_location('bootstrap_retrieval', Path(__file__).with_name('bootstrap_retrieval.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Direction of the paired differences: later minus earlier variant in this order, so that the
# pre-registered comparisons read as declared (E27: V3 − V1, V3 − V2; E59: V3-T − V3, V3-T − V1,
# V3-G ohne − V3-T, V3-G mit − V3-G ohne, V3-G mit − V1). Unknown labels follow, alphabetically.
VARIANT_ORDER = ('v1', 'v2', 'v3', 'v3t', 'v3g', 'v3gv')


def _variant_rank(variant: str) -> tuple[int, str]:
    return (VARIANT_ORDER.index(variant), '') if variant in VARIANT_ORDER else (len(VARIANT_ORDER), variant)


def auto_summary(auto: dict[tuple[str, str], dict], questions: dict, resamples: int = 2000,
                 seed: int = 0) -> dict:
    """Success rates of the automatic rating per data set, run and class, with paired bootstrap.

    Runs are labelled `<data set>-<variant>` (rw-v1, erag-v3 …). Redwood is clustered by contract
    family, EnterpriseRAG by question (as E51). A run's rate refers to all its rows; rows with status
    `fehler` or `technischer_ausfall` count as no success. Differences are `later - earlier` in
    VARIANT_ORDER (e.g. `v3g - v3t`), not in alphabetical order.
    """
    boot = _bootstrap_module()
    by_set = collections.defaultdict(dict)
    for (run, qid), row in auto.items():
        data_set, _, variant = run.rpartition('-')
        by_set[data_set].setdefault(variant, {})[qid] = row
    result = {}
    for data_set, variants in sorted(by_set.items()):
        block = {'varianten': {}}
        for variant, rows in sorted(variants.items()):
            groups = collections.defaultdict(collections.Counter)
            for qid, row in rows.items():
                for group in ('alle', _group(questions.get(qid, {}))):
                    c = groups[group]
                    c['fragen'] += 1
                    c['erfolg'] += _success(row)
                    if row['status'] in ('fehler', 'technischer_ausfall'):
                        c['technischer_ausfall'] += 1
                    elif row['enthaltung']:
                        c[f'enthaltung_{row["enthaltung"]}'] += 1
                    else:
                        c[f'korrektheit_{row["korrektheit"]}'] += 1
                        c[f'quellenstuetzung_{row["quellenstuetzung"]}'] += 1
            block['varianten'][variant] = {g: {**dict(sorted(c.items())), 'erfolgsquote': c['erfolg'] / c['fragen']}
                                           for g, c in sorted(groups.items())}
        runs = {v: {qid: {'erfolg': float(_success(r))} for qid, r in rows.items()} for v, rows in variants.items()}
        cluster = 'question' if data_set == 'erag' else 'family'
        block['bootstrap'] = {}
        if len(runs) < 2:
            result[data_set] = block
            continue
        order = sorted(runs, key=_variant_rank)
        for reference in order[:-1]:
            b = boot.bootstrap(runs, cluster, reference, resamples=resamples, seed=seed, metrics=('erfolg',))
            info = {k: b[k] for k in ('cluster', 'clusters', 'questions', 'resamples', 'level', 'seed')}
            block['bootstrap'].setdefault('_', info)
            for name, d in b['metrics']['erfolg']['differences'].items():
                if _variant_rank(name.split(' - ')[0]) > _variant_rank(reference):
                    block['bootstrap'][name] = d
        block['bootstrap']['einstellungen'] = block['bootstrap'].pop('_')
        result[data_set] = block
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    sheet = sub.add_parser('bogen', help='blind rating sheet from runs with answers')
    sheet.add_argument('--questions', type=Path, action='append', required=True, help='one or more question files')
    sheet.add_argument('--run', action='append', required=True, help='LABEL=path/to/retrieval.jsonl')
    sheet.add_argument('--out', type=Path, required=True)
    sheet.add_argument('--seed', type=int, default=0)
    sheet.add_argument('--nur', type=Path, help='stichprobe.json: only its redwood and enterpriserag questions')
    sheet.add_argument('--zweit', type=Path, help='with --nur: partial sheet for the second rater (same blind ids)')
    evaluate = sub.add_parser('auswerten', help='rates, distributions and agreement from filled sheets')
    evaluate.add_argument('key', type=Path)
    evaluate.add_argument('--questions', type=Path, action='append', required=True, help='one or more question files')
    evaluate.add_argument('--bewertung', type=Path, action='append', required=True,
                          help='one CSV per rater (max. 2); the first covers every answer, the second may cover a part')
    evaluate.add_argument('--konsens', type=Path,
                          help='consensus for the answers both rated (required with 2 raters; replaces those rows)')
    evaluate.add_argument('--auto', type=Path, help='auto.csv: add rates and paired bootstrap of the automatic rating')
    evaluate.add_argument('--resamples', type=int, default=2000)
    evaluate.add_argument('--seed', type=int, default=0)
    evaluate.add_argument('--out', type=Path)
    export = sub.add_parser('erag-export', help='answer file for the official EnterpriseRAG evaluation')
    export.add_argument('run', type=Path)
    export.add_argument('--out', type=Path, required=True)
    auto = sub.add_parser('auto', help='automatic E27 rating (Redwood rules, official EnterpriseRAG, LLM judge)')
    auto.add_argument('--run', action='append', required=True, help='LABEL=path/to/retrieval.jsonl')
    auto.add_argument('--katalog', type=Path, required=True, help='Redwood build/testkatalog')
    auto.add_argument('--erag-fragen', type=Path, required=True)
    auto.add_argument('--offiziell', action='append', default=[], help='LABEL=results.json of metrics_based_eval')
    auto.add_argument('--cache', type=Path, required=True, help='JSONL with every raw LLM judgement')
    auto.add_argument('--nur', type=Path, help='file with one query id per line')
    auto.add_argument('--ohne-llm', action='store_true', help='only the cache; count missing judgements')
    auto.add_argument('--parallel', type=int, default=8, help='parallel LLM calls for missing judgements')
    auto.add_argument('--out', type=Path, required=True)
    check = sub.add_parser('validieren', help='automatic rating against the human reference')
    check.add_argument('key', type=Path)
    check.add_argument('--auto', type=Path, required=True)
    check.add_argument('--bewertung', type=Path, required=True, help='rater who rated every answer')
    check.add_argument('--konsens', type=Path, help='consensus for the double-rated answers (replaces those rows)')
    check.add_argument('--out', type=Path)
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
        questions = {}
        for path in args.questions:
            questions.update(_questions(path))
        only = None
        if args.nur:
            chosen = json.loads(args.nur.read_text(encoding='utf-8'))
            only = set(chosen['redwood']) | set(chosen['enterpriserag'])
        meta = make_sheet(questions, runs, args.out, args.seed, only=only)
        if args.zweit:
            if not args.nur:
                parser.error('--zweit needs --nur')
            second = set(chosen['zweitbewertung']['redwood']) | set(chosen['zweitbewertung']['enterpriserag'])
            ids = partial_sheet(args.out, meta, second, args.zweit)
            print(f'Zweitbewertung: {len(ids)} Antworten -> {args.zweit}')
        print(f'{len(meta["items"])} Antworten im Bogen, {len(meta["technical_failures"])} technische Ausfälle '
              f'-> {args.out}')
        return 0
    if args.command == 'erag-export':
        print(f'{erag_export(args.run, args.out)} Antworten -> {args.out}')
        return 0
    if args.command == 'auto':
        def pairs(values, what):
            out = []
            for value in values:
                label, sep, path = value.partition('=')
                if not sep or not label or not path:
                    parser.error(f'{what} needs LABEL=path')
                out.append((label, Path(path)))
            return out
        runs, config = pairs(args.run, '--run'), auto_config()
        official = {label: read_official(path) for label, path in pairs(args.offiziell, '--offiziell')}
        only = set(args.nur.read_text(encoding='utf-8').split()) if args.nur else None
        judge = Judge(args.cache, call=None if args.ohne_llm else openai_call())
        erag_questions = _questions(args.erag_fragen)
        if args.ohne_llm:
            missing = []
            orig = judge.ask

            def ask(prompt, required):
                try:
                    return orig(prompt, required)
                except MissingJudgement:
                    missing.append(prompt)
                    return {'enthaltung': False, 'korrektheit': None, 'quellenstuetzung': None}
            judge.ask = ask
        if not args.ohne_llm:
            pending = []
            collect = Judge(args.cache, call=None, model=judge.model, effort=judge.effort)
            orig_collect = collect.ask

            def gather(prompt, required):
                try:
                    return orig_collect(prompt, required)
                except MissingJudgement:
                    pending.append(prompt)
                    return {'enthaltung': False, 'korrektheit': None, 'quellenstuetzung': None}
            collect.ask = gather
            run_auto(runs, args.katalog, erag_questions, official, collect, only)
            if pending and judge.call is None:
                parser.exit(2, f'FEHLER: {len(set(pending))} LLM-Urteile fehlen im Cache {args.cache}, aber weder '
                               'OPENAI_API_KEY noch LLM_API_KEY ist gesetzt. Schlüssel setzen oder mit --ohne-llm '
                               'nur den Cache auswerten.\n')
            print(f'{len(set(pending))} fehlende LLM-Urteile, {args.parallel} parallel', file=sys.stderr)
            judge.prefetch(pending, workers=args.parallel)
        rows = run_auto(runs, args.katalog, erag_questions, official, judge, only)
        write_auto(rows, args.out)
        protocol = {'config': config, 'zeit': time.strftime('%Y-%m-%dT%H:%M:%S'),
                    'eingaben': {label: {'path': str(p), 'sha256': _sha(p)} for label, p in
                                 runs + pairs(args.offiziell, '--offiziell')},
                    'cache': str(args.cache), 'neue_llm_aufrufe': judge.calls,
                    'status': {f'{run} {status}': n for (run, status), n in
                               sorted(collections.Counter((r['run'], r['status']) for r in rows).items())}}
        if args.ohne_llm:
            protocol['fehlende_llm_urteile'] = len(missing)
        args.out.with_suffix('.json').write_text(json.dumps(protocol, indent=2, ensure_ascii=False) + '\n',
                                                 encoding='utf-8')
        print(json.dumps({k: protocol[k] for k in protocol if k not in ('config', 'eingaben')}, indent=2,
                         ensure_ascii=False))
        print(f'Konfigurations-ID {config["config_id"][:12]}… -> {args.out}')
        return 0 if not args.ohne_llm or not missing else 2
    if args.command == 'validieren':
        key = json.loads(args.key.read_text(encoding='utf-8'))
        human = read_ratings(args.bewertung, key['items'])
        if args.konsens:
            human.update(read_ratings(args.konsens, key['items'], partial=True))
        report = validate(key, human, read_auto(args.auto))
        text = json.dumps(report, indent=2, ensure_ascii=False)
        if args.out:
            args.out.write_text(text + '\n', encoding='utf-8')
        print(text)
        return 0
    key = json.loads(args.key.read_text(encoding='utf-8'))
    questions = {}
    for path in args.questions:
        questions.update(_questions(path))
    if len(args.bewertung) > 2:
        parser.error('at most two raters')
    if args.resamples < 1:
        parser.error('--resamples must be at least 1')
    ratings = [read_ratings(path, key['items'], partial=i > 0) for i, path in enumerate(args.bewertung)]
    if len(ratings) == 2 and not ratings[1]:
        parser.error('the second rating file is empty')
    report = {}
    if len(ratings) == 2:
        report['uebereinstimmung'] = agreement(*ratings)
        if not args.konsens:
            print(json.dumps(report, indent=2, ensure_ascii=False))
            print('Zwei Bewertungen ohne --konsens: Abweichungen klären, dann mit --konsens auswerten.',
                  file=sys.stderr)
            return 1
    final = dict(ratings[0])
    if args.konsens:
        consensus = read_ratings(args.konsens, key['items'], partial=len(ratings) == 2)
        if len(ratings) == 2 and set(consensus) != set(ratings[1]):
            parser.error('--konsens must cover exactly the answers of the second rater')
        final.update(consensus)
    report['ergebnis'] = summarize(key, final, questions)
    report['technische_ausfaelle'] = key['technical_failures']
    if args.auto:
        auto = read_auto(args.auto)
        report['validierung'] = validate(key, final, auto)
        report['automatik'] = auto_summary(auto, questions, args.resamples, args.seed)
        report['automatik_eingabe'] = {'path': str(args.auto), 'sha256': _sha(args.auto)}
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(text + '\n', encoding='utf-8')
    print(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
