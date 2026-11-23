import importlib.util
import json
from hashlib import sha256
from pathlib import Path

import pytest

from wipro.config import digest
from wipro.sharding import file_sha256, shard_of

SPEC = importlib.util.spec_from_file_location(
    'merge_nacharbeit', Path(__file__).resolve().parents[1] / 'scripts' / 'merge_nacharbeit.py')
mn = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mn)

TEXT_SHA = 'a' * 64
MODEL = {'model': 'gemma4:e4b', 'digest': 'd' * 64, 'backend': 'ollama'}


def doc_ids_per_shard(count=2, per_shard=2):
    found, n = {i: [] for i in range(1, count + 1)}, 0
    while any(len(v) < per_shard for v in found.values()):
        doc_id = f'dsid_{n:04d}'
        if len(found[shard_of(doc_id, count)]) < per_shard:
            found[shard_of(doc_id, count)].append(doc_id)
        n += 1
    return found


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')


def relation_row(doc_id, complete=True):
    return {'schema_version': 'relation-candidates-v1', 'doc_id': doc_id, 'text_sha256': TEXT_SHA,
            'complete': complete, 'windows_expected': 2, 'windows_completed': 2 if complete else 1,
            'candidates': []}


def attribute_row(doc_id, candidates=()):
    return {'schema_version': 'extraction-candidates-v2', 'doc_id': doc_id, 'text_sha256': TEXT_SHA,
            'labels_pack': 'slm-v3-v1', 'candidates': list(candidates)}


def build(tmp_path, job, shard_rows, replacements, pack_hashes=None):
    """Run folder with 2 shards, Nacharbeit package and review directory."""
    run, package, review = tmp_path / 'run', tmp_path / 'package', tmp_path / 'review'
    run.mkdir(parents=True)
    (run / 'plan.json').write_text(json.dumps({'shards': 2}), encoding='utf-8')
    variants = mn.labels_pack_variants('slm-v3-v1')
    for index, rows in shard_rows.items():
        path = run / job / f'shard-{index:02d}-of-2' / mn.OUTPUT_NAME[job]
        write_jsonl(path, rows)
        manifest = {'method': 'slm', 'model': 'gemma4:e4b', 'model_digest': 'vllm:x@1', 'shard': f'{index}/2',
                    'documents': len(rows), 'output_sha256': file_sha256(path)}
        if job == 'attributes':
            manifest['labels_pack'] = 'slm-v3-v1'
            manifest['labels_pack_sha256'] = (pack_hashes or {}).get(index, variants['crlf'])
        if job == 'relations':
            manifest['schema_version'] = 'relation-run-v1'
            manifest['complete'] = all(r['complete'] for r in rows)
        path.with_suffix('.manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    tasks, records, journal = [], [], []
    for doc_id, (shard, original, new) in replacements.items():
        case_id = f'{job}:{doc_id}'
        attempt = f'nacharbeit-v1-{doc_id}'
        tasks.append({'case_id': case_id, 'doc_id': doc_id, 'job': job, 'shard': shard, 'text_sha256': TEXT_SHA})
        records.append({**new, 'nacharbeit': {'case_id': case_id, 'attempts': [attempt],
                                              'original_output_sha256': digest(original),
                                              'status': 'resolved_not_reviewed'}})
        journal += [{'key': f'{case_id}#w0', 'window': 0, 'attempt': attempt, 'status': 'running',
                     'profile': 'nacharbeit-v1', 'model': MODEL},
                    {'key': f'{case_id}#w0', 'window': 0, 'attempt': attempt, 'status': 'resolved'},
                    {'key': case_id, 'window': None, 'attempt': [attempt], 'status': 'resolved'}]
    write_jsonl(package / 'nacharbeit.jsonl', tasks)
    write_jsonl(review / 'ergebnisse' / f'{job}.jsonl', records)
    write_jsonl(review / 'journal.jsonl', journal)
    (review / 'konfiguration.json').write_text(json.dumps({'package_manifest_sha256': 'p' * 64}), encoding='utf-8')
    return run, package, review


def read_output(run, job):
    folder = run / job / 'merged'
    rows = {json.loads(l)['doc_id']: json.loads(l)
            for l in (folder / mn.OUTPUT_NAME[job]).read_text(encoding='utf-8').splitlines()}
    manifest = json.loads((folder / mn.OUTPUT_NAME[job]).with_suffix('.manifest.json').read_text(encoding='utf-8'))
    return rows, manifest


def test_incomplete_relation_document_is_replaced_and_run_becomes_complete(tmp_path):
    ids = doc_ids_per_shard()
    broken = relation_row(ids[1][0], complete=False)
    fixed = relation_row(ids[1][0])
    shard_rows = {1: [broken, relation_row(ids[1][1])], 2: [relation_row(d) for d in ids[2]]}
    run, package, review = build(tmp_path, 'relations', shard_rows, {ids[1][0]: (1, broken, fixed)})

    summary = mn.merge(run, package, review, 'relations')

    rows, manifest = read_output(run, 'relations')
    assert summary['replaced'] == 1 and manifest['complete'] is True and manifest['documents'] == 4
    assert rows[ids[1][0]]['complete'] is True and rows[ids[1][0]]['nacharbeit']['case_id'] == f'relations:{ids[1][0]}'
    assert rows[ids[2][0]] == relation_row(ids[2][0])
    assert manifest['nacharbeit']['models'] == {MODEL['digest']: MODEL}
    side = (run / 'relations' / 'merged' / 'shards.json').read_bytes()
    assert manifest['merged_from']['sha256'] == sha256(side).hexdigest()
    replaced = json.loads((run / 'relations' / 'merged' / 'nacharbeit-ersetzungen.json').read_text(encoding='utf-8'))
    assert replaced['replacements'][0]['models'] == [MODEL['digest']]


def test_refuses_replacement_built_from_a_different_modal_record(tmp_path):
    ids = doc_ids_per_shard()
    broken = relation_row(ids[1][0], complete=False)
    other_start = {**broken, 'windows_completed': 0}
    shard_rows = {1: [broken, relation_row(ids[1][1])], 2: [relation_row(d) for d in ids[2]]}
    run, package, review = build(tmp_path, 'relations', shard_rows,
                                 {ids[1][0]: (1, other_start, relation_row(ids[1][0]))})
    with pytest.raises(ValueError, match='differs from the one the Nacharbeit started from'):
        mn.merge(run, package, review, 'relations')


def test_refuses_task_without_resolved_replacement(tmp_path):
    ids = doc_ids_per_shard()
    broken = relation_row(ids[1][0], complete=False)
    shard_rows = {1: [broken, relation_row(ids[1][1])], 2: [relation_row(d) for d in ids[2]]}
    run, package, review = build(tmp_path, 'relations', shard_rows, {ids[1][0]: (1, broken, relation_row(ids[1][0]))})
    write_jsonl(review / 'ergebnisse' / 'relations.jsonl', [])
    with pytest.raises(ValueError, match='no resolved replacement'):
        mn.merge(run, package, review, 'relations')


def test_labels_pack_hash_may_differ_only_by_line_endings(tmp_path):
    ids = doc_ids_per_shard()
    variants = mn.labels_pack_variants('slm-v3-v1')
    original = attribute_row(ids[1][0])
    new = attribute_row(ids[1][0], [{'field': 'product_name', 'status': 'candidate'}])
    shard_rows = {1: [original, attribute_row(ids[1][1])], 2: [attribute_row(d) for d in ids[2]]}
    run, package, review = build(tmp_path, 'attributes', shard_rows, {ids[1][0]: (1, original, new)},
                                 pack_hashes={1: variants['crlf'], 2: variants['lf']})
    mn.merge(run, package, review, 'attributes')
    _, manifest = read_output(run, 'attributes')
    assert 'labels_pack_sha256' not in manifest
    assert manifest['labels_pack_sha256_variants'] == {'crlf': {'sha256': variants['crlf'], 'shards': '1'},
                                                       'lf': {'sha256': variants['lf'], 'shards': '2'}}

    run2, package2, review2 = build(tmp_path / 'b', 'attributes', shard_rows, {ids[1][0]: (1, original, new)},
                                    pack_hashes={2: 'f' * 64})
    with pytest.raises(ValueError, match='not a line-ending variant'):
        mn.merge(run2, package2, review2, 'attributes')


def test_nul_only_repaired_in_rejected_candidates():
    rejected = {'field': 'document_type', 'status': 'rejected', 'raw_value': 'an extra \x00 here',
                'evidence': {'text': 'an extra \x00 here', 'start': None, 'end': None}}
    rows = {'d1': attribute_row('d1', [rejected])}
    repairs = mn.sanitize_nul(rows)
    assert repairs[0]['original_candidate_digest'] == digest(rejected)
    assert rows['d1']['candidates'][0]['raw_value'] == 'an extra � here'
    assert '\\u0000' not in json.dumps(rows['d1'], ensure_ascii=False)

    accepted = {**rejected, 'status': 'candidate'}
    with pytest.raises(ValueError, match='NUL in a candidate'):
        mn.sanitize_nul({'d2': attribute_row('d2', [accepted])})


def test_identical_copies_kept_once_but_differing_copies_stop():
    label = {'field': 'document_type', 'label': 'chat_thread', 'raw_value': 'chat_thread', 'status': 'rejected',
             'evidence': {'text': 'chat_thread', 'start': None, 'end': None}}
    other = {'field': 'product_name', 'raw_value': 'X', 'status': 'candidate',
             'evidence': {'text': 'X', 'start': 0, 'end': 1}}
    rows = {'d1': attribute_row('d1', [label, other, dict(label), dict(label)])}
    removed = mn.dedupe_identical(rows)
    assert rows['d1']['candidates'] == [label, other]
    assert removed == {'d1': [{'candidate_identity': mn.candidate_identity('d1', label),
                               'field': 'document_type', 'copies_removed': 2}]}

    same_identity = {**label, 'score': 0.5}
    with pytest.raises(ValueError, match='share an import identity but differ'):
        mn.dedupe_identical({'d2': attribute_row('d2', [label, same_identity])})


def test_ranges():
    assert mn.ranges([1, 2, 3, 7, 9, 10]) == '1-3,7,9-10'
