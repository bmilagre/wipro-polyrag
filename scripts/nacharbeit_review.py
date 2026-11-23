#!/usr/bin/env python3
"""Review and targeted retries for the Nacharbeit package of the Modal run full-e24-v2b.

Works on the verified, extracted package (read-only) and writes everything into a separate
review directory (default runs/nacharbeit-20261119-review/):

  init      classify every failed window from its raw answer, check that the frozen prompts and
            processors match this checkout and that existing results can be rebuilt exactly,
            and create the journal (one entry per case_id and window, status pending).
  reparse   offline, no model: relation windows whose answer ended normally (done_reason stop)
            but failed strict JSON parsing only because of literal control characters are parsed
            with json.loads(strict=False) and then go through the unchanged structure check,
            evidence binding and relation checks.
  retry     call the model again for pending windows only (original window text and offsets).
            Profiles: 'original' (settings of the Modal run) and 'nacharbeit-v1' (documented
            changes, see PROFILES). The model digest and runtime are recorded per attempt.
  report    write UEBERSICHT.md and status.json.

Journal (journal.jsonl, append-only): {key, case_id, job, window, status, ...}. The last event
per key counts; 'running' without a later event means the attempt was interrupted and the
window is retried (never counted as done). A task becomes resolved only when all its failed
windows are resolved; then a proposed replacement record (with provenance) is written to
ergebnisse/<job>.jsonl. Nothing is imported and the package is never modified.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from wipro.config import digest, text_hash  # noqa: E402
from wipro.extraction import build_candidates_from_entities  # noqa: E402
from wipro.extraction_schema import load_labels_pack  # noqa: E402
from wipro import relation_extraction as rx  # noqa: E402
from wipro.relation_schema import response_schema as relation_response_schema, valid_item  # noqa: E402
from wipro.sharding import code_sha256  # noqa: E402
from wipro import slm_extraction as sx  # noqa: E402

PACKAGE = ROOT / 'runs' / 'nacharbeit-20261119'
REVIEW = ROOT / 'runs' / 'nacharbeit-20261119-review'
LABELS_PACK = 'slm-v3-v1'
ATTRIBUTE_FILES = ('extraction.py', 'extraction_validation.py', 'slm_extraction.py')
RELATION_FILES = ('relation_extraction.py', 'relation_schema.py', 'slm_extraction.py')

# Deliberate deviations from the Modal run; every attempt records its profile and options.
PROFILES = {
    'original': {
        'description': 'Settings of the Modal run full-e24-v2b (prompts, schemas, options unchanged).',
        'attributes': {'num_predict': 1024, 'text_max_length': None},
        'relations': {'num_predict': 4096},
    },
    'nacharbeit-v1': {
        'description': ('Attributes: maxLength on every copied text in the JSON schema (document_type 200, '
                        'other fields 300 characters) and num_predict 2048, because 489/489 failed attribute '
                        'windows hit the 1024-token limit, mostly while copying a whole excerpt as '
                        'document_type evidence. Relations: unchanged schema/prompt/budget; the failures are '
                        'unbounded whitespace inside the JSON, so they are retried on a runtime whose grammar '
                        'bounds whitespace (record it per attempt).'),
        'attributes': {'num_predict': 2048, 'text_max_length': {'document_type': 200, '*': 300}},
        'relations': {'num_predict': 4096},
    },
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def read_jsonl(path):
    with open(path, encoding='utf-8') as stream:
        return [json.loads(line) for line in stream if line.strip()]


def append_jsonl(path, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a', encoding='utf-8') as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + '\n')
        stream.flush()
        os.fsync(stream.fileno())


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def window_key(case_id, window):
    return f'{case_id}#w{window}'


class Package:
    def __init__(self, path: Path):
        self.path = path
        self.tasks = read_jsonl(path / 'nacharbeit.jsonl')
        self.docs = {d['doc_id']: d for d in read_jsonl(path / 'dokumente.jsonl')}
        self.settings = json.loads((path / 'MODELLEINSTELLUNGEN.json').read_text(encoding='utf-8'))
        self.by_case = {t['case_id']: t for t in self.tasks}

    def text(self, task):
        text = self.docs[task['doc_id']]['text']
        if text_hash(text) != task['text_sha256']:
            raise ValueError(f"Original text hash mismatch for {task['case_id']}")
        return text

    def window(self, task, index):
        return next(w for w in task['failed_windows'] if w['window_index_zero_based'] == index)


# ---------------------------------------------------------------- classification

_TEXT_VALUE = re.compile(r'"(?:text|evidence)"\s*:\s*"((?:[^"\\]|\\.)*)')


def _whitespace_run(content):
    return bool(re.search(r'\s{40,}', content) or re.search(r'(?:\\n|\\t|\\r| ){30,}', content))


def classify(task, window, text):
    """Technical cause of a failed window, derived only from its logged raw answer."""
    answers = [e for e in window['raw_entries'] if 'content' in e]
    errors = [e['error'] for e in window['raw_entries'] if 'error' in e]
    content = answers[0]['content'] if answers else ''
    values = _TEXT_VALUE.findall(content)
    counts = Counter(values)
    info = {'answer_chars': len(content), 'errors': errors,
            'longest_copied_value': max((len(v) for v in values), default=0),
            'whitespace_run': _whitespace_run(content),
            'repeated_value': bool(counts) and counts.most_common(1)[0][1] >= 4,
            'tail_loop': bool(re.search(r'(.{6,120}?)\1{3,}', content[-1500:], re.S))}
    if task['job'] == 'attributes':
        eval_count = answers[0].get('eval_count') if answers else None
        fields = re.findall(r'"(\w+)"\s*:\s*\[', content)
        info.update(eval_count=eval_count, truncated_in_field=fields[-1] if fields else None,
                    hit_token_limit=eval_count == 1024)
        if info['whitespace_run']:
            cause = 'token_limit_whitespace_loop'
        elif info['truncated_in_field'] == 'document_type' and info['longest_copied_value'] > 600:
            cause = 'token_limit_document_type_copies_excerpt'
        elif info['longest_copied_value'] > 600:
            cause = 'token_limit_long_copied_value'
        elif info['repeated_value']:
            cause = 'token_limit_repeated_values'
        else:
            cause = 'token_limit_other'
        info['json_error'] = window['diagnosis'].get('message')
        return cause, info
    done = answers[0].get('done_reason') if answers else None
    info['done_reason'] = done
    if done == 'length':
        info['complete_items_before_cut'] = _complete_relation_items(content)
        cause = 'token_limit_whitespace_loop' if info['whitespace_run'] else 'token_limit_other'
        return cause, info
    try:
        parsed = json.loads(content, strict=False)
    except json.JSONDecodeError as error:
        info['json_error'] = str(error)
        return 'invalid_json', info
    try:
        json.loads(content)
    except json.JSONDecodeError as error:
        info['json_error'] = str(error)
    ok = (isinstance(parsed, dict) and set(parsed) == {'relations'} and isinstance(parsed['relations'], list)
          and all(valid_item(i) for i in parsed['relations']))
    info['items'] = len(parsed['relations']) if isinstance(parsed, dict) and isinstance(parsed.get('relations'), list) else None
    if ok and 'Invalid control character' in info.get('json_error', ''):
        return 'literal_control_character_in_string', info
    return ('invalid_relation_items' if not ok else 'other_failure'), info


def _complete_relation_items(content):
    """Number of syntactically complete relation objects before a cut (diagnostic only)."""
    decoder = json.JSONDecoder(strict=False)
    start = content.find('[')
    count, pos = 0, start + 1
    while start >= 0:
        while pos < len(content) and content[pos] in ' \t\r\n,':
            pos += 1
        try:
            _, pos = decoder.raw_decode(content, pos)
            count += 1
        except json.JSONDecodeError:
            return count
    return 0


# ---------------------------------------------------------------- rebuilding records

def attribute_entities(record):
    """Entities as produced by the extractor, recovered from an extraction-candidates-v2 row."""
    entities = {}
    for c in record['candidates']:
        value = {'text': c['raw_value'], 'start': c['evidence']['start'], 'end': c['evidence']['end'],
                 'confidence': c['score']}
        if 'label' in c:
            value['label'] = c['label']
        entities.setdefault(c['field'], []).append(value)
    return entities


def rebuild_attribute_record(text, task, extra_entities=None):
    original = task['original_output_record']
    wanted = tuple(original['requested_fields'])
    entities = {f: [] for f in wanted}
    for field, values in attribute_entities(original).items():
        entities[field].extend(values)
    for field, values in (extra_entities or {}).items():
        entities[field].extend(values)
    row = build_candidates_from_entities(text, task['doc_id'], entities, wanted, validate=True)
    row['labels_pack'] = original['labels_pack']
    row['labels_pack_sha256'] = original['labels_pack_sha256']
    return row


def _comparable(record):
    return {k: record[k] for k in ('doc_id', 'text_sha256', 'candidates', 'confirmed_attributes',
                                   'confirmed_edges', 'requested_fields')}


# ---------------------------------------------------------------- journal

class Journal:
    def __init__(self, review: Path):
        self.path = review / 'journal.jsonl'
        self.state = {}
        if self.path.exists():
            for row in read_jsonl(self.path):
                self.state[row['key']] = row

    def write(self, **row):
        row = {'at': now(), **row}
        append_jsonl(self.path, row)
        self.state[row['key']] = row
        return row

    def status(self, key):
        row = self.state.get(key)
        if row is None:
            return None
        return 'interrupted' if row['status'] == 'running' else row['status']


# ---------------------------------------------------------------- model calls

def model_identity(client, model):
    tags = client.get('/api/tags')
    tags.raise_for_status()
    found = {m['name']: m for m in tags.json().get('models', [])}
    if model not in found or not found[model].get('digest'):
        raise ValueError(f'Model {model!r} is not available with an identifiable digest.')
    try:
        version = client.get('/api/version').json().get('version')
    except Exception:  # noqa: BLE001 - version is informational
        version = None
    entry = found[model]
    identity = {'model': model, 'digest': entry['digest'], 'runtime_version': version,
                'backend': os.environ.get('WIPRO_LLM_BACKEND', 'ollama'), 'details': entry.get('details')}
    try:
        show = client.post('/api/show', json={'model': model})
        if show.status_code == 200:
            data = show.json()
            identity['details'] = data.get('details', identity['details'])
            identity['model_info'] = {k: v for k, v in (data.get('model_info') or {}).items()
                                      if k.endswith(('.file_type', 'quantization_version', 'parameter_count'))}
    except Exception:  # noqa: BLE001
        pass
    return identity


def attribute_schema(fields, vocab, max_length):
    schema = sx.response_schema(fields, vocab)
    if max_length:
        for field, prop in schema['properties'].items():
            limit = max_length.get(field, max_length.get('*'))
            if limit:
                prop['items']['properties']['text']['maxLength'] = limit
    return schema


def call_attributes(client, model, settings, profile, excerpt):
    labels = load_labels_pack(LABELS_PACK)
    vocab = sorted(set(settings['document_type_labels']))
    options = dict(settings['options'], num_predict=profile['num_predict'])
    body = {'model': model, 'stream': False, 'options': options, 'think': settings['think'],
            'format': attribute_schema(list(labels), vocab, profile['text_max_length']),
            'messages': [{'role': 'system', 'content': sx.SYSTEM_PROMPT},
                         {'role': 'user', 'content': sx.user_prompt(excerpt, labels, vocab)}]}
    response = client.post('/api/chat', json=body)
    response.raise_for_status()
    data = response.json()
    raw = {'content': data.get('message', {}).get('content', ''), 'done_reason': data.get('done_reason'),
           'eval_count': data.get('eval_count'), 'total_duration_ns': data.get('total_duration')}
    return raw, options, body['format']


def parse_attributes(raw, window_start, excerpt, text, labels):
    """Same parsing and value location as OllamaSlmExtractor.extract_entities_long, for one window."""
    if raw.get('done_reason') == 'length':
        raise ValueError('Truncated model response (done_reason length)')
    parsed = json.loads(raw['content'])
    if not isinstance(parsed, dict):
        raise ValueError('Answer is not a JSON object')
    entities = {name: [] for name in labels}
    for field in labels:
        for item in parsed.get(field) or []:
            if not isinstance(item, dict) or not isinstance(item.get('text'), str):
                continue
            span = sx.locate(excerpt, item['text'])
            if span is None:
                value = {'text': item['text'], 'start': None, 'end': None, 'confidence': 1.0}
            else:
                start, end = window_start + span[0], window_start + span[1]
                value = {'text': text[start:end], 'start': start, 'end': end, 'confidence': 1.0}
            if field == 'document_type' and isinstance(item.get('label'), str):
                value['label'] = item['label']
            entities[field].append(value)
    return entities


def call_relations(client, model, settings, profile, excerpt):
    options = dict(settings['options'], num_predict=profile['num_predict'])
    body = {'model': model, 'stream': False, 'think': settings['think'], 'options': options,
            'format': relation_response_schema(),
            'messages': [{'role': 'system', 'content': rx.SYSTEM_PROMPT},
                         {'role': 'user', 'content': rx.user_prompt(excerpt)}]}
    response = client.post('/api/chat', json=body)
    response.raise_for_status()
    data = response.json()
    raw = {'content': data.get('message', {}).get('content', ''), 'done_reason': data.get('done_reason'),
           'done': data.get('done'), 'eval_count': data.get('eval_count')}
    return raw, options


def parse_relations(raw, window_start, excerpt, text, *, strict=True):
    """Same checks as SlmRelationExtractor.extract for one window; strict=False only for reparse."""
    parsed = json.loads(raw['content'], strict=strict)
    if raw.get('done_reason') == 'length' or raw.get('done') is False:
        raise ValueError('Truncated model response')
    if (not isinstance(parsed, dict) or set(parsed) != {'relations'} or not isinstance(parsed.get('relations'), list)
            or not all(valid_item(item) for item in parsed['relations'])):
        raise ValueError('Invalid structured relation output')
    return [rx.bind_relation(text, window_start, excerpt, item) for item in parsed['relations']]


# ---------------------------------------------------------------- resolution

def finish_case(review, package, journal, task):
    """Write a proposed replacement record once every failed window of the task is resolved."""
    keys = [window_key(task['case_id'], w['window_index_zero_based']) for w in task['failed_windows']]
    if not all(journal.status(k) == 'resolved' for k in keys):
        return False
    text = package.text(task)
    attempts = [journal.state[k]['attempt'] for k in keys]
    results = [json.loads((review / journal.state[k]['result_path']).read_text(encoding='utf-8')) for k in keys]
    if task['job'] == 'attributes':
        extra = {}
        for result in results:
            for field, values in result['entities'].items():
                extra.setdefault(field, []).extend(values)
        record = rebuild_attribute_record(text, task, extra)
    else:
        original = task['original_output_record']
        candidates = {c['candidate_id']: c for c in original['candidates']}
        for result in results:
            for c in result['candidates']:
                candidates.setdefault(c['candidate_id'], c)
        completed = original['windows_completed'] + len(results)
        record = {**deepcopy(original), 'complete': completed == original['windows_expected'],
                  'windows_completed': completed, 'candidates': list(candidates.values())}
    record['nacharbeit'] = {'case_id': task['case_id'], 'attempts': attempts,
                            'original_output_sha256': digest(task['original_output_record']),
                            'status': 'resolved_not_reviewed'}
    append_jsonl(review / 'ergebnisse' / f"{task['job']}.jsonl", record)
    journal.write(key=task['case_id'], case_id=task['case_id'], job=task['job'], window=None,
                  status='resolved', attempt=attempts, note='all failed windows resolved')
    return True


# ---------------------------------------------------------------- commands

def git_commit():
    try:
        return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()
    except Exception:  # noqa: BLE001
        return None


def cmd_init(args):
    package, review = Package(args.package), args.review
    if (review / 'journal.jsonl').exists():
        sys.exit(f'{review} already has a journal; it is continued, not recreated.')
    settings = package.settings
    checks = {
        # computed like scripts/extract_documents_slm.py (system prompt only)
        'attribute_system_prompt_sha256': hashlib.sha256(sx.SYSTEM_PROMPT.encode()).hexdigest()
        == settings['attributes']['system_prompt_sha256'],
        'relation_prompt_sha256': digest({'system': rx.SYSTEM_PROMPT, 'template': rx.user_prompt('{excerpt}'),
                                          'format': relation_response_schema()}) == settings['relations']['prompt_sha256'],
        'relation_response_schema_sha256': digest(relation_response_schema()) == settings['relations']['response_schema_sha256'],
        'attribute_processors': {n: code_sha256(ROOT / 'src/wipro' / n) for n in ATTRIBUTE_FILES}
        == settings['attributes']['processor_sha256'],
        'relation_processors': {n: code_sha256(ROOT / 'src/wipro' / n) for n in RELATION_FILES}
        == settings['relations']['processor_sha256'],
        'labels_pack_fields': list(load_labels_pack(LABELS_PACK)) == settings['attributes']['requested_fields'],
    }
    rebuilt = mismatched = 0
    for task in package.tasks:
        if task['job'] == 'attributes':
            same = _comparable(rebuild_attribute_record(package.text(task), task)) == _comparable(task['original_output_record'])
            rebuilt += same
            mismatched += not same
    checks['attribute_records_rebuild_exactly'] = mismatched == 0
    if not all(checks.values()):
        sys.exit(f'Frozen configuration differs from this checkout: {checks}')
    rows, causes = [], Counter()
    for task in package.tasks:
        text = package.text(task)
        for window in task['failed_windows']:
            cause, info = classify(task, window, text)
            causes[(task['job'], cause)] += 1
            rows.append({'key': window_key(task['case_id'], window['window_index_zero_based']),
                         'case_id': task['case_id'], 'doc_id': task['doc_id'], 'job': task['job'],
                         'window': window['window_index_zero_based'], 'start': window['start'],
                         'end': window['end'], 'cause': cause, **info})
    review.mkdir(parents=True, exist_ok=True)
    (review / 'klassifikation.jsonl').write_text(
        ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
    write_json(review / 'konfiguration.json', {
        'schema_version': 'wipro-nacharbeit-review-v1', 'created_at': now(), 'package': str(args.package),
        'package_manifest_sha256': hashlib.sha256((args.package / 'PAKET-MANIFEST.json').read_bytes()).hexdigest(),
        'code_commit': git_commit(), 'frozen_configuration_checks': checks,
        'attribute_records_rebuilt': rebuilt, 'profiles': PROFILES,
        'causes': {f'{job}:{cause}': n for (job, cause), n in sorted(causes.items())}})
    journal = Journal(review)
    for row in rows:
        journal.write(key=row['key'], case_id=row['case_id'], job=row['job'], window=row['window'],
                      status='pending', cause=row['cause'])
    print(json.dumps({'windows': len(rows), 'causes': {f'{j}:{c}': n for (j, c), n in causes.items()},
                      'checks': checks}, indent=2, ensure_ascii=False))


def cmd_reparse(args):
    package, review = Package(args.package), args.review
    journal = Journal(review)
    resolved = 0
    for row in read_jsonl(review / 'klassifikation.jsonl'):
        if row['cause'] != 'literal_control_character_in_string' or journal.status(row['key']) == 'resolved':
            continue
        task = package.by_case[row['case_id']]
        text, window = package.text(task), package.window(task, row['window'])
        raw = next(e for e in window['raw_entries'] if 'content' in e)
        attempt = f"reparse-{row['key'].replace(':', '_').replace('#', '_')}"
        journal.write(key=row['key'], case_id=row['case_id'], job='relations', window=row['window'],
                      status='running', attempt=attempt, method='reparse_original_answer_json_strict_false')
        try:
            candidates = parse_relations(raw, window['start'], text[window['start']:window['end']], text, strict=False)
        except (ValueError, KeyError, TypeError) as error:
            journal.write(key=row['key'], case_id=row['case_id'], job='relations', window=row['window'],
                          status='blocked', attempt=attempt, reason=f'{type(error).__name__}: {error}')
            continue
        result_path = Path('versuche') / f'{attempt}.json'
        write_json(review / result_path, {
            'attempt': attempt, 'case_id': row['case_id'], 'window': row['window'], 'method':
            'Original Modal answer (unchanged, from the package) parsed with json.loads(strict=False); '
            'structure check, evidence binding and relation checks unchanged.',
            'model_call': False, 'raw_source': 'package faelle/<doc_id>.json raw_entries[0]',
            'raw_content_sha256': text_hash(raw['content']), 'candidates': candidates})
        journal.write(key=row['key'], case_id=row['case_id'], job='relations', window=row['window'],
                      status='resolved', attempt=attempt, result_path=result_path.as_posix(),
                      candidates=len(candidates), rejected=sum(c['status'] == 'rejected' for c in candidates))
        resolved += 1
    finished = sum(finish_case(review, package, journal, t) for t in package.tasks
                   if journal.status(t['case_id']) != 'resolved' and t['job'] == 'relations')
    print(json.dumps({'windows_resolved': resolved, 'tasks_resolved': finished}, indent=2))


def cmd_retry(args):
    from wipro.llm_backend import make_client
    package, review = Package(args.package), args.review
    journal = Journal(review)
    profile = PROFILES[args.profile]
    client = make_client(args.ollama_url, timeout=args.timeout)
    identity = model_identity(client, args.model)
    print('Model:', json.dumps(identity, ensure_ascii=False))
    labels = load_labels_pack(LABELS_PACK)
    todo = []
    for row in read_jsonl(review / 'klassifikation.jsonl'):
        status = journal.status(row['key'])
        if status in ('resolved',) or (status == 'blocked' and not args.include_blocked):
            continue
        if args.job and row['job'] != args.job or args.case and row['case_id'] not in args.case:
            continue
        if args.cause and row['cause'] not in args.cause:
            continue
        todo.append(row)
    todo = todo[:args.limit] if args.limit else todo
    print(f'{len(todo)} windows to retry with profile {args.profile}.')
    for number, row in enumerate(todo, 1):
        task = package.by_case[row['case_id']]
        text, window = package.text(task), package.window(task, row['window'])
        excerpt = text[window['start']:window['end']]
        if excerpt != window['excerpt']:
            raise ValueError(f"Window text differs for {row['key']}")
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')
        attempt = f"{args.profile}-{stamp}"
        base = dict(key=row['key'], case_id=row['case_id'], job=row['job'], window=row['window'], attempt=attempt)
        journal.write(**base, status='running', profile=args.profile, model=identity)
        started = time.perf_counter()
        raw, error, payload = None, None, {}
        try:
            job_settings = package.settings[row['job']]
            if row['job'] == 'attributes':
                raw, options, schema = call_attributes(client, args.model, job_settings, profile['attributes'], excerpt)
                payload = {'entities': parse_attributes(raw, window['start'], excerpt, text, labels)}
            else:
                raw, options = call_relations(client, args.model, job_settings, profile['relations'], excerpt)
                payload = {'candidates': parse_relations(raw, window['start'], excerpt, text)}
        except Exception as exc:  # noqa: BLE001 - every failure is journaled
            error = f'{type(exc).__name__}: {exc}'
            options = locals().get('options')
        result_path = Path('versuche') / f'{attempt}.json'
        write_json(review / result_path, {
            'attempt': attempt, 'case_id': row['case_id'], 'window': row['window'], 'start': window['start'],
            'end': window['end'], 'excerpt_sha256': text_hash(excerpt), 'profile': args.profile,
            'profile_description': PROFILES[args.profile]['description'], 'model': identity, 'options': options,
            'code_commit': git_commit(), 'seconds': round(time.perf_counter() - started, 3), 'raw': raw,
            'error': error, **payload})
        if error:
            journal.write(**base, status='blocked', reason=error, raw_path=result_path.as_posix())
        else:
            journal.write(**base, status='resolved', result_path=result_path.as_posix(), raw_path=result_path.as_posix())
            finish_case(review, package, journal, task)
        print(f"{number}/{len(todo)} {row['key']} {'resolved' if not error else 'blocked: ' + error}")


def cmd_report(args):
    package, review = Package(args.package), args.review
    journal = Journal(review)
    rows = read_jsonl(review / 'klassifikation.jsonl')
    windows = Counter((r['job'], journal.status(r['key'])) for r in rows)
    causes_open = Counter((r['job'], r['cause']) for r in rows if journal.status(r['key']) != 'resolved')
    tasks = Counter((t['job'], 'resolved' if journal.status(t['case_id']) == 'resolved' else 'open')
                    for t in package.tasks)
    reasons = Counter(journal.state[r['key']].get('reason', '')[:80] for r in rows
                      if journal.status(r['key']) == 'blocked')
    config = json.loads((review / 'konfiguration.json').read_text(encoding='utf-8'))
    status = {'generated_at': now(), 'tasks': {f'{j}:{s}': n for (j, s), n in sorted(tasks.items())},
              'windows': {f'{j}:{s}': n for (j, s), n in sorted(windows.items())},
              'open_windows_by_cause': {f'{j}:{c}': n for (j, c), n in sorted(causes_open.items())},
              'blocked_reasons': dict(reasons)}
    write_json(review / 'status.json', status)
    lines = ['# Nacharbeit full-e24-v2b – Stand der Prüfung', '', f"Erstellt: {status['generated_at']}", '',
             '## Aufgaben', '', '| Job | erledigt (resolved) | offen |', '|---|---:|---:|']
    for job in ('attributes', 'relations'):
        lines.append(f"| {job} | {tasks[(job, 'resolved')]} | {tasks[(job, 'open')]} |")
    lines += ['', '## Fenster nach Status', '', '| Job | Status | Fenster |', '|---|---|---:|']
    lines += [f'| {j} | {s} | {n} |' for (j, s), n in sorted(windows.items())]
    lines += ['', '## Ursachen (alle 770 Fenster, aus den Rohantworten)', '', '| Ursache | Fenster |', '|---|---:|']
    lines += [f'| {k} | {n} |' for k, n in config['causes'].items()]
    lines += ['', '## Offene Fenster nach Ursache', '', '| Job | Ursache | Fenster |', '|---|---|---:|']
    lines += [f'| {j} | {c} | {n} |' for (j, c), n in sorted(causes_open.items())]
    if reasons:
        lines += ['', '## Blockiert', '', *[f'- {n}× {r}' for r, n in reasons.items()]]
    lines += ['', 'Details: `klassifikation.jsonl`, `journal.jsonl`, `versuche/`, `ergebnisse/`, `konfiguration.json`.',
              'Ergebnisse sind technisch geprüfte Kandidaten (`resolved_not_reviewed`), keine fachliche Freigabe; '
              'kein DB-Import.', '']
    (review / 'UEBERSICHT.md').write_text('\n'.join(lines), encoding='utf-8')
    print(json.dumps(status, indent=2, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--package', type=Path, default=PACKAGE)
    parser.add_argument('--review', type=Path, default=REVIEW)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('init')
    sub.add_parser('reparse')
    retry = sub.add_parser('retry')
    retry.add_argument('--profile', choices=sorted(PROFILES), default='nacharbeit-v1')
    retry.add_argument('--model', default='gemma4:e4b')
    retry.add_argument('--ollama-url', default='http://localhost:11434')
    retry.add_argument('--timeout', type=float, default=900)
    retry.add_argument('--job', choices=('attributes', 'relations'))
    retry.add_argument('--case', action='append')
    retry.add_argument('--cause', action='append')
    retry.add_argument('--limit', type=int)
    retry.add_argument('--include-blocked', action='store_true')
    sub.add_parser('report')
    args = parser.parse_args()
    {'init': cmd_init, 'reparse': cmd_reparse, 'retry': cmd_retry, 'report': cmd_report}[args.command](args)


if __name__ == '__main__':
    main()
