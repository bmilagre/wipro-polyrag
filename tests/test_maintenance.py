"""Laufende Pflege (database/maintenance.sql, docs/pflege.md) gegen eine Wegwerf-Datenbank ohne pg_cron."""
import json
import os
from pathlib import Path
import uuid

import psycopg
import pytest


def _script(path: str) -> str:
    """SQL-Datei ohne psql-Metabefehle, als ein Aufruf ausführbar (Funktionskörper enthalten ';')."""
    return '\n'.join(line for line in Path(path).read_text(encoding='utf-8').splitlines()
                     if not line.lstrip().startswith('\\'))


@pytest.fixture
def db():
    dsn = os.environ.get('WIPRO_TEST_DATABASE_URL')
    if not dsn:
        pytest.skip('Set WIPRO_TEST_DATABASE_URL to a disposable database.')
    from wipro.store import Store
    name = 'test_' + uuid.uuid4().hex
    store = Store(dsn)
    store.conn.execute(f'CREATE SCHEMA "{name}"')
    store.conn.execute(f'SET search_path TO "{name}", public')
    manifest = {'dimension': 2, 'model': 'fake', 'model_digest': 'test', 'chunking': {'version': 'test'}}
    store.initialize(Path('database/schema.sql'), manifest)
    store.conn.execute(_script('database/maintenance.sql'))
    try:
        yield store, name
    finally:
        store.conn.execute('SET search_path TO public')
        store.conn.execute(f'DROP SCHEMA "{name}" CASCADE')
        store.close()


def _chunks(store, count: int):
    from wipro.config import text_hash
    for i in range(count):
        doc_id, text = f'd{i}', f'text of d{i}'
        store.conn.execute(
            'INSERT INTO documents (doc_id, logical_doc_id, original_text, original_text_sha256) '
            'VALUES (%s,%s,%s,%s)', (doc_id, doc_id, text, text_hash(text)))
        store.conn.execute(
            'INSERT INTO chunks (chunk_id, doc_id, chunk_index, chunk_text, char_start, char_end, token_start, '
            'token_end, chunk_token_count, chunking_config_id, model_token_count, embedding_model, '
            'embedding_config_id, embedding_input_sha256, embedding) '
            "VALUES (%s,%s,0,%s,0,%s,0,3,3,'test',3,'fake','test',%s,%s::vector)",
            (doc_id + '-0', doc_id, text, len(text), text_hash(text), json.dumps([1.0, i + 1.0])))


def _run(store, trigger='manual'):
    store.conn.execute('CALL wipro_maintain(%s)', (trigger,))
    run = store.conn.execute('SELECT run_id FROM wipro_maintenance_log ORDER BY id DESC LIMIT 1').fetchone()['run_id']
    return store.conn.execute('SELECT action, target, details FROM wipro_maintenance_log WHERE run_id = %s '
                              'ORDER BY id', (run,)).fetchall()


def _actions(rows, action):
    return [r for r in rows if r['action'] == action]


def test_script_is_repeatable_and_logs_metrics_per_run(db):
    store, _ = db
    store.conn.execute(_script('database/maintenance.sql'))              # second application
    rows = _run(store)
    metrics = _actions(rows, 'metrics')
    assert len(metrics) == 1 and {'chunks', 'documents'} <= set(metrics[0]['details']['tables'])
    assert {'heap_bytes', 'toast_bytes', 'dead_rows', 'last_analyze'} <= set(
        metrics[0]['details']['tables']['chunks'])


def test_ivfflat_rebuild_is_due_after_growth_but_hnsw_is_not(db):
    store, _ = db
    _chunks(store, 10)
    store.conn.execute('CREATE INDEX chunks_embedding_ivfflat ON chunks USING ivfflat (embedding vector_cosine_ops) '
                       'WITH (lists = 1)')
    rows = _run(store)
    assert [r['details']['rows'] for r in _actions(rows, 'ann_registered')] == [10]
    assert not _actions(_run(store), 'rebuild_due')

    store.conn.execute("UPDATE wipro_index_state SET rows_at_build = 8")  # 25 % growth since the build
    due = _actions(_run(store), 'rebuild_due')
    assert len(due) == 1 and due[0]['details']['command'] == 'REINDEX INDEX CONCURRENTLY chunks_embedding_ivfflat'
    assert due[0]['details']['growth'] == 0.25

    store.conn.execute('DROP INDEX chunks_embedding_ivfflat')
    store.conn.execute('CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops)')
    rows = _run(store)
    assert store.conn.execute('SELECT index_name FROM wipro_index_state').fetchall() == [
        {'index_name': 'chunks_embedding_hnsw'}]                          # dropped index forgotten
    store.conn.execute("UPDATE wipro_index_state SET rows_at_build = 2")
    assert not _actions(_run(store), 'rebuild_due')                       # HNSW is maintained incrementally


def test_chunk_columns_outside_storage_plain_are_reported(db):
    store, _ = db
    warnings = {r['target'] for r in _actions(_run(store), 'warning')}
    assert {'chunks.doc_id', 'chunks.chunk_id'} <= warnings and 'chunks.chunk_text' not in warnings
    sql = '\n'.join(line for line in _script('database/performance.sql').splitlines()
                    if not line.lstrip().startswith('--'))
    store.conn.execute(next(s for s in sql.split(';') if 'ALTER TABLE chunks' in s))
    assert not _actions(_run(store), 'warning')


def test_analyze_after_many_changes_and_import_trigger(db):
    store, _ = db
    _run(store)                                                           # first run analyzes everything new
    _chunks(store, 60)
    store.conn.execute('SELECT pg_stat_force_next_flush()')
    rows = _run(store, 'import')
    assert {'documents', 'chunks'} <= {r['target'].split('.')[-1] for r in _actions(rows, 'analyze')}
    assert store.conn.execute("SELECT DISTINCT trigger FROM wipro_maintenance_log WHERE action = 'analyze' "
                              "AND trigger = 'import'").fetchone()


def test_concurrent_run_is_skipped(db):
    store, schema = db
    other = psycopg.connect(os.environ['WIPRO_TEST_DATABASE_URL'], autocommit=True)
    try:
        other.execute("SELECT pg_advisory_lock(hashtext('wipro_maintain'))")
        assert [r['action'] for r in _run(store)] == ['skipped']
    finally:
        other.close()
    assert 'metrics' in {r['action'] for r in _run(store)}


def test_store_maintain_reports_the_run_and_is_a_noop_without_the_procedure(db):
    store, _ = db
    _chunks(store, 3)
    result = store.maintain('import')
    assert result['seconds'] >= 0 and 'warning' in result['actions']   # chunks columns not yet inline
    assert store.conn.execute("SELECT count(*) AS n FROM wipro_maintenance_log WHERE trigger = 'import' "
                              "AND action = 'metrics'").fetchone()['n'] == 1
    store.conn.execute('DROP PROCEDURE wipro_maintain(text, numeric, numeric)')
    assert store.maintain('import') is None


def test_import_commands_attach_maintenance_only_after_a_real_run():
    from wipro.cli import with_maintenance

    class FakeStore:
        def __init__(self, result):
            self.result, self.calls = result, []

        def maintain(self, trigger):
            self.calls.append(trigger)
            return self.result

    store = FakeStore({'seconds': 0.1, 'actions': {'analyze': 2}})
    assert with_maintenance(store, {'inserted': 1}) == {'inserted': 1,
                                                       'maintenance': {'seconds': 0.1, 'actions': {'analyze': 2}}}
    assert with_maintenance(store, {'inserted': 1}, dry_run=True) == {'inserted': 1}
    assert store.calls == ['import']
    assert with_maintenance(FakeStore(None), {'inserted': 1}) == {'inserted': 1}   # not installed
