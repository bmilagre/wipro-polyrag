from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import uuid

import psycopg
import pytest

from wipro.config import text_hash
from wipro.corpus import Document
from wipro.embedding import Embedding
from wipro.extraction import build_candidates_from_entities
from wipro.extraction_import import ExtractionRun, import_action
from wipro.extraction_schema import SLM_V3_FIELDS, labels_pack_sha256
from wipro.store import Store

TEXT = 'AGREEMENT\nVersion: 1.0\nCustomer: Acme\nSupplier: Acme Ltd'


def row(doc_id='d1', text=TEXT):
    entities = {}
    for field, value in [('document_version', '1.0'), ('customer_name', 'Acme'), ('supplier_name', 'Acme Ltd')]:
        start = text.index(value)
        entities[field] = [{'text': value, 'start': start, 'end': start + len(value), 'confidence': 1.0}]
    result = build_candidates_from_entities(text, doc_id, entities, SLM_V3_FIELDS)
    result.update(labels_pack='slm-v3-v1', labels_pack_sha256=labels_pack_sha256('slm-v3-v1'))
    return result


def write_run(folder, rows=None, revision='revision-a'):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'candidates.jsonl'
    path.write_text(''.join(json.dumps(r) + '\n' for r in (rows if rows is not None else [row()])), encoding='utf-8', newline='')
    manifest = {'method': 'slm', 'model': 'test-model', 'model_digest': revision,
                'labels_pack': 'slm-v3-v1', 'labels_pack_sha256': labels_pack_sha256('slm-v3-v1'),
                'output_sha256': text_hash(path.read_text(encoding='utf-8'))}
    path.with_suffix('.manifest.json').write_text(json.dumps(manifest), encoding='utf-8', newline='')
    return path


def chunks():
    return [{'chunk_id': 'chunk-1', 'char_start': 0, 'char_end': 35},
            {'chunk_id': 'chunk-2', 'char_start': 20, 'char_end': len(TEXT)}]


def test_jsonb_separates_confirmed_attributes_and_keeps_all_candidates(tmp_path):
    run = ExtractionRun.load(write_run(tmp_path))
    payload = run.payload('d1', TEXT, chunks())
    values = list(payload['attributes']['values'].values())
    assert len(values) == 1 and values[0]['field'] == 'document_version'
    assert len(payload['extraction_candidates']) == 3
    assert payload['attributes']['provenance']['model_revision'] == 'revision-a'
    customer = next(c for c in payload['extraction_candidates'] if c['field'] == 'customer_name')
    assert customer['status'] == 'candidate'
    assert customer['evidence']['chunk_ids'] == ['chunk-1', 'chunk-2']
    assert customer['evidence']['doc_id'] == 'd1'
    assert payload == run.payload('d1', TEXT, chunks())
    assert import_action(payload, payload) == 'unchanged'
    assert import_action({'attributes': {}, 'extraction_candidates': []}, payload) == 'updated'
    changed = deepcopy(payload)
    changed['attributes']['values'] = {}
    with pytest.raises(ValueError, match='already exist'):
        import_action(payload, changed)
    assert import_action(payload, changed, replace=True) == 'updated'


@pytest.mark.parametrize('change', ['source', 'evidence', 'confirmed', 'chunks'])
def test_source_evidence_and_confirmation_are_checked_before_import(tmp_path, change):
    source = row()
    if change == 'evidence':
        source['candidates'][1]['evidence']['start'] += 1
    if change == 'confirmed':
        source['candidates'][0]['validation']['pending'] = ['consistency']
    run = ExtractionRun.load(write_run(tmp_path, [source]))
    with pytest.raises(ValueError):
        run.payload('d1', TEXT + 'changed' if change == 'source' else TEXT, [] if change == 'chunks' else chunks())


def test_invalid_rejected_finding_is_retained_without_chunk_links(tmp_path):
    source = row()
    source['candidates'].append({'field': 'supplier_name', 'raw_value': 'Invented Ltd',
        'score': 1, 'status': 'rejected', 'evidence': {'text': 'Invented Ltd', 'start': None, 'end': None},
        'validation': {'evidence_matches_source': False}})
    payload = ExtractionRun.load(write_run(tmp_path, [source])).payload('d1', TEXT, chunks())
    assert payload['extraction_candidates'][-1]['evidence']['chunk_ids'] == []
    assert len(payload['attributes']['values']) == 1


def test_manifest_hash_and_profile_must_match(tmp_path):
    path = write_run(tmp_path)
    path.write_text(path.read_text(encoding='utf-8') + '\n', encoding='utf-8', newline='')
    with pytest.raises(ValueError, match='output_sha256'):
        ExtractionRun.load(path)
    source = row()
    source['labels_pack'] = 'tf1-v2'
    with pytest.raises(ValueError, match='labels_pack differs'):
        ExtractionRun.load(write_run(tmp_path, [source]))


def test_duplicate_findings_cannot_overwrite_confirmed_values(tmp_path):
    source = row()
    source['candidates'].append(deepcopy(source['candidates'][1]))
    run = ExtractionRun.load(write_run(tmp_path, [source]))
    with pytest.raises(ValueError, match='duplicate candidate identity'):
        run.payload('d1', TEXT, chunks())


def test_postprocessing_manifest_resolves_downloaded_input_and_preserves_provenance(tmp_path):
    original = write_run(tmp_path)
    target = tmp_path / 'postprocessed' / 'candidates.jsonl'
    target.parent.mkdir()
    target.write_text(original.read_text(encoding='utf-8'), encoding='utf-8', newline='')
    target.with_suffix('.manifest.json').write_text(json.dumps({'input': '/vm/run/candidates.jsonl',
        'input_sha256': text_hash(original.read_text(encoding='utf-8')), 'output_sha256': text_hash(target.read_text(encoding='utf-8')), 'rules': ['role-context-v1']}), encoding='utf-8', newline='')
    # Different content avoids the output satisfying its own input hash.
    target.write_text(target.read_text(encoding='utf-8') + '\n', encoding='utf-8', newline='')
    manifest = json.loads(target.with_suffix('.manifest.json').read_text(encoding='utf-8'))
    manifest['output_sha256'] = text_hash(target.read_text(encoding='utf-8'))
    target.with_suffix('.manifest.json').write_text(json.dumps(manifest), encoding='utf-8', newline='')
    run = ExtractionRun.load(target)
    assert run.provenance['model'] == 'test-model'
    assert len(run.provenance['manifests']) == 2


def test_corpus_validation_accepts_subset_but_rejects_missing_extraction_documents(tmp_path):
    run = ExtractionRun.load(write_run(tmp_path))
    docs = [Document('other', 'Unrelated'), Document('d1', TEXT)]
    assert list(run.validate_corpus(docs)) == docs
    with pytest.raises(ValueError, match='missing from the corpus'):
        list(run.validate_corpus(docs[:1]))


def test_separate_cli_needs_neither_config_nor_ollama(tmp_path, monkeypatch, capsys):
    import wipro.cli as cli
    path = write_run(tmp_path)
    monkeypatch.setenv('DATABASE_URL', 'unit-test')
    monkeypatch.setattr(cli.Config, 'load', lambda *args: pytest.fail('No embedding config needed'))
    monkeypatch.setattr(cli, 'OllamaEmbedder', lambda *args: pytest.fail('No Ollama calls allowed'))
    class FakeStore:
        def __init__(self, dsn):
            assert dsn == 'unit-test'
        def import_extractions(self, run, **options):
            assert options == {'replace': False, 'dry_run': True}
            return {'updated': 1, 'unchanged': 0, **options}
        def close(self):
            pass
    monkeypatch.setattr(cli, 'Store', FakeStore)
    monkeypatch.setattr(sys, 'argv', ['wipro', 'import-extractions', str(path), '--dry-run'])
    cli.main()
    assert json.loads(capsys.readouterr().out)['updated'] == 1


class FakeEmbedder:
    def embed_batch(self, texts, **kwargs):
        return [Embedding([1, 0, 0], 5, text_hash(text)) for text in texts]


@pytest.fixture
def db():
    dsn = os.environ.get('WIPRO_TEST_DATABASE_URL')
    if not dsn:
        pytest.skip('Set WIPRO_TEST_DATABASE_URL to a disposable database.')
    store = Store(dsn)
    schema = 'test_jsonb_' + uuid.uuid4().hex
    store.conn.execute(f'CREATE SCHEMA "{schema}"')
    store.conn.execute(f'SET search_path TO "{schema}", public')
    manifest = {'dimension': 3, 'model': 'fake', 'model_digest': 'test', 'chunking': {'version': 'test'}}
    try:
        store.initialize(Path('database/schema.sql'), manifest)
        store.begin_corpus(manifest, 'unit-corpus')
        yield store, manifest
    finally:
        store.conn.execute('SET search_path TO public')
        store.conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        store.close()


@pytest.mark.integration
def test_combined_import_is_atomic_idempotent_and_does_not_reembed(db, tmp_path):
    store, manifest = db
    run = ExtractionRun.load(write_run(tmp_path))
    doc = Document('d1', TEXT)
    assert store.ingest(doc, manifest, FakeEmbedder(), extractions=run) == 'inserted'
    stored = store.conn.execute('SELECT * FROM documents WHERE doc_id=%s', ('d1',)).fetchone()
    assert len(stored['extraction_candidates']) == 3
    assert len(stored['attributes']['values']) == 1
    before = store.conn.execute('SELECT * FROM chunks ORDER BY chunk_id').fetchall()
    class NoEmbeddings:
        def embed_batch(self, *args, **kwargs):
            pytest.fail('Existing embeddings must not be recomputed')
    assert store.ingest(doc, manifest, NoEmbeddings(), extractions=run) == 'unchanged'
    assert store.import_extractions(run)['unchanged'] == 1
    assert store.conn.execute('SELECT * FROM chunks ORDER BY chunk_id').fetchall() == before
    assert store.conn.execute('SELECT * FROM documents WHERE doc_id=%s', ('d1',)).fetchone() == stored


@pytest.mark.integration
def test_existing_documents_can_receive_jsonb_with_dry_run_and_explicit_replace(db, tmp_path):
    store, manifest = db
    store.ingest(Document('d1', TEXT), manifest, FakeEmbedder())
    run = ExtractionRun.load(write_run(tmp_path))
    assert store.import_extractions(run, dry_run=True)['updated'] == 1
    assert store.conn.execute('SELECT attributes FROM documents').fetchone()['attributes'] == {}
    assert store.import_extractions(run)['updated'] == 1
    replacement = ExtractionRun.load(write_run(tmp_path / 'new-model', revision='revision-b'))
    with pytest.raises(ValueError, match='already exist'):
        store.import_extractions(replacement)
    assert store.import_extractions(replacement, replace=True)['updated'] == 1
    assert store.conn.execute('SELECT attributes FROM documents').fetchone()['attributes']['provenance']['model_revision'] == 'revision-b'


@pytest.mark.integration
def test_later_missing_document_rolls_back_complete_separate_import(db, tmp_path):
    store, manifest = db
    store.ingest(Document('d1', TEXT), manifest, FakeEmbedder())
    run = ExtractionRun.load(write_run(tmp_path, [row('d1'), row('missing')]))
    with pytest.raises(ValueError, match='has not been imported'):
        store.import_extractions(run)
    assert store.conn.execute('SELECT attributes FROM documents').fetchone()['attributes'] == {}


@pytest.mark.integration
def test_jsonb_failure_rolls_back_new_document_and_embeddings(db, tmp_path, monkeypatch):
    store, manifest = db
    run = ExtractionRun.load(write_run(tmp_path))
    def fail(*args, **kwargs):
        raise ValueError('JSONB write failed')
    monkeypatch.setattr(store, '_apply_extraction', fail)
    with pytest.raises(ValueError, match='JSONB write failed'):
        store.ingest(Document('d1', TEXT), manifest, FakeEmbedder(), extractions=run)
    assert store.conn.execute('SELECT count(*) AS n FROM documents').fetchone()['n'] == 0
    assert store.conn.execute('SELECT count(*) AS n FROM chunks').fetchone()['n'] == 0


@pytest.mark.integration
def test_conflicting_jsonb_is_detected_before_embedding_new_group(db, tmp_path):
    store, manifest = db
    doc = Document('d1', TEXT)
    original = ExtractionRun.load(write_run(tmp_path))
    store.ingest(doc, manifest, FakeEmbedder(), extractions=original)
    replacement = ExtractionRun.load(write_run(tmp_path / 'replacement', [row('d1'), row('new')], revision='revision-b'))
    class NoEmbeddings:
        def embed_batch(self, *args, **kwargs):
            pytest.fail('A conflicting group must fail before requesting embeddings')
    with pytest.raises(ValueError, match='already exist'):
        list(store.ingest_many([Document('new', TEXT), doc], manifest, NoEmbeddings(), extractions=replacement))
    assert store.conn.execute('SELECT count(*) AS n FROM documents').fetchone()['n'] == 1
    assert store.conn.execute('SELECT attributes FROM documents').fetchone()['attributes']['provenance']['model_revision'] == 'revision-a'


def test_literal_backslash_u0000_in_source_text_is_not_a_nul(tmp_path):
    text = TEXT + '\nlog: payload ended with \\u0000 marker'
    line = text.splitlines()[-1]
    source = row(text=text)
    source['candidates'][0]['validation']['context_evidence'] = {
        'text': line, 'start': text.index(line), 'end': len(text)}
    run = ExtractionRun.load(write_run(tmp_path, [source]))
    assert '\\u0000' in json.dumps(run.rows['d1']['candidates'][0], ensure_ascii=False)
    real = row(text=text)
    real['candidates'][0]['raw_value'] = 'a\x00b'
    with pytest.raises(ValueError, match='NUL'):
        ExtractionRun.load(write_run(tmp_path / 'real', [real]))
