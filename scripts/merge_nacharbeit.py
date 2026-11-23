"""Merge the Modal run full-e24-v2b with the checked Nacharbeit records into one importable file.

    python scripts/merge_nacharbeit.py runs/full-e24-v2b --job attributes
    python scripts/merge_nacharbeit.py runs/full-e24-v2b --job relations

Writes <run>/<job>/merged/<candidates|relations>.jsonl plus .manifest.json and
nacharbeit-ersetzungen.json. The shard files, the Nacharbeit package and the review directory
are only read.

The plain `run_shards.py merge` refuses this run for two documented reasons:

* attributes: shards 1-206 record the labels pack with CRLF line endings, shards 207-256 with LF.
  Both hashes are accepted here only if they are exactly the CRLF and LF form of the pack file
  in this checkout; the merged manifest then lists both variants instead of one hash.
* relations: 167 shards are incomplete because 277 documents have failed windows.

Rows of documents in the Nacharbeit package are replaced by the record from the review
directory (ergebnisse/<job>.jsonl). Each replacement is checked against the package task
(same document, same text hash, digest of the original Modal record) and against the
journal (case resolved with exactly these attempts). Every task must be replaced and every
replaced document must belong to a task; after the merge every relation document must be
complete. All other rows stay byte-for-byte the Modal rows (vLLM BF16).

The replaced windows were computed with a different runtime (Ollama, gemma4:e4b Q4_K_M, see
the review configuration). The manifest says so under `nacharbeit`, and
nacharbeit-ersetzungen.json lists per document the case, attempts, model and both record
digests. Nothing is imported; candidates keep their status (no review, no confirmation).

PostgreSQL JSONB cannot store NUL. One Modal row contains a NUL that the model produced from the
literal text backslash-u0000 in a chat; that candidate is already rejected. NUL in rejected
candidates is replaced by U+FFFD and listed under `nul_repairs`; a NUL anywhere else stops the
merge. (The literal text would not work: the importer's NUL check also refuses it.)

Attributes only: overlapping windows repeat findings; without a source span (mostly a rejected
document_type label per window) the copies are byte-identical and the importer refuses them as
duplicate identities. Exact copies are kept once and listed in identische-duplikate.json;
candidates with the same identity but any other difference stop the merge.
"""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from wipro.config import digest  # noqa: E402
from wipro.extraction_schema import _pack_file  # noqa: E402
from wipro.sharding import PER_SHARD_KEYS, file_sha256, in_shard, parse_shard, shard_label  # noqa: E402

OUTPUT_NAME = {'attributes': 'candidates.jsonl', 'relations': 'relations.jsonl'}
SCHEMA = {'attributes': 'extraction-candidates-v2', 'relations': 'relation-candidates-v1'}
MERGE_VERSION = 'modal-plus-nacharbeit-v1'


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]


def labels_pack_variants(name: str) -> dict:
    """sha256 of the pack file with LF and with CRLF line endings (same content)."""
    data = _pack_file(name).read_bytes()
    lf = data.replace(b'\r\n', b'\n')
    return {'lf': sha256(lf).hexdigest(), 'crlf': sha256(lf.replace(b'\n', b'\r\n')).hexdigest()}


NUL = chr(0)
NUL_TEXT = chr(0xFFFD)   # Unicode replacement character


def _replace_nul(value):
    if isinstance(value, str):
        return value.replace(NUL, NUL_TEXT)
    if isinstance(value, dict):
        return {k: _replace_nul(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_replace_nul(v) for v in value]
    return value


def sanitize_nul(rows: dict) -> list[dict]:
    """PostgreSQL JSONB cannot store NUL. The corpus has none; the model can still emit one when it
    decodes a literal backslash-u0000 from the text. Only already rejected candidates are repaired
    (NUL -> U+FFFD); a NUL anywhere else stops the merge. Every repair is listed."""
    repairs = []
    for doc_id, row in rows.items():
        for index, candidate in enumerate(row['candidates']):
            if _replace_nul(candidate) == candidate:
                continue
            if candidate.get('status') != 'rejected':
                raise ValueError(f'{doc_id}: NUL in a candidate with status {candidate.get("status")!r}.')
            repairs.append({'doc_id': doc_id, 'candidate_index': index,
                            'field': candidate.get('field') or candidate.get('type'),
                            'original_candidate_digest': digest(candidate)})
            row['candidates'][index] = _replace_nul(candidate)
        rest = {k: v for k, v in row.items() if k != 'candidates'}
        if _replace_nul(rest) != rest:
            raise ValueError(f'{doc_id}: NUL outside the candidates.')
    return repairs


def candidate_identity(doc_id: str, candidate: dict) -> str:
    """The identity wipro.extraction_import uses (payload: candidate_id); it refuses duplicates."""
    evidence = candidate.get('evidence') or {}
    return digest({'doc_id': doc_id, 'field': candidate.get('field'), 'raw_value': candidate.get('raw_value'),
                   'label': candidate.get('label'), 'subject': candidate.get('subject'),
                   'scope': candidate.get('scope'),
                   'evidence': {key: evidence.get(key) for key in ('text', 'start', 'end')}})


def dedupe_identical(rows: dict) -> dict:
    """Overlapping windows repeat the same finding; without a source span (e.g. a rejected
    document_type label) the copies are byte-identical, and the importer refuses them. Keep the
    first copy, drop exact copies, list them; same identity with any other difference stops."""
    removed = {}
    for doc_id, row in rows.items():
        kept, seen, dropped = [], {}, Counter()
        for candidate in row['candidates']:
            key = candidate_identity(doc_id, candidate)
            if key not in seen:
                seen[key] = candidate
                kept.append(candidate)
            elif candidate == seen[key]:
                dropped[(key, candidate.get('field'))] += 1
            else:
                raise ValueError(f'{doc_id}: candidates share an import identity but differ.')
        if dropped:
            row['candidates'] = kept
            removed[doc_id] = [{'candidate_identity': key, 'field': field, 'copies_removed': n}
                               for (key, field), n in sorted(dropped.items())]
    return removed


def load_shards(run: Path, job: str, count: int) -> list[dict]:
    shards = []
    for index in range(1, count + 1):
        path = run / job / f'shard-{index:02d}-of-{count}' / OUTPUT_NAME[job]
        manifest_path = path.with_suffix('.manifest.json')
        if not path.is_file() or not manifest_path.is_file():
            raise ValueError(f'{path}: shard output or manifest missing.')
        manifest_bytes = manifest_path.read_bytes()
        manifest = json.loads(manifest_bytes)
        if manifest.get('output_sha256') != file_sha256(path):
            raise ValueError(f'{path}: file does not match its manifest.')
        if parse_shard(manifest.get('shard')) != (index, count):
            raise ValueError(f'{path}: manifest names shard {manifest.get("shard")}.')
        shards.append({'path': path, 'manifest': manifest, 'shard': (index, count),
                       'manifest_sha256': sha256(manifest_bytes).hexdigest()})
    return shards


def ranges(numbers) -> str:
    """[1, 2, 3, 7] -> '1-3,7'"""
    parts, numbers = [], sorted(numbers)
    for n in numbers:
        if parts and parts[-1][1] == n - 1:
            parts[-1][1] = n
        else:
            parts.append([n, n])
    return ','.join(str(a) if a == b else f'{a}-{b}' for a, b in parts)


def shared_configuration(shards: list[dict], job: str) -> tuple[dict, dict | None]:
    """Configuration common to all shards; the labels pack hash may differ only by line endings."""
    def config(s):
        return {k: v for k, v in s['manifest'].items() if k not in PER_SHARD_KEYS}

    shared = config(shards[0])
    variants = None
    if job == 'attributes':
        seen = Counter(s['manifest'].get('labels_pack_sha256') for s in shards)
        expected = labels_pack_variants(shared['labels_pack'])
        unknown = set(seen) - set(expected.values())
        if unknown:
            raise ValueError(f'labels_pack_sha256 not a line-ending variant of the pack file: {sorted(unknown)}')
        variants = {name: {'sha256': value, 'shards': ranges(s['shard'][0] for s in shards
                                                             if s['manifest'].get('labels_pack_sha256') == value)}
                    for name, value in expected.items() if value in seen}
        shared.pop('labels_pack_sha256')
    for s in shards[1:]:
        other = config(s)
        if job == 'attributes':
            other.pop('labels_pack_sha256', None)
        differing = sorted(k for k in shared.keys() | other.keys() if shared.get(k) != other.get(k))
        if differing:
            raise ValueError(f"{s['path']}: differs from shard 1 in {', '.join(differing)}.")
    return shared, variants


def journal_state(review: Path) -> dict:
    state = {}
    for event in read_jsonl(review / 'journal.jsonl'):
        state[event['key']] = event
    return state


def load_replacements(package: Path, review: Path, job: str) -> tuple[dict, dict]:
    tasks = {}
    for task in read_jsonl(package / 'nacharbeit.jsonl'):
        if task['job'] == job:
            if task['doc_id'] in tasks:
                raise ValueError(f"{task['doc_id']}: more than one {job} task in the package.")
            tasks[task['doc_id']] = task
    journal = journal_state(review)
    records = {}
    for record in read_jsonl(review / 'ergebnisse' / f'{job}.jsonl'):
        doc_id = record['doc_id']
        info = record.get('nacharbeit') or {}
        task = tasks.get(doc_id)
        if task is None:
            raise ValueError(f'{doc_id}: replacement without a Nacharbeit task.')
        if doc_id in records:
            raise ValueError(f'{doc_id}: more than one replacement record.')
        if info.get('case_id') != task['case_id'] or info.get('status') != 'resolved_not_reviewed':
            raise ValueError(f'{doc_id}: replacement does not belong to case {task["case_id"]}.')
        event = journal.get(task['case_id'])
        if not event or event.get('status') != 'resolved' or event.get('attempt') != info.get('attempts'):
            raise ValueError(f'{doc_id}: journal does not show case {task["case_id"]} resolved by these attempts.')
        if record.get('schema_version') != SCHEMA[job] or record.get('text_sha256') != task['text_sha256']:
            raise ValueError(f'{doc_id}: replacement schema or text hash differs from the package.')
        records[doc_id] = record
    missing = sorted(set(tasks) - set(records))
    if missing:
        raise ValueError(f'{len(missing)} {job} tasks have no resolved replacement, e.g. {missing[:3]}.')
    return tasks, records


def merge(run: Path, package: Path, review: Path, job: str) -> dict:
    plan = json.loads((run / 'plan.json').read_text(encoding='utf-8'))
    count = plan['shards']
    output = run / job / 'merged' / OUTPUT_NAME[job]
    manifest_path = output.with_suffix('.manifest.json')
    list_path = output.parent / 'nacharbeit-ersetzungen.json'
    shards_path = output.parent / 'shards.json'
    dup_path = output.parent / 'identische-duplikate.json'
    if any(p.exists() for p in (output, manifest_path, list_path, shards_path, dup_path)):
        raise ValueError(f'{output.parent}: merge output already exists; remove it deliberately first.')

    shards = load_shards(run, job, count)
    shared, variants = shared_configuration(shards, job)
    tasks, replacements = load_replacements(package, review, job)
    review_config = json.loads((review / 'konfiguration.json').read_text(encoding='utf-8'))

    rows, origin = {}, {}
    for s in shards:
        for row in read_jsonl(s['path']):
            doc_id = row['doc_id']
            if doc_id in rows:
                raise ValueError(f'{doc_id}: present in more than one shard.')
            if not in_shard(doc_id, s['shard']):
                raise ValueError(f"{doc_id}: does not belong to shard {shard_label(s['shard'])}.")
            rows[doc_id], origin[doc_id] = row, s
    announced = sum(s['manifest']['documents'] for s in shards)
    if len(rows) != announced:
        raise ValueError(f'Shard files contain {len(rows)} documents, manifests announce {announced}.')

    replaced = []
    for doc_id, record in sorted(replacements.items()):
        old = rows.get(doc_id)
        if old is None:
            raise ValueError(f'{doc_id}: replacement for a document that is not in the run.')
        task = tasks[doc_id]
        if digest(old) != record['nacharbeit']['original_output_sha256']:
            raise ValueError(f'{doc_id}: Modal record differs from the one the Nacharbeit started from.')
        if origin[doc_id]['shard'][0] != task['shard']:
            raise ValueError(f'{doc_id}: package names shard {task["shard"]}, run has it in another shard.')
        rows[doc_id] = record
        replaced.append({'doc_id': doc_id, 'case_id': task['case_id'], 'shard': task['shard'],
                         'attempts': record['nacharbeit']['attempts'],
                         'modal_record_digest': digest(old), 'replacement_record_digest': digest(record)})

    if job == 'relations':
        incomplete = sorted(d for d, r in rows.items()
                            if r.get('complete') is not True or r.get('windows_completed') != r.get('windows_expected'))
        if incomplete:
            raise ValueError(f'{len(incomplete)} relation documents stay incomplete, e.g. {incomplete[:3]}.')
    nul_repairs = sanitize_nul(rows)
    duplicates = dedupe_identical(rows) if job == 'attributes' else {}

    output.parent.mkdir(parents=True, exist_ok=True)
    order = sorted(rows)
    with output.open('x', encoding='utf-8', newline='\n') as stream:
        for doc_id in order:
            stream.write(json.dumps(rows[doc_id], ensure_ascii=False, allow_nan=False) + '\n')

    events = read_jsonl(review / 'journal.jsonl')
    attempt_models = {e['attempt']: e['model'] for e in events
                      if e.get('window') is not None and isinstance(e.get('attempt'), str) and e.get('model')}
    models = {}
    for item in replaced:
        for attempt in item['attempts']:
            model = attempt_models.get(attempt)
            item.setdefault('models', []).append(model.get('digest') if model else 'offline-reparse')
            if model:
                models[model['digest']] = model
    list_content = json.dumps({'schema_version': 'nacharbeit-ersetzungen-v1', 'job': job,
                               'replacements': replaced}, indent=2, ensure_ascii=False) + '\n'
    list_path.write_text(list_content, encoding='utf-8', newline='\n')

    manifest = dict(shared)
    manifest['documents'] = len(rows)
    manifest['shard'] = None
    if job == 'relations':
        manifest['complete'] = True
    if variants:
        manifest['labels_pack_sha256_variants'] = variants
    if any('input_documents' in s['manifest'] for s in shards):
        manifest['input_documents'] = {d: rows[d].get('text_sha256') for d in order}
    manifest['ollama_version'] = sorted({str(s['manifest'].get('ollama_version')) for s in shards})
    manifest['hosts'] = sorted({h for s in shards for h in (s['manifest'].get('hosts') or [])})
    # The importers copy the manifest into every document's provenance; the 256 shard entries
    # (~70 KB) therefore live in a side file that the manifest pins by hash.
    shard_content = json.dumps({'schema_version': 'merged-from-v1', 'job': job, 'shards': [
        {'path': s['path'].relative_to(run).as_posix(), 'shard': shard_label(s['shard']),
         'manifest_sha256': s['manifest_sha256'], 'output_sha256': s['manifest']['output_sha256'],
         'documents': s['manifest']['documents']} for s in shards]}, indent=2, ensure_ascii=False) + '\n'
    shards_path.write_text(shard_content, encoding='utf-8', newline='\n')
    manifest['merged_from'] = {'file': shards_path.name, 'sha256': sha256(shard_content.encode('utf-8')).hexdigest(),
                               'shards': len(shards)}
    manifest['nacharbeit'] = {
        'merge_version': MERGE_VERSION,
        'documents_replaced': len(replaced),
        'note': ('Rows of these documents come from the Nacharbeit: windows that failed in the Modal run '
                 '(vLLM BF16) were recomputed with the runtimes in `models` (or re-parsed offline); the other '
                 'windows of these documents and all other documents are unchanged Modal results. '
                 'Technically checked candidates, not reviewed.'),
        'models': models,
        'profiles': sorted({e['profile'] for e in events
                            if e.get('profile') and any(e.get('attempt') in r['attempts'] for r in replaced)}),
        'review_configuration_sha256': file_sha256(review / 'konfiguration.json'),
        'package_manifest_sha256': review_config.get('package_manifest_sha256'),
        'code_commit_review': review_config.get('code_commit'),
        'replacements_file': list_path.name,
        'replacements_sha256': sha256(list_content.encode('utf-8')).hexdigest(),
    }
    manifest['nul_repairs'] = {
        'note': ('NUL characters (not storable in PostgreSQL JSONB, absent from the corpus) emitted by the model '
                 'in already rejected candidates, replaced by U+FFFD (the importer also refuses the literal text).'),
        'candidates': nul_repairs}
    if job == 'attributes':
        dup_content = json.dumps({'schema_version': 'identical-duplicates-v1', 'documents': duplicates},
                                 indent=2, ensure_ascii=False) + '\n'
        dup_path.write_text(dup_content, encoding='utf-8', newline='\n')
        by_field = Counter()
        for items in duplicates.values():
            for item in items:
                by_field[item['field']] += item['copies_removed']
        manifest['identical_duplicates'] = {
            'note': ('Byte-identical copies of a candidate (same import identity, usually a rejected '
                     'document_type label without source span repeated per window) are kept once.'),
            'documents': len(duplicates), 'copies_removed': sum(by_field.values()),
            'copies_removed_by_field': dict(sorted(by_field.items())),
            'file': dup_path.name, 'sha256': sha256(dup_content.encode('utf-8')).hexdigest()}
    manifest['output_sha256'] = file_sha256(output)
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
    return {'job': job, 'documents': len(rows), 'replaced': len(replaced), 'output': str(output),
            'labels_pack_sha256_variants': variants, 'models': sorted(models), 'nul_repairs': len(nul_repairs),
            'documents_with_identical_duplicates': len(duplicates)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('run', type=Path)
    parser.add_argument('--job', choices=sorted(OUTPUT_NAME), required=True)
    parser.add_argument('--package', type=Path, default=ROOT / 'runs' / 'nacharbeit-20261119')
    parser.add_argument('--review', type=Path, default=ROOT / 'runs' / 'nacharbeit-20261119-review')
    args = parser.parse_args()
    try:
        summary = merge(args.run, args.package, args.review, args.job)
    except ValueError as exc:
        raise SystemExit(f'merge refused: {exc}')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
