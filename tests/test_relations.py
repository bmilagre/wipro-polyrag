from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import uuid

import httpx
import pytest

from wipro.config import digest, text_hash
from wipro.corpus import Document
from wipro.embedding import Embedding
from wipro.graph_store import GraphStore, MANAGER
from wipro.relation_extraction import SlmRelationExtractor, bind_relation, extract_to_file
from wipro.relation_resolution import RelationRun, Resolver
from wipro.relation_schema import (RELATION_TYPES, RULE_VERSION, RESPONSE_VERSION, check_relation,
                                  response_schema, response_schema_sha256, schema_sha256, valid_item)
from wipro.store import Store


QUOTES = {
    'DESCRIBES': 'AGREEMENT C-17',
    'HAS_PARTY': 'Contract C-17\nCustomer: Acme Ltd',
    'REFERENCES': 'This document refers to D-old.',
    'AMENDS': 'This document amends the capacity terms of D-old.',
    'SUPERSEDES': 'This document replaces the capacity terms of D-old.',
    'MENTIONS': 'Contact Acme Ltd for details.',
    'HAS_PRODUCT': 'Contract C-17 includes Hosted API.',
    'APPLIES_TO': 'This document applies to Pool ZRH-01 for capacity terms.',
}
TEXT = '\n'.join(QUOTES.values()) + '\nThis document refers to missing.\n'


def endpoint(kind, text='', current=False):
    return {'kind': kind, 'text': text, 'current_document': current}


def item(relation):
    source = endpoint('Document', current=True)
    target = {
        'DESCRIBES': endpoint('Contract', 'C-17'), 'HAS_PARTY': endpoint('Organization', 'Acme Ltd'),
        'REFERENCES': endpoint('Document', 'D-old'), 'AMENDS': endpoint('Document', 'D-old'),
        'SUPERSEDES': endpoint('Document', 'D-old'), 'MENTIONS': endpoint('Organization', 'Acme Ltd'),
        'HAS_PRODUCT': endpoint('Product', 'Hosted API'), 'APPLIES_TO': endpoint('Pool', 'ZRH-01'),
    }[relation]
    if relation in ('HAS_PARTY', 'HAS_PRODUCT'):
        source = endpoint('Contract', 'C-17')
    return {'type': relation, 'source': source, 'target': target, 'evidence': QUOTES[relation],
            'role': 'customer' if relation == 'HAS_PARTY' else '',
            'scope': 'capacity terms' if relation in ('AMENDS', 'SUPERSEDES', 'APPLIES_TO') else '',
            'conditions': '', 'valid_from': '', 'valid_to': ''}


def relation_row(items=None, doc_id='D-new', text=TEXT):
    items = [item(kind) for kind in RELATION_TYPES] if items is None else items
    return {'schema_version': 'relation-candidates-v1', 'doc_id': doc_id,
            'text_sha256': text_hash(text), 'complete': True, 'windows_expected': 1,
            'windows_completed': 1, 'candidates': [bind_relation(text, 0, text, value) for value in items]}


def write_run(folder, rows=None, complete=True):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'relations.jsonl'
    rows = [relation_row()] if rows is None else rows
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    manifest = {'schema_version': 'relation-run-v1', 'method': 'slm', 'model': 'test-model',
                'model_digest': 'test-revision', 'complete': complete, 'documents': len(rows),
                'word_window': 384, 'word_overlap': 64,
                'relation_schema_sha256': schema_sha256(), 'rule_version': RULE_VERSION,
                'relation_types': list(RELATION_TYPES), 'output_sha256': text_hash(path.read_text())}
    path.with_suffix('.manifest.json').write_text(json.dumps(manifest))
    return RelationRun.load(path)


def mock_client(content, done_reason='stop'):
    calls = []
    def handler(request):
        if request.url.path == '/api/tags':
            return httpx.Response(200, json={'models': [{'name': 'test-model', 'digest': 'test-revision'}]})
        calls.append(json.loads(request.content))
        value = content if isinstance(content, str) else json.dumps(content)
        return httpx.Response(200, json={'message': {'content': value}, 'done_reason': done_reason})
    return httpx.Client(base_url='http://test', transport=httpx.MockTransport(handler)), calls


def test_all_eight_types_have_explicit_source_evidence_and_allowed_directions():
    assert len(RELATION_TYPES) == 8
    row = relation_row()
    for candidate in row['candidates']:
        assert check_relation(TEXT, candidate) == [], (candidate['type'], candidate['validation'])


def test_contract_party_quote_retains_the_explicit_header_and_original_model_anchor():
    text = 'AGREEMENT\nContract no.: C-17\nVersion 1.0\nSupplier: Acme Ltd'
    raw = item('HAS_PARTY')
    raw.update(role='supplier', evidence='Supplier: Acme Ltd')
    candidate = bind_relation(text, 0, text, raw)
    assert check_relation(text, candidate) == []
    assert candidate['model_evidence']['text'] == raw['evidence']
    assert candidate['evidence']['text'] == text[text.index('Contract no.'):]
    assert candidate['source']['evidence']['text'] == 'C-17'
    assert candidate['target']['evidence']['start'] == text.index('Acme Ltd')
    assert candidate['evidence_binding']['reason'] == 'explicit_contract_header'
    assert 'model_evidence' not in raw


@pytest.mark.parametrize('prefix', ['See Contract C-17 for details.', 'Other contract C-17',
                                  'Previously mentioned C-17', 'We discussed Agreement C-17'])
def test_unrelated_prose_cannot_become_contract_context(prefix):
    text = prefix + '\nSupplier: Acme Ltd'
    raw = item('HAS_PARTY'); raw.update(role='supplier', evidence='Supplier: Acme Ltd')
    candidate = bind_relation(text, 0, text, raw)
    assert 'evidence_binding' not in candidate
    assert check_relation(text, candidate)


def test_contract_context_never_comes_from_outside_the_input_window():
    text = 'Contract C-17\n' + 'other text ' * 500 + '\nSupplier: Acme Ltd'
    start = text.index('Supplier:')
    raw = item('HAS_PARTY'); raw.update(role='supplier', evidence='Supplier: Acme Ltd')
    candidate = bind_relation(text, start, text[start:], raw)
    assert 'evidence_binding' not in candidate
    assert candidate['source']['evidence'] is None
    assert check_relation(text, candidate)


def test_expanding_contract_context_does_not_move_the_party_mention_to_an_unrelated_contact():
    text = 'Contract no.: C-17\nContact: Acme Ltd\nSupplier: Acme Ltd'
    raw = item('HAS_PARTY'); raw.update(role='supplier', evidence='Supplier: Acme Ltd')
    candidate = bind_relation(text, 0, text, raw)
    assert candidate['target']['evidence']['start'] == text.rindex('Acme Ltd')
    assert check_relation(text, candidate) == []


def test_ambiguous_contract_headers_still_require_disambiguation():
    text = 'Contract C-17\nContract C-18\nCustomer: Acme Ltd'
    raw = item('HAS_PARTY'); raw['evidence'] = 'Customer: Acme Ltd'
    candidate = bind_relation(text, 0, text, raw)
    resolver = Resolver([{'doc_id': 'd', 'title': None}], 'corpus')
    document = {'doc_id': 'd', 'original_text': text, 'original_text_sha256': text_hash(text)}
    payload, edges = resolver.resolve(relation_row([raw], 'd', text), document,
        [{'chunk_id': 'c', 'char_start': 0, 'char_end': len(text)}], {'run_id': 'test'})
    assert not edges
    assert any('Several contracts' in issue for issue in payload['candidates'][0]['validation']['issues'])


@pytest.mark.parametrize('after_text,role', [
    # Parenthetical with qualifiers
    (' (the "Customer")', 'customer'),
    (" (hereinafter \"Supplier\")", 'supplier'),
    (" (hereinafter the \"Customer\")", 'customer'),
    (" (der \"Kunde\")", 'customer'),
    # referred to [herein] as [the] ["]role["]
    (' hereinafter referred to as the Customer', 'customer'),
    (' referred to as the Supplier', 'supplier'),
    (' referred to herein as "Customer"', 'customer'),
    (' referred to herein as the "Supplier"', 'supplier'),
])
def test_has_party_explicit_role_cues_are_confirmed(after_text, role):
    """Parenthetical and referred-to-as phrasings must be accepted as explicit role evidence."""
    name = 'Acme Ltd'
    evidence = f'Contract no.: C-17\n{name}{after_text}'
    text = evidence
    raw = item('HAS_PARTY')
    raw.update(role=role, evidence=evidence)
    raw['target']['text'] = name
    candidate = bind_relation(text, 0, text, raw)
    assert check_relation(text, candidate) == [], (after_text, role, candidate.get('validation'))


@pytest.mark.parametrize('after_text,role', [
    # Role word appears in unanchored prose — must still fail
    (' and the customer services team', 'customer'),
    (' acting as customer representative', 'customer'),
])
def test_has_party_unanchored_role_words_are_still_rejected(after_text, role):
    """Role word in unrelated prose must not satisfy the role-cue check."""
    name = 'Acme Ltd'
    evidence = f'Contract no.: C-17\n{name}{after_text}'
    text = evidence
    raw = item('HAS_PARTY')
    raw.update(role=role, evidence=evidence)
    raw['target']['text'] = name
    candidate = bind_relation(text, 0, text, raw)
    assert check_relation(text, candidate), (after_text, role)



@pytest.mark.parametrize('mutation', ['co-occurrence', 'negation', 'role', 'direction', 'scope', 'invented-evidence'])
def test_unsupported_claims_are_not_confirmable(mutation):
    raw = item('HAS_PRODUCT')
    text = TEXT
    if mutation == 'co-occurrence':
        text = raw['evidence'] = 'Contract C-17 mentions Hosted API.'
    elif mutation == 'negation':
        text = raw['evidence'] = 'Contract C-17 does not include Hosted API.'
    elif mutation == 'role':
        raw = item('HAS_PARTY'); raw['role'] = 'supplier'
    elif mutation == 'direction':
        raw['source'], raw['target'] = raw['target'], raw['source']
    elif mutation == 'scope':
        raw = item('AMENDS'); raw['scope'] = ''
    else:
        raw['evidence'] = 'Not in the document'
    candidate = bind_relation(text, 0, text, raw)
    assert check_relation(text, candidate)


def test_slm_uses_a_separate_relation_schema_and_deduplicates_candidates():
    raw = item('MENTIONS')
    client, calls = mock_client({'relations': [raw, raw]})
    row, _ = SlmRelationExtractor(client, 'test-model').extract(Document('D-new', TEXT))
    assert row['complete'] and len(row['candidates']) == 1
    branches = calls[0]['format']['properties']['relations']['items']['anyOf']
    assert [branch['properties']['type']['enum'][0] for branch in branches] == list(RELATION_TYPES)
    assert calls[0]['think'] is False


def test_decoding_schema_enforces_directions_and_current_document_identity():
    for branch in response_schema()['properties']['relations']['items']['anyOf']:
        fields = branch['properties']
        relation = fields['type']['enum'][0]
        assert valid_item(item(relation))
        for side in ('source', 'target'):
            endpoint_schema = fields[side]['properties']
            value = item(relation)[side]
            assert value['kind'] in endpoint_schema['kind']['enum']
            assert endpoint_schema['current_document']['enum'] == [value['current_document']]
            if value['current_document']:
                assert endpoint_schema['kind']['enum'] == ['Document']
                assert endpoint_schema['text']['enum'] == ['']
            else:
                assert endpoint_schema['text']['minLength'] == 1
        assert fields['role']['enum'] == (['customer', 'supplier'] if relation == 'HAS_PARTY' else [''])


@pytest.mark.parametrize('change', ['named-current-document', 'current-contract', 'wrong-source-kind',
                                  'wrong-target-kind', 'current-target', 'empty-target', 'unknown-field'])
def test_inconsistent_model_endpoints_block_a_complete_run(tmp_path, change):
    raw = item('MENTIONS')
    if change == 'named-current-document':
        raw['source']['text'] = 'D-new'
    elif change == 'current-contract':
        raw = item('HAS_PARTY'); raw['source']['current_document'] = True
    elif change == 'wrong-source-kind':
        raw['source']['kind'] = 'Contract'
    elif change == 'wrong-target-kind':
        raw['target']['kind'] = 'Document'
    elif change == 'current-target':
        raw['target']['current_document'] = True
    elif change == 'empty-target':
        raw['target']['text'] = ''
    else:
        raw['target']['appears_in_document'] = True
    assert not valid_item(raw)
    client, _ = mock_client({'relations': [raw]})
    row, _ = SlmRelationExtractor(client, 'test-model').extract(Document('D-new', TEXT))
    assert not row['complete'] and row['windows_completed'] == 0
    assert row['candidates'] == []


@pytest.mark.parametrize('content,reason', [('not JSON', 'stop'), ({'relations': []}, 'length'), ({}, 'stop')])
def test_failed_or_truncated_model_output_blocks_graph_loading(tmp_path, content, reason):
    client, _ = mock_client(content, reason)
    corpus = tmp_path / 'corpus.jsonl'
    corpus.write_text(json.dumps({'doc_id': 'D-new', 'text': TEXT}) + '\n')
    output = tmp_path / 'run/relations.jsonl'
    with pytest.raises(ValueError, match='incomplete'):
        extract_to_file(corpus, output, model='test-model', client=client)
    with pytest.raises(ValueError, match='Incomplete'):
        RelationRun.load(output)


def test_complete_empty_run_is_distinct_from_a_failed_run(tmp_path):
    client, _ = mock_client({'relations': []})
    corpus = tmp_path / 'corpus.jsonl'
    corpus.write_text(json.dumps({'doc_id': 'D-new', 'text': TEXT}) + '\n')
    output = tmp_path / 'run/relations.jsonl'
    assert extract_to_file(corpus, output, model='test-model', client=client)['complete']
    assert RelationRun.load(output).rows['D-new']['candidates'] == []
    manifest_path = output.with_suffix('.manifest.json')
    manifest = json.loads(manifest_path.read_text())
    assert manifest['response_schema_version'] == RESPONSE_VERSION
    assert manifest['response_schema_sha256'] == response_schema_sha256()
    manifest['response_schema_sha256'] = 'different-decoding-contract'
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='response schema differs'):
        RelationRun.load(output)


def test_exact_document_resolution_rejects_ambiguous_aliases_and_scopes_short_names():
    resolver = Resolver([{'doc_id': 'one', 'title': 'Same title'}, {'doc_id': 'two', 'title': 'Same title'}], 'corpus')
    node, reason = resolver.endpoint(endpoint('Document', 'Same title'), 'one')
    assert node is None and 'ambiguous' in reason
    first, _ = resolver.endpoint(endpoint('Organization', 'Acme'), 'one')
    second, _ = resolver.endpoint(endpoint('Organization', 'Acme'), 'two')
    assert first['entity_id'] != second['entity_id']
    first, _ = resolver.endpoint(endpoint('Organization', 'Acme Ltd'), 'one')
    second, _ = resolver.endpoint(endpoint('Organization', 'ACME LTD'), 'two')
    assert first['entity_id'] == second['entity_id']


def test_dates_conditions_and_partial_scope_stay_attached_to_the_relation():
    text = ('This clause applies only to Pool P-1 for capacity terms if the load exceeds 80%, '
            'effective from 1 July 2026 until 31 July 2026.')
    raw = item('APPLIES_TO')
    raw.update(evidence=text, conditions='if the load exceeds 80%', valid_from='1 July 2026', valid_to='31 July 2026')
    raw['target']['text'] = 'P-1'
    candidate = bind_relation(text, 0, text, raw)
    assert check_relation(text, candidate) == []
    resolver = Resolver([{'doc_id': 'd', 'title': None}], 'corpus')
    document = {'doc_id': 'd', 'original_text': text, 'original_text_sha256': text_hash(text)}
    payload, edges = resolver.resolve(relation_row([raw], 'd', text), document,
        [{'chunk_id': 'c', 'char_start': 0, 'char_end': len(text)}], {'run_id': 'test'})
    assert payload['can_replace'] and edges[0]['scope'] == 'capacity terms'
    assert edges[0]['conditions'] == 'if the load exceeds 80%'
    assert edges[0]['valid_from'] == '1 July 2026'


def test_sync_cli_does_not_load_embedding_config(tmp_path, monkeypatch, capsys):
    import wipro.cli as cli
    run = write_run(tmp_path)
    monkeypatch.setenv('DATABASE_URL', 'test')
    monkeypatch.setattr(cli.Config, 'load', lambda *args: pytest.fail('No embedding configuration needed'))
    class Connection:
        def close(self): pass
    class FakeStore:
        conn = Connection()
        def __init__(self, dsn): pass
        def close(self): pass
    monkeypatch.setattr(cli, 'Store', FakeStore)
    monkeypatch.setattr(GraphStore, 'sync', lambda self, source, **kwargs: {'dry_run': kwargs['dry_run'], 'documents': len(source.rows)})
    monkeypatch.setattr(sys, 'argv', ['wipro', 'sync-graph', str(tmp_path / 'relations.jsonl'), '--dry-run'])
    cli.main()
    assert json.loads(capsys.readouterr().out)['documents'] == len(run.rows)


class Embedder:
    def embed_batch(self, texts, **kwargs):
        return [Embedding([1, 0, 0], 5, text_hash(text)) for text in texts]


@pytest.fixture
def graph_db():
    dsn = os.environ.get('WIPRO_TEST_DATABASE_URL')
    if not dsn:
        pytest.skip('Set WIPRO_TEST_DATABASE_URL to a disposable database with AGE.')
    store = Store(dsn)
    name = 'test_graph_' + uuid.uuid4().hex[:12]
    graph_name = 'graph_' + uuid.uuid4().hex[:12]
    store.conn.execute(f'CREATE SCHEMA "{name}"')
    store.conn.execute(f'SET search_path TO "{name}", public')
    manifest = {'dimension': 3, 'model': 'fake', 'model_digest': 'test', 'chunking': {'version': 'test'}}
    graph = GraphStore(store.conn, graph_name)
    try:
        store.initialize(Path('database/schema.sql'), manifest)
        store.begin_corpus(manifest, 'test-corpus')
        for doc in [Document('D-new', TEXT), Document('D-old', 'Old agreement', title='Original agreement'),
                    Document('D-other', QUOTES['MENTIONS'])]:
            store.ingest(doc, manifest, Embedder())
        store.finish_corpus()
        graph.initialize()
        yield store, graph
    finally:
        store.conn.execute("LOAD 'age'")
        store.conn.execute('SELECT ag_catalog.drop_graph(%s, true) WHERE EXISTS (SELECT 1 FROM ag_catalog.ag_graph WHERE name=%s)', (graph_name, graph_name))
        store.conn.execute('SET search_path TO public')
        store.conn.execute(f'DROP SCHEMA "{name}" CASCADE')
        store.close()


def read_edges(graph):
    try:
        with graph.conn.transaction():
            graph._setup()
            return graph._cypher('MATCH ()-[r]->() RETURN {edge_id: r.edge_id, owner: r.owner_doc_id, manager: r.managed_by, type: type(r), payload: r.payload_json}', {})
    finally:
        graph._cleanup()


@pytest.mark.integration
def test_age_all_types_are_idempotent_and_dry_run_changes_nothing(graph_db, tmp_path):
    store, graph = graph_db
    run = write_run(tmp_path)
    chunks = store.conn.execute('SELECT * FROM chunks ORDER BY chunk_id').fetchall()
    assert graph.sync(run, dry_run=True)['edges_inserted'] == 8
    assert read_edges(graph) == []
    assert store.conn.execute("SELECT relation_candidates FROM documents WHERE doc_id='D-new'").fetchone()['relation_candidates'] == {}
    assert graph.sync(run)['edges_inserted'] == 8
    edges = read_edges(graph)
    assert {edge['type'] for edge in edges} == set(RELATION_TYPES)
    document = store.conn.execute("SELECT * FROM documents WHERE doc_id='D-new'").fetchone()
    assert all(c['status'] == 'confirmed' for c in document['relation_candidates']['candidates'])
    report = graph.sync(run)
    assert report['edges_unchanged'] == 8 and report['edges_deleted'] == report['jsonb_updated'] == 0
    assert store.conn.execute('SELECT * FROM chunks ORDER BY chunk_id').fetchall() == chunks
    assert store.conn.execute("SELECT * FROM documents WHERE doc_id='D-new'").fetchone() == document


@pytest.mark.integration
def test_pending_resolution_preserves_previous_confirmed_edges(graph_db, tmp_path):
    store, graph = graph_db
    graph.sync(write_run(tmp_path / 'original'))
    raw = item('REFERENCES')
    raw['target']['text'] = 'missing'
    raw['evidence'] = 'This document refers to missing.'
    report = graph.sync(write_run(tmp_path / 'pending', [relation_row([raw])]))
    assert report['unresolved_candidates'] == 1
    assert report['edges_retained_due_to_pending'] == 8 and report['edges_deleted'] == 0
    assert len(read_edges(graph)) == 8


@pytest.mark.integration
def test_successful_empty_run_only_removes_its_own_source_edges(graph_db, tmp_path):
    store, graph = graph_db
    graph.sync(write_run(tmp_path / 'original'))
    graph.sync(write_run(tmp_path / 'other', [relation_row([item('MENTIONS')], doc_id='D-other', text=QUOTES['MENTIONS'])]))
    report = graph.sync(write_run(tmp_path / 'empty', [relation_row([])]))
    assert report['edges_deleted'] == 8
    remaining = read_edges(graph)
    assert len(remaining) == 1 and remaining[0]['owner'] == 'D-other'


@pytest.mark.integration
def test_graph_and_jsonb_rollback_together_after_a_write_failure(graph_db, tmp_path, monkeypatch):
    store, graph = graph_db
    graph.sync(write_run(tmp_path / 'original'))
    before = read_edges(graph)
    jsonb = store.conn.execute("SELECT relation_candidates FROM documents WHERE doc_id='D-new'").fetchone()['relation_candidates']
    original = graph._edge
    def fail(edge):
        original(edge)
        raise ValueError('simulated failure')
    monkeypatch.setattr(graph, '_edge', fail)
    # Same proof, changed namespace creates new business IDs and removes obsolete edges.
    with pytest.raises(ValueError, match='simulated failure'):
        graph.sync(write_run(tmp_path / 'changed'), namespace='different')
    assert sorted(read_edges(graph), key=lambda row: row['edge_id']) == sorted(before, key=lambda row: row['edge_id'])
    assert store.conn.execute("SELECT relation_candidates FROM documents WHERE doc_id='D-new'").fetchone()['relation_candidates'] == jsonb


@pytest.mark.integration
def test_copied_quotes_are_data_and_cannot_inject_cypher(graph_db, tmp_path):
    store, graph = graph_db
    name = "O'Riley '); MATCH (n) DETACH DELETE n; // Ltd"
    text = 'Contact ' + name + ' for details.'
    store.ingest(Document('injection', text), {'dimension': 3, 'model': 'fake', 'model_digest': 'test', 'chunking': {'version': 'test'}}, Embedder())
    raw = item('MENTIONS'); raw['target']['text'] = name; raw['evidence'] = text
    graph.sync(write_run(tmp_path, [relation_row([raw], doc_id='injection', text=text)]))
    edges = read_edges(graph)
    assert len(edges) == 1 and name in json.loads(edges[0]['payload'])['target_node']['name']


@pytest.mark.integration
def test_source_hash_or_missing_window_never_changes_existing_graph(graph_db, tmp_path):
    store, graph = graph_db
    graph.sync(write_run(tmp_path / 'original'))
    before = read_edges(graph)
    for change in ('hash', 'coverage'):
        bad = relation_row()
        if change == 'hash':
            bad['text_sha256'] = text_hash('wrong document')
        else:
            bad['windows_completed'] = 0
        with pytest.raises(ValueError):
            graph.sync(write_run(tmp_path / change, [bad]))
        assert sorted(read_edges(graph), key=lambda e: e['edge_id']) == sorted(before, key=lambda e: e['edge_id'])


@pytest.mark.integration
def test_external_edges_are_not_deleted(graph_db, tmp_path):
    store, graph = graph_db
    graph.sync(write_run(tmp_path / 'original'))
    try:
        with store.conn.transaction():
            graph._setup()
            graph._cypher('MATCH (s:Document {doc_id: $source}), (t:Document {doc_id: $target}) '
                          'CREATE (s)-[r:REFERENCES {edge_id: $id, owner_doc_id: $source, managed_by: $manager}]->(t) RETURN r.edge_id',
                          {'source': 'D-new', 'target': 'D-old', 'id': 'external', 'manager': 'another-importer'})
    finally:
        graph._cleanup()
    graph.sync(write_run(tmp_path / 'empty', [relation_row([])]))
    remaining = read_edges(graph)
    assert len(remaining) == 1 and remaining[0]['manager'] == 'another-importer'


@pytest.mark.integration
def test_multiple_evidence_spans_share_one_semantic_edge(graph_db, tmp_path):
    store, graph = graph_db
    first, second = item('MENTIONS'), item('MENTIONS')
    second['evidence'] = 'Customer: Acme Ltd'
    run = write_run(tmp_path, [relation_row([first, second])])
    assert graph.sync(run)['edges_inserted'] == 1
    payload = json.loads(read_edges(graph)[0]['payload'])
    assert len(payload['evidence']) == len(payload['candidate_ids']) == 2
    assert graph.sync(run)['edges_unchanged'] == 1


@pytest.mark.integration
def test_existing_database_can_be_migrated_without_reembedding(graph_db, tmp_path):
    store, graph = graph_db
    before = store.conn.execute('SELECT * FROM chunks ORDER BY chunk_id').fetchall()
    store.conn.execute('ALTER TABLE documents DROP COLUMN relation_candidates')
    with pytest.raises(ValueError, match='init-graph'):
        graph.sync(write_run(tmp_path), dry_run=True)
    graph.initialize()
    assert graph.sync(write_run(tmp_path / 'new'))['edges_inserted'] == 8
    assert store.conn.execute('SELECT * FROM chunks ORDER BY chunk_id').fetchall() == before
