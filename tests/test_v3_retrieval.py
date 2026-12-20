from datetime import date
import json
import os
from pathlib import Path
import uuid

import httpx
import pytest

from wipro.embedding import Embedding
from wipro.entity_resolution import Catalog, Entry, resolve_mentions
from wipro.query_interpretation import SlmInterpreter, check, mentions_date, parse_period
from wipro.v3_retrieval import V3Retriever, build_catalog

Q = "On 7 May 2026, which number of contracted racks applied to Redwood's Fjordhall colocation contract?"


def raw(**overrides):
    base = {'entities': [], 'customer': '', 'document_type': '', 'sought_fact': '', 'intent': 'unclear',
            'times': [], 'ambiguities': []}
    return {**base, **overrides}


# --- dates ---------------------------------------------------------------------------------------

@pytest.mark.parametrize('text,start,end,precision', [
    ('7 May 2026', date(2026, 5, 7), date(2026, 5, 8), 'day'),
    ('May 7, 2026', date(2026, 5, 7), date(2026, 5, 8), 'day'),
    ('2026-06-15', date(2026, 6, 15), date(2026, 6, 16), 'day'),
    ('the 1st of July 2025', date(2025, 7, 1), date(2025, 7, 2), 'day'),
    ('July 2025', date(2025, 7, 1), date(2025, 8, 1), 'month'),
    ('December 2025', date(2025, 12, 1), date(2026, 1, 1), 'month'),
    ('2026', date(2026, 1, 1), date(2027, 1, 1), 'year'),
])
def test_dates_keep_their_precision_as_half_open_periods(text, start, end, precision):
    period = parse_period(text)
    assert (period.start, period.end, period.precision) == (start, end, precision)


@pytest.mark.parametrize('text', ['1 July', 'next month', '31 February 2026', 'Q3 2026', 'currently'])
def test_incomplete_or_relative_dates_are_not_parsed(text):
    assert parse_period(text) is None


def test_may_as_a_verb_is_not_a_date():
    assert not mentions_date('Which provider may terminate the contract?')
    assert mentions_date('Which value applied on 7 May 2026?')
    assert mentions_date('What applies in July 2025?')


# --- rule checks of the interpretation ------------------------------------------------------------

def test_question_date_wins_over_reference_date_and_spans_must_occur_in_the_question():
    result = check(raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'},
                                 {'text': 'Nimbusforge', 'kind': 'Organization'}],
                       sought_fact='number of contracted racks', intent='valid_value',
                       times=[{'text': '7 May 2026', 'role': 'validity'}]), Q, '2026-06-15')
    assert result.entities == [{'text': 'Fjordhall', 'kind': 'Organization'}]
    assert result.rejected[0]['field'] == 'entities'
    assert result.validity_origin == 'question' and result.validity.start == date(2026, 5, 7)


def test_reference_date_is_used_only_when_the_question_has_no_date():
    question = "What is the current committed power for Redwood's Fjordhall colocation contract?"
    result = check(raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'}]), question, '2026-06-15')
    assert result.validity_origin == 'reference_date' and result.validity.start == date(2026, 6, 15)
    missed = check(raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'}]), Q, '2026-06-15')
    assert missed.validity is None and 'reference date not used' in ' '.join(missed.ambiguities)


def test_single_assessment_date_is_the_validity_of_a_present_tense_question():
    current = 'As of 19 January 2026, which reserved B200 capacity currently applies?'
    result = check(raw(times=[{'text': '19 January 2026', 'role': 'assessment'}]), current, '2026-06-15')
    assert result.validity_origin == 'assessment' and result.validity.start == date(2026, 1, 19)
    assert result.assessment.start == date(2026, 1, 19)
    past = 'As of 19 January 2026, which capacity was reserved?'
    result = check(raw(times=[{'text': '19 January 2026', 'role': 'assessment'}]), past, '2026-06-15')
    assert result.validity is None and 'reference date not used' in ' '.join(result.ambiguities)


def test_single_unclear_date_counts_as_validity_and_assessment_stays_separate():
    question = 'As of 20 June 2025, which capacity is agreed for July 2025?'
    result = check(raw(times=[{'text': '20 June 2025', 'role': 'assessment'},
                              {'text': 'July 2025', 'role': 'validity'}]), question, None)
    assert result.assessment.start == date(2025, 6, 20)
    assert (result.validity.start, result.validity.precision) == (date(2025, 7, 1), 'month')
    unclear = check(raw(times=[{'text': '7 May 2026', 'role': 'unclear'}]), Q, None)
    assert unclear.validity.start == date(2026, 5, 7)


def test_document_type_needs_the_category_words_in_the_question():
    assert check(raw(document_type='invoice'), 'Which invoice amount was billed in March 2026?', None).document_type == 'invoice'
    result = check(raw(document_type='invoice'), Q, None)
    assert result.document_type is None and result.rejected[-1]['field'] == 'document_type'


# --- SLM call ------------------------------------------------------------------------------------

def slm_client(content, *, done_reason='stop', status=200):
    seen = []

    def handler(request):
        if request.url.path == '/api/tags':
            return httpx.Response(200, json={'models': [{'name': 'gemma4:e4b', 'digest': 'sha-test'}]})
        seen.append(json.loads(request.content))
        return httpx.Response(status, json={'message': {'content': content}, 'done_reason': done_reason})
    return httpx.Client(base_url='http://ollama', transport=httpx.MockTransport(handler)), seen


def test_interpreter_sends_only_question_and_reference_date_with_a_fixed_schema():
    client, seen = slm_client(json.dumps(raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'}])))
    interpreter = SlmInterpreter(client, 'gemma4:e4b')
    assert interpreter.check_model() == 'sha-test'
    result, extra = interpreter.interpret(Q, '2026-06-15')
    assert result.valid and extra['raw']['entities'][0]['text'] == 'Fjordhall'
    body = seen[0]
    assert body['options']['temperature'] == 0 and body['format']['type'] == 'object'
    assert body['messages'][1]['content'] == f'Reference date of the question set: 2026-06-15\nQuestion: {Q}'


@pytest.mark.parametrize('content,done_reason', [('not json', 'stop'), (json.dumps(raw()), 'length')])
def test_broken_or_truncated_output_is_a_technical_failure(content, done_reason):
    client, _ = slm_client(content, done_reason=done_reason)
    result, extra = SlmInterpreter(client, 'gemma4:e4b').interpret(Q, None)
    assert not result.valid and 'technical_failure' in extra


# --- entity resolution ---------------------------------------------------------------------------

CATALOG = Catalog([
    Entry('d1', 'FJH-CSA-2026-0007', 'Document'),
    Entry('org-nfc', 'Nimbusforge Compute, Inc.', 'Organization'),
    Entry('org-kld', 'Kaldera Cloud Oy', 'Organization'),
    Entry('org-a', 'Acme', 'Organization'), Entry('org-b', 'Acme', 'Organization'),
    Entry('org-c1', 'Cobalt Labs AG', 'Organization'), Entry('org-c2', 'Cobalt Systems AG', 'Organization'),
])


@pytest.mark.parametrize('text,kind,rule,keys', [
    ('fjh-csa-2026-0007', 'Contract', 'exact', ['d1']),
    ('Kaldera Cloud', 'Organization', 'legal_form', ['org-kld']),
    ('Nimbusforge', 'Organization', 'name_prefix', ['org-nfc']),
    ('Nimbus', 'Organization', None, []),                  # word-exact prefixes only
    ('Cobalt', 'Organization', None, []),                  # two organizations: no assignment
    ('Acme', 'Organization', 'exact', ['org-a', 'org-b']),  # exact duplicates stay ambiguous
    ('Nimbusforge GPU', 'Product', None, []),               # no organization fallback without a name match
])
def test_resolution_is_exact_with_two_bounded_organization_fallbacks(text, kind, rule, keys):
    [match] = resolve_mentions(CATALOG, [{'text': text, 'kind': kind}])
    assert match['rule'] == rule and [m['key'] for m in match['matches']] == keys


def test_mentions_are_ordered_by_specificity():
    out = resolve_mentions(CATALOG, [{'text': 'Nimbusforge', 'kind': 'Organization'},
                                     {'text': 'FJH-CSA-2026-0007', 'kind': 'Contract'}])
    assert [m['kind'] for m in out] == ['Contract', 'Organization']


# --- orchestration -------------------------------------------------------------------------------

class FakeInterpreter:
    def __init__(self, output):
        self.output = output

    def config(self):
        return {'model': 'fake'}

    def interpret(self, question, as_of):
        if isinstance(self.output, Exception):
            result = check({}, question, as_of)
            result.valid = False
            return result, {'technical_failure': str(self.output)}
        return check(self.output, question, as_of), {'raw': self.output}


class FakeStore:
    def __init__(self, exclusions=None):
        self.exclusions, self.calls = exclusions or {}, []

    def v3_catalog_rows(self):
        return {'documents': [{'doc_id': 'd1', 'title': 'Fjordhall CSA', 'document_identifier': 'FJH-CSA-2026-0007'}],
                'customers': ['Redwood Inference, Inc.']}

    def v3_exclusions(self, **kwargs):
        self.calls.append(('exclusions', kwargs))
        return {doc: list(reasons) for doc, reasons in self.exclusions.items()}

    parties_by_doc: dict = {}
    valid_from_by_doc: dict = {}

    def v3_parties(self):
        return self.parties_by_doc

    def v3_valid_from(self, doc_ids):
        return {d: v for d, v in self.valid_from_by_doc.items() if d in doc_ids}

    POOL = ['d1', 'base', 'a1', 'mention', 'other1', 'other2', 'other3', 'other4']

    def search_scoped(self, vector, manifest, *, include=None, exclude=(), limit=5):
        self.calls.append(('search', include, list(exclude)))
        docs = [d for d in (include if include is not None else self.POOL) if d not in exclude]
        return [{'chunk_id': 'c-' + d, 'doc_id': d} for d in docs][:limit]


class FakeEmbedder:
    def embed(self, text, query=False):
        return Embedding([1.0, 0.0], 3, 'x')


def test_v3_filters_with_checked_conditions_and_records_every_step():
    store = FakeStore({'d-old': ['interval'], 'd-other': ['customer']})
    output = raw(entities=[{'text': 'FJH-CSA-2026-0007', 'kind': 'Contract'}],
                 customer='Redwood', intent='valid_value', times=[{'text': '7 May 2026', 'role': 'validity'}])
    question = "On 7 May 2026, which racks applied to Redwood under FJH-CSA-2026-0007?"
    hits, extra = V3Retriever(store, FakeInterpreter(output)).retrieve(question, '2026-06-15', FakeEmbedder(), {})
    assert hits[0] == {'chunk_id': 'c-d1', 'doc_id': 'd1', 'source': 'all_admissible'} and len(hits) == 5
    kwargs = store.calls[0][1]
    assert kwargs['validity'] == (date(2026, 5, 7), date(2026, 5, 8))
    assert kwargs['customers'] == ['Redwood Inference, Inc.']          # name_prefix on confirmed customers
    assert store.calls[1] == ('search', None, ['d-old', 'd-other'])
    log = extra['v3']
    assert log['entities'][0]['matches'][0]['key'] == 'd1' and log['customer']['rule'] == 'name_prefix'
    assert log['exclusions']['by_reason'] == {'customer': 1, 'interval': 1}
    assert log['fallback'] == [] and set(extra['timings']) >= {'interpretation_seconds', 'filter_seconds', 'vector_seconds'}


def test_ablation_a1_drops_only_the_interval_filter_and_changes_the_config_id():
    output = raw(customer='Redwood', times=[{'text': '7 May 2026', 'role': 'validity'}])
    store = FakeStore()
    full = V3Retriever(store, FakeInterpreter(output))
    a1 = V3Retriever(store, FakeInterpreter(output), interval_filter=False)
    a1.retrieve(Q.replace('Redwood', 'Redwood'), None, FakeEmbedder(), {})
    assert store.calls[0][1]['validity'] is None and store.calls[0][1]['customers'] == ['Redwood Inference, Inc.']
    assert full.config_id() != a1.config_id()


@pytest.mark.parametrize('output,reason', [(RuntimeError('timeout'), 'technical_failure'), (raw(), 'interpretation_invalid')])
def test_invalid_interpretation_falls_back_to_plain_vector_search_without_filters(output, reason):
    store = FakeStore({'d-old': ['interval']})
    hits, extra = V3Retriever(store, FakeInterpreter(output)).retrieve(Q, '2026-06-15', FakeEmbedder(), {})
    assert hits and extra['v3']['fallback'] == [reason]
    assert [call[0] for call in store.calls] == ['search'] and store.calls[0][2] == []


def test_catalog_contains_document_identities_and_confirmed_customers():
    catalog = build_catalog(FakeStore().v3_catalog_rows())
    assert catalog.resolve('Fjordhall CSA', ('Document',))['rule'] == 'exact'
    assert catalog.resolve('Redwood Inference', ('customer',))['rule'] == 'legal_form'


# --- database ------------------------------------------------------------------------------------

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
    store.conn.execute(Path('database/relations.sql').read_text(encoding='utf-8'))
    try:
        yield store, manifest
    finally:
        store.conn.execute('SET search_path TO public')
        store.conn.execute(f'DROP SCHEMA "{name}" CASCADE')
        store.close()


def _doc(store, doc_id, *, valid=None, customer=None, doc_type=None, vector=(1.0, 0.0), service_period=None,
         supplier=None):
    from wipro.config import text_hash
    text = f'text of {doc_id}'
    candidates = [{'field': field, 'status': 'confirmed', 'normalized_value': value}
                  for field, value in (('customer_name', customer), ('service_period', service_period),
                                       ('supplier_name', supplier)) if value]
    status = 'confirmed' if valid else 'unknown'
    store.conn.execute(
        'INSERT INTO documents (doc_id, logical_doc_id, original_text, original_text_sha256, document_type, '
        'valid_from, valid_to, validity_status, extraction_candidates) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)',
        (doc_id, doc_id, text, text_hash(text), doc_type, *(valid or (None, None)), status, json.dumps(candidates)))
    store.conn.execute(
        'INSERT INTO chunks (chunk_id, doc_id, chunk_index, chunk_text, char_start, char_end, token_start, '
        'token_end, chunk_token_count, chunking_config_id, model_token_count, embedding_model, '
        'embedding_config_id, embedding_input_sha256, embedding) '
        "VALUES (%s,%s,0,%s,0,%s,0,3,3,'test',3,'fake','test',%s,%s::vector)",
        (doc_id + '-0', doc_id, text, len(text), text_hash(text), json.dumps(list(vector))))


@pytest.mark.integration
def test_exclusions_use_confirmed_values_only_and_scoped_search_respects_them(db, monkeypatch):
    store, manifest = db
    _doc(store, 'old', valid=(date(2025, 1, 1), date(2026, 4, 1)), customer='Redwood Inference, Inc.')
    _doc(store, 'new', valid=(date(2026, 4, 1), None), customer='Redwood Inference, Inc.')
    _doc(store, 'unknown')
    _doc(store, 'other', customer='Other Corp', doc_type='invoice', vector=(0.0, 1.0))
    reasons = store.v3_exclusions(validity=(date(2026, 5, 7), date(2026, 5, 8)),
                                  customers=['Redwood Inference, Inc.'], document_type='colocation_agreement')
    assert reasons == {'old': ['interval'], 'other': ['customer', 'document_type']}
    assert sorted(store.v3_catalog_rows()['customers']) == ['Other Corp', 'Redwood Inference, Inc.']
    monkeypatch.setattr(store, '_verify_ready', lambda manifest: None)
    hits = store.search_scoped([1.0, 0.0], manifest, exclude=sorted(reasons))
    assert [h['doc_id'] for h in hits] == ['new', 'unknown']
    assert [h['doc_id'] for h in store.search_scoped([1.0, 0.0], manifest, include=['unknown'])] == ['unknown']


@pytest.mark.integration
def test_service_period_drafts_and_term_end_exclusions(db):
    store, _ = db
    _doc(store, 'inv-apr', doc_type='invoice', service_period='2026-04-01/2026-05-01', supplier='Fjordhall Data Centers AS')
    _doc(store, 'inv-may', doc_type='invoice', service_period='2026-05-01/2026-06-01', customer='Corvina Bank')
    _doc(store, 'inv-none', doc_type='invoice')
    _doc(store, 'draft', doc_type='draft_amendment')
    _doc(store, 'n2', valid=(date(2027, 1, 1), None), doc_type='amendment')
    _doc(store, 'expired', valid=(date(2024, 1, 1), date(2025, 1, 1)))
    may = (date(2026, 5, 7), date(2026, 5, 8))
    reasons = store.v3_exclusions(validity=may, customers=None, document_type=None)
    assert reasons == {'inv-apr': ['service_period'], 'draft': ['draft'], 'n2': ['interval'], 'expired': ['interval']}
    reasons = store.v3_exclusions(validity=may, customers=None, document_type=None, later_changes=True, drafts=False)
    assert reasons == {'inv-apr': ['service_period'], 'expired': ['interval']}
    assert store.v3_exclusions(validity=None, customers=None, document_type='draft_amendment') == {
        doc: ['document_type'] for doc in ('inv-apr', 'inv-may', 'inv-none', 'n2')}
    assert store.v3_exclusions(validity=None, customers=None, document_type='draft_amendment',
                               admitted_types=('amendment',)) == {
        doc: ['document_type'] for doc in ('inv-apr', 'inv-may', 'inv-none')}
    assert store.v3_parties() == {'inv-apr': ['Fjordhall Data Centers AS'], 'inv-may': ['Corvina Bank']}
    assert store.v3_valid_from(['n2', 'draft']) == {'n2': date(2027, 1, 1)}


# --- step 2: graph search (Ansatz B) -------------------------------------------------------------

from datetime import date as _date  # noqa: E402

from wipro.graph_search import document_node, edge_exclusions, is_whole_document, search  # noqa: E402
from wipro.query_interpretation import Period  # noqa: E402


def e(node, other, kind, type_, *, doc=None, out=True, edge_id=None):
    return {'node': node, 'other': other, 'other_kind': kind, 'other_doc_id': doc, 'type': type_,
            'edge_id': edge_id or f'{node}-{type_}-{other}', 'outgoing': out}


class FakeGraph:
    """org --HAS_PARTY-- contract --DESCRIBES-- base doc <-AMENDS-- amendment; mentions elsewhere."""
    graph = 'fake' 
    EDGES = {
        'org': [e('org', 'contract', 'Contract', 'HAS_PARTY', out=False),
                e('org', document_node('mention'), 'Document', 'MENTIONS', doc='mention', out=False)],
        'contract': [e('contract', 'org', 'Organization', 'HAS_PARTY'),
                     e('contract', document_node('base'), 'Document', 'DESCRIBES', doc='base', out=False),
                     e('contract', 'org2', 'Organization', 'HAS_PARTY')],
        document_node('base'): [e(document_node('base'), document_node('a1'), 'Document', 'AMENDS', doc='a1', out=False)],
        document_node('a1'): [e(document_node('a1'), document_node('a2'), 'Document', 'AMENDS', doc='a2', out=False)],
        document_node('a2'): [e(document_node('a2'), document_node('far'), 'Document', 'AMENDS', doc='far', out=False)],
        'org2': [e('org2', 'other-contract', 'Contract', 'HAS_PARTY', out=False)],
        document_node('mention'): [e(document_node('mention'), 'x', 'Document', 'REFERENCES', doc='x')],
    }

    def __init__(self, version_edges=()):
        self.calls, self.version = [], list(version_edges)

    def neighbors(self, nodes, types):
        ids = [node for node, _ in nodes]
        self.calls.append(ids)
        return [edge for node in ids for edge in self.EDGES.get(node, []) if edge['type'] in types]

    def neighbors_named(self, names, types):
        ids = [n['entity_id'] for kind, name in names for n in self.nodes() if (n['kind'], n['name']) == (kind, name)]
        self.calls.append(['named'] + ids)
        return [edge for node in ids for edge in self.EDGES.get(node, []) if edge['type'] in types]

    def parties(self):
        return [{'doc_id': 'base', 'party': 'Fjordhall Data Centers AS', 'role': 'supplier'},
                {'doc_id': 'base', 'party': 'Redwood Inference, Inc.', 'role': 'customer'},
                {'doc_id': 'kld', 'party': 'Kaldera Cloud Oy', 'role': 'supplier'},
                {'doc_id': 'kld', 'party': 'Redwood Inference, Inc.', 'role': 'customer'}]

    def version_edges(self, doc_ids):
        return [edge for edge in self.version if edge['source_doc_id'] in doc_ids or edge['target_doc_id'] in doc_ids]

    def nodes(self):
        return [{'entity_id': 'org', 'name': 'Fjordhall Data Centers AS', 'kind': 'Organization'},
                {'entity_id': 'own', 'name': 'Redwood Inference, Inc.', 'kind': 'Organization'},
                {'entity_id': 'contract', 'name': 'FJH-CSA-2026-0007', 'kind': 'Contract'}]


def test_graph_search_keeps_three_hops_follows_typed_edges_only_and_never_expands_organizations():
    result = search(FakeGraph(), [('org', 'Organization')])
    docs = result['documents']
    assert set(docs) == {'base', 'a1'}                       # a2 would need a fourth edge
    assert 'mention' not in docs and 'x' not in docs         # MENTIONS is not read (A')
    assert result['rounds'] == 3 and result['limit_reached']
    assert [s['type'] for s in docs['a1'][0]] == ['HAS_PARTY', 'DESCRIBES', 'AMENDS']
    assert docs['a1'][0][0]['direction'] == 'in'             # the stored direction is kept
    graph = FakeGraph()
    search(graph, [('contract', 'Contract')])
    assert all('org2' not in call for call in graph.calls)  # a shared organization pulls in nothing


def test_named_start_reaches_the_same_documents_in_one_lookup():
    graph = FakeGraph()
    result = search(graph, [], named=[('Organization', 'Fjordhall Data Centers AS')])
    assert set(result['documents']) == {'base', 'a1'} and graph.calls[0] == ['named', 'org']


def test_unresolved_kind_falls_back_to_organization_with_the_same_rules():
    [match] = resolve_mentions(CATALOG, [{'text': 'Nimbusforge', 'kind': 'Product'}])
    assert (match['rule'], match['kind'], match['model_kind']) == ('kind_fallback+name_prefix', 'Organization', 'Product')
    [match] = resolve_mentions(CATALOG, [{'text': 'Nimbus', 'kind': 'Product'}])
    assert match['matches'] == [] and match['kind'] == 'Product'


def test_start_documents_are_candidates_themselves():
    assert search(FakeGraph(), [(document_node('base'), 'Document')], ['base'])['documents']['base'] == [[]]


def version(type_, source, target, valid_from, scope='capacity terms', changed_terms=None):
    return {'type': type_, 'edge_id': f'{type_}-{source}', 'source_doc_id': source, 'target_doc_id': target,
            'valid_from': valid_from, 'scope': scope, **({'changed_terms': changed_terms} if changed_terms else {})}


MAY = Period(_date(2026, 5, 7), _date(2026, 5, 8), 'day')


@pytest.mark.parametrize('scope,whole', [('the entire agreement', True), ('Gesamtvertrag', True),
                                         ('den gesamten Vertrag', True), ('in its entirety', True),
                                         ('Schedule A capacity', False), ('', False)])
def test_edges_without_scope_kind_fall_back_to_the_completeness_words(scope, whole):
    assert is_whole_document({'scope': scope}) is whole


@pytest.mark.parametrize('scope_kind,scope,whole', [('document', 'in its entirety', True),
                                                    ('part', 'the entire Schedule A', False),
                                                    (None, 'the entire agreement', True)])
def test_scope_kind_of_e45_decides_over_the_free_text(scope_kind, scope, whole):
    assert is_whole_document({'scope': scope, 'scope_kind': scope_kind}) is whole


def test_edge_without_own_date_takes_the_confirmed_date_of_the_changing_document():
    edges = [version('SUPERSEDES', 'of2', 'of1', None, 'in its entirety') | {'scope_kind': 'document'}]
    reasons, roles = edge_exclusions(edges, MAY, None, source_valid_from={'of2': _date(2026, 3, 1)})
    assert reasons == {'of1': ['superseded']}
    assert (roles[0]['valid_from'], roles[0]['date_source']) == ('2026-03-01', 'source_document')
    assert edge_exclusions(edges, MAY, None)[1][0]['role'] == 'date_unconfirmed'


def test_term_end_questions_keep_changes_that_take_effect_later():
    edges = [version('AMENDS', 'n2', 'lease', '2027-01-01', 'fixed lease term')]
    assert edge_exclusions(edges, MAY, 'lease term')[0] == {'n2': ['not_yet_effective']}
    reasons, roles = edge_exclusions(edges, MAY, 'lease term', later_changes=True)
    assert reasons == {} and roles[0]['role'] == 'skipped_future'


def test_edge_exclusions_follow_e16_and_e22():
    edges = [version('SUPERSEDES', 'new', 'old', '2026-04-01', 'the entire agreement'),
             version('SUPERSEDES', 'partial', 'base', '2026-04-01', 'Schedule A capacity'),
             version('SUPERSEDES', 'undated', 'kept', None, 'the entire agreement'),
             version('AMENDS', 'future', 'base', '2026-07-01', 'committed power in Schedule B'),
             version('AMENDS', 'future2', 'base', '2026-07-01', 'pricing')]
    reasons, roles = edge_exclusions(edges, MAY, 'committed power')
    assert reasons == {'old': ['superseded'], 'future': ['not_yet_effective']}
    assert {r['source']: r['role'] for r in roles} == {
        'new': 'superseded', 'partial': 'partial_change', 'undated': 'date_unconfirmed',
        'future': 'not_yet_effective', 'future2': 'skipped_future'}


def test_partial_change_excludes_the_base_only_for_a_restated_term_after_it_took_effect():
    # E48: the amendment restates `H100 SXM rate per GPU-hour` with a new value from 2026-04-01.
    edge = version('SUPERSEDES', 'a1', 'base', '2026-04-01', 'Annex 1') | {
        'scope_kind': 'part', 'changed_terms': ['Reserved H100 SXM capacity', 'H100 SXM rate per GPU-hour']}
    reasons, roles = edge_exclusions([edge], MAY, 'current H100 SXM rate per GPU-hour')
    assert reasons == {'base': ['superseded_term']} and roles[0]['role'] == 'superseded_term'
    for fact in ('B200 rate per GPU-hour', 'rate', None):
        assert edge_exclusions([edge], MAY, fact)[0] == {}
    before = Period(_date(2026, 3, 20), _date(2026, 4, 10), 'day')     # the period starts before the change
    assert edge_exclusions([edge], before, 'H100 SXM rate per GPU-hour')[0] == {}
    one_word = edge | {'changed_terms': ['Rate']}
    assert edge_exclusions([one_word], MAY, 'rate')[0] == {}


def test_a_later_change_that_restates_the_term_supersedes_the_earlier_change_for_that_term_only():
    # NFC pattern: A1 (2025-07-01) and the renewal R1 (2026-02-01) both restate the B200 terms of
    # Schedule A; a data-residency amendment that R1 does not restate stays admissible.
    edges = [version('SUPERSEDES', 'a1', 'base', None, 'Schedule A') | {
                 'scope_kind': 'part', 'changed_terms': ['Reserved B200 capacity', 'Data residency region']},
             version('SUPERSEDES', 'r1', 'base', None, 'Schedule A') | {
                 'scope_kind': 'part', 'changed_terms': ['Reserved H100 SXM capacity', 'Reserved B200 capacity']}]
    dates = {'a1': _date(2025, 7, 1), 'r1': _date(2026, 2, 1)}
    reasons, roles = edge_exclusions(edges, MAY, 'reserved B200 capacity', source_valid_from=dates)
    assert reasons == {'base': ['superseded_term', 'superseded_term'], 'a1': ['superseded_term']}
    assert ('r1', 'a1', 'superseded_term') in {(r['source'], r['target'], r['role']) for r in roles}
    reasons, _ = edge_exclusions(edges, MAY, 'data residency region', source_valid_from=dates)
    assert reasons == {'base': ['superseded_term']}
    same_day = {'a1': _date(2026, 2, 1), 'r1': _date(2026, 2, 1)}
    assert 'a1' not in edge_exclusions(edges, MAY, 'reserved B200 capacity', source_valid_from=same_day)[0]


def test_v3_ranks_admissible_graph_candidates_first_and_fills_from_all_admissible_documents():
    store = FakeStore({'mention': ['interval']})
    graph = FakeGraph([version('SUPERSEDES', 'a1', 'base', '2026-04-01', 'the entire agreement')])
    output = raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'}], sought_fact='racks',
                 intent='valid_value', times=[{'text': '7 May 2026', 'role': 'validity'}])
    hits, extra = V3Retriever(store, FakeInterpreter(output), graph=graph).retrieve(Q, None, FakeEmbedder(), {})
    log = extra['v3']
    assert log['entities'][0]['rule'] == 'name_prefix'
    assert log['graph'][0]['document_count'] == 2 and set(log['graph'][0]['paths']) == {'a1'}   # paths of hits only
    assert log['exclusions']['by_reason'] == {'interval': 1, 'party': 1, 'superseded': 1}
    assert log['candidates'] == 1                                         # base superseded, mention out of interval
    assert store.calls[-2:] == [('search', ['a1'], ['base', 'kld', 'mention']), ('search', None, ['base', 'kld', 'mention'])]
    assert [(h['doc_id'], h['source']) for h in hits] == [
        ('a1', 'graph'), ('d1', 'all_admissible'), ('other1', 'all_admissible'),
        ('other2', 'all_admissible'), ('other3', 'all_admissible')]
    assert log['hits_by_source'] == {'all_admissible': 4, 'graph': 1}


def test_contradiction_questions_get_no_edge_exclusions_and_empty_candidates_fall_back():
    graph = FakeGraph([version('SUPERSEDES', 'a1', 'base', '2026-04-01', 'the entire agreement')])
    output = raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'}], intent='contradiction',
                 times=[{'text': '7 May 2026', 'role': 'validity'}])
    _, extra = V3Retriever(FakeStore(), FakeInterpreter(output), graph=graph).retrieve(Q, None, FakeEmbedder(), {})
    assert 'version_edges' not in extra['v3'] and extra['v3']['candidates'] == 2
    store = FakeStore({'mention': ['interval'], 'base': ['interval'], 'a1': ['interval']})
    output = raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'}], times=[{'text': '7 May 2026', 'role': 'validity'}])
    _, extra = V3Retriever(store, FakeInterpreter(output), graph=FakeGraph()).retrieve(Q, None, FakeEmbedder(), {})
    assert extra['v3']['fallback'] == ['no_admissible_graph_candidates'] and extra['v3']['candidates'] == 0
    assert store.calls[-1] == ('search', None, ['a1', 'base', 'kld', 'mention'])   # proven exclusions stay in force


def test_further_mentions_narrow_the_candidates_unless_nothing_would_remain():
    output = raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'},
                           {'text': 'FJH-CSA-2026-0007', 'kind': 'Contract'}])
    question = "Which racks apply to Fjordhall under FJH-CSA-2026-0007?"
    _, extra = V3Retriever(FakeStore(), FakeInterpreter(output), graph=FakeGraph()).retrieve(question, None, FakeEmbedder(), {})
    groups = extra['v3']['graph']
    assert [g['kind'] for g in groups] == ['Contract', 'Organization']        # most specific first
    assert groups[0]['document_count'] == 4 and groups[1]['document_count'] == 2  # {d1, base, a1, a2} / {base, a1}
    assert extra['v3']['candidates'] == 2 and set(groups[0]['paths']) <= {'base', 'a1'}
    assert 'constraint_ignored' not in extra['v3']['fallback']


def test_contract_parties_exclude_documents_of_other_organizations_but_the_own_one_never_counts():
    store = FakeStore()
    store.parties_by_doc = {'inv-kld': ['Kaldera Cloud Oy', 'Redwood Inference, Inc.'],
                            'inv-own': ['Redwood Inference, Inc.'], 'inv-fjh': ['Fjordhall Data Centers AS']}
    output = raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'}, {'text': 'Redwood', 'kind': 'Organization'}])
    question = "Which racks does Fjordhall provide to Redwood?"
    retriever = V3Retriever(store, FakeInterpreter(output), graph=FakeGraph())
    _, extra = retriever.retrieve(question, None, FakeEmbedder(), {})
    log = extra['v3']
    assert log['organizations'] == ['Fjordhall Data Centers AS']
    assert log['exclusions']['documents'] == {'inv-kld': ['party'], 'kld': ['party']}
    [own] = [g for g in log['graph'] if g['text'] == 'Redwood']
    assert own['skipped'] == 'own_organisation' and own['document_count'] == 0
    assert 'constraint_ignored' not in log['fallback']


def test_comparison_questions_keep_the_other_document_types():
    output = raw(sought_fact='rate', document_type='invoice', times=[{'text': '7 May 2026', 'role': 'validity'}])
    for question, expected in (('On 7 May 2026, which rate was invoiced, and does it match the contract?', None),
                               ('On 7 May 2026, which rate was invoiced?', 'invoice')):
        store = FakeStore()
        _, extra = V3Retriever(store, FakeInterpreter(output)).retrieve(question, None, FakeEmbedder(), {})
        assert store.calls[0][1]['document_type'] == expected
        assert extra['v3']['comparison'] is (expected is None)


@pytest.mark.parametrize('asked,admitted', [
    ('colocation_agreement', ('adjustment_notice', 'amendment', 'order_form', 'renewal_order')),
    ('lease_agreement', ('adjustment_notice', 'amendment', 'equipment_lease_agreement', 'order_form', 'renewal_order')),
    ('equipment_lease_agreement', ('adjustment_notice', 'amendment', 'lease_agreement', 'order_form', 'renewal_order')),
    ('invoice', ()), ('amendment', ()), ('order_form', ()), ('draft_amendment', ()),
])
def test_ablation_v3t_keeps_the_contract_family_and_the_lease_types(asked, admitted):
    from wipro.document_category import admitted_types
    assert admitted_types(asked) == admitted


def test_ablation_v3t_is_off_by_default_and_leaves_the_frozen_config_id():
    output = raw(document_type='colocation_agreement', times=[{'text': '7 May 2026', 'role': 'validity'}])
    frozen = V3Retriever(FakeStore(), FakeInterpreter(output))
    assert 'type_rule' not in frozen.config()
    store = FakeStore()
    frozen.store = store
    _, extra = frozen.retrieve(Q, None, FakeEmbedder(), {})
    assert store.calls[0][1]['document_type'] == 'colocation_agreement'
    assert 'admitted_types' not in store.calls[0][1] and 'admitted_types' not in extra['v3']
    store = FakeStore()
    v3t = V3Retriever(store, FakeInterpreter(output), type_family=True)
    _, extra = v3t.retrieve(Q, None, FakeEmbedder(), {})
    assert store.calls[0][1]['document_type'] == 'colocation_agreement'
    assert store.calls[0][1]['admitted_types'] == ('adjustment_notice', 'amendment', 'order_form', 'renewal_order')
    assert extra['v3']['switches']['type_family'] is True and extra['v3']['admitted_types'][1] == 'amendment'
    assert v3t.config()['type_rule']['name'] == 'V3-T' and v3t.config_id() != frozen.config_id()


def test_ablation_v3t_keeps_comparison_questions_without_type():
    output = raw(sought_fact='rate', document_type='invoice', times=[{'text': '7 May 2026', 'role': 'validity'}])
    store = FakeStore()
    V3Retriever(store, FakeInterpreter(output), type_family=True).retrieve(
        'On 7 May 2026, which rate was invoiced, and does it match the contract?', None, FakeEmbedder(), {})
    assert store.calls[0][1]['document_type'] is None and 'admitted_types' not in store.calls[0][1]


def test_without_a_named_organization_parties_exclude_nothing():
    store = FakeStore()
    store.parties_by_doc = {'inv-kld': ['Kaldera Cloud Oy']}
    output = raw(sought_fact='racks', times=[{'text': '7 May 2026', 'role': 'validity'}])
    _, extra = V3Retriever(store, FakeInterpreter(output)).retrieve(Q, None, FakeEmbedder(), {})
    assert extra['v3']['organizations'] == [] and extra['v3']['exclusions']['count'] == 0


@pytest.mark.parametrize('fact,question,later', [
    ('end of the fixed lease term', 'What is the current end of the fixed lease term?', True),
    ('', 'When does the reservation expire?', True),
    ('committed power', 'What committed power applies?', False),
    ('end of the reservation term', 'Which end of the reservation term applied?', False)])
def test_term_end_questions_keep_later_documents_and_contradictions_keep_drafts(fact, question, later):
    store = FakeStore()
    output = raw(sought_fact=fact, times=[{'text': '7 May 2026', 'role': 'validity'}])
    question = 'On 7 May 2026: ' + question
    V3Retriever(store, FakeInterpreter(output)).retrieve(question, None, FakeEmbedder(), {})
    kwargs = store.calls[0][1]
    assert kwargs['later_changes'] is later and kwargs['drafts'] is True
    store = FakeStore()
    output = raw(sought_fact=fact, intent='contradiction', times=[{'text': '7 May 2026', 'role': 'validity'}])
    V3Retriever(store, FakeInterpreter(output)).retrieve(question, None, FakeEmbedder(), {})
    assert store.calls[0][1]['drafts'] is False


def test_short_organization_name_also_starts_from_its_one_full_name():
    catalog = Catalog([Entry('n1', 'Nimbusforge', 'Organization'), Entry('n2', 'Nimbusforge', 'Organization'),
                       Entry('org-nfc', 'Nimbusforge Compute, Inc.', 'Organization'),
                       Entry('r1', 'Redwood', 'Organization'), Entry('r-inc', 'Redwood Inference, Inc.', 'Organization'),
                       Entry('r-gmbh', 'Redwood Inference GmbH', 'Organization')])
    [match] = resolve_mentions(catalog, [{'text': 'Nimbusforge', 'kind': 'Organization'}])
    assert match['rule'] == 'exact+name_prefix' and [m['key'] for m in match['matches']] == ['n1', 'n2', 'org-nfc']
    [match] = resolve_mentions(catalog, [{'text': 'Redwood', 'kind': 'Organization'}])
    assert match['rule'] == 'exact' and [m['key'] for m in match['matches']] == ['r1']   # two full names: none added
    [match] = resolve_mentions(catalog, [{'text': 'Nimbusforge Compute', 'kind': 'Organization'}])
    assert match['rule'] == 'legal_form' and [m['key'] for m in match['matches']] == ['org-nfc']


# --- AGE integration -----------------------------------------------------------------------------

@pytest.mark.integration
def test_graph_reader_against_age(db):
    from wipro.graph_store import GraphReader
    store, _ = db
    try:
        store.conn.execute('CREATE EXTENSION IF NOT EXISTS age')
    except Exception:
        pytest.skip('AGE is not available in the test database.')
    graph = 'v3_' + uuid.uuid4().hex[:10]
    store.conn.execute("LOAD 'age'")
    store.conn.execute("SELECT set_config('search_path', 'ag_catalog,' || current_setting('search_path'), false)")
    store.conn.execute('SELECT ag_catalog.create_graph(%s)', (graph,))
    try:
        store.conn.execute(f"""SELECT * FROM ag_catalog.cypher('{graph}', $$
            CREATE (o:Organization {{entity_id: 'org', name: 'Fjordhall Data Centers AS'}}),
                   (c:Contract {{entity_id: 'c', name: 'FJH-CSA-2026-0007'}}),
                   (b:Document {{entity_id: '{document_node("base")}', doc_id: 'base', name: 'Base'}}),
                   (a:Document {{entity_id: '{document_node("a1")}', doc_id: 'a1', name: 'A1'}}),
                   (c)-[:HAS_PARTY {{edge_id: 'e1'}}]->(o),
                   (b)-[:DESCRIBES {{edge_id: 'e2'}}]->(c),
                   (a)-[:SUPERSEDES {{edge_id: 'e3', scope: 'the entire agreement', valid_from: '2026-04-01'}}]->(b)
            $$) AS (v ag_catalog.agtype)""")
        reader = GraphReader(store.conn, graph)
        assert {n['name'] for n in reader.nodes()} == {'Fjordhall Data Centers AS', 'FJH-CSA-2026-0007'}
        result = search(reader, [('org', 'Organization')])
        assert set(result['documents']) == {'base', 'a1'}
        named = search(reader, [], named=[('Organization', 'Fjordhall Data Centers AS')])
        assert named['documents'] == result['documents']
        assert [s['direction'] for s in result['documents']['a1'][0]] == ['in', 'in', 'in']
        [edge] = reader.version_edges(['base'])
        assert (edge['type'], edge['source_doc_id'], edge['target_doc_id']) == ('SUPERSEDES', 'a1', 'base')
        assert edge_exclusions([edge], MAY, None)[0] == {'base': ['superseded']}
        # A failing Cypher query reports the AGE error, not 'transaction is aborted', and leaves nothing prepared.
        with pytest.raises(Exception) as failure:
            reader._read([('MATCH (n) RETURN n.no_such_function()', {})])
        assert 'transaction is aborted' not in str(failure.value)
        assert not reader.store.prepared and not store.conn.execute(
            'SELECT 1 FROM pg_prepared_statements WHERE name LIKE %s', (reader.store.prefix + '%',)).fetchone()
        assert {n['name'] for n in reader.nodes()} == {'Fjordhall Data Centers AS', 'FJH-CSA-2026-0007'}
    finally:
        store.conn.execute('SELECT ag_catalog.drop_graph(%s, true)', (graph,))


# --- Billing month (E46, taken over from PR #23) ---------------------------------------------------

@pytest.mark.parametrize('question,month', [
    ('As of 6 December 2025, which rate was invoiced for November 2025 under the reservation?', (2025, 11)),
    ('Which amount was billed in March 2026?', (2026, 3)),
    ('What is the rate on 1 March 2026?', None),
])
def test_billing_month_is_read_from_the_question(question, month):
    from wipro.v3_retrieval import billing_period
    period = billing_period(question)
    assert (period and (period.start.year, period.start.month)) == (month or None)


def test_billing_month_sets_the_service_window_but_not_the_validity():
    from datetime import date
    store = FakeStore()
    question = 'As of 6 December 2025, which rate was invoiced for November 2025 under Fjordhall?'
    output = raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'}], intent='valid_value',
                 times=[{'text': '6 December 2025', 'role': 'validity'}])
    _, extra = V3Retriever(store, FakeInterpreter(output), graph=FakeGraph()).retrieve(question, None, FakeEmbedder(), {})
    kwargs = store.calls[0][1]
    assert kwargs['service'] == (date(2025, 11, 1), date(2025, 12, 1))
    assert kwargs['validity'] == (date(2025, 12, 6), date(2025, 12, 7))
    assert extra['v3']['billing_period']['start'] == '2025-11-01'
    a1 = FakeStore()
    V3Retriever(a1, FakeInterpreter(output), graph=FakeGraph(), interval_filter=False).retrieve(question, None, FakeEmbedder(), {})
    assert a1.calls[0][1]['service'] is None and a1.calls[0][1]['validity'] is None


def test_ablation_v3g_fill_graph_only_and_version_context():
    def run(**flags):
        store = FakeStore({'mention': ['interval']})
        store.valid_from_by_doc = {'a1': '2026-04-01'}
        graph = FakeGraph([version('AMENDS', 'a1', 'base', None, 'the rate', changed_terms=['Reserved B200 rate'])])
        output = raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'}], sought_fact='racks',
                     intent='valid_value', times=[{'text': '7 May 2026', 'role': 'validity'}])
        retriever = V3Retriever(store, FakeInterpreter(output), graph=graph, **flags)
        return retriever, *retriever.retrieve(Q, None, FakeEmbedder(), {})

    frozen, hits, extra = run()
    assert 'version_facts' not in extra and 'graph_rule' not in frozen.config()
    assert any(h['source'] == 'all_admissible' for h in hits)
    g, hits, extra = run(fill_graph_only=True, version_context=True)
    assert {h['source'] for h in hits} == {'graph'}                    # nothing fills from outside the family
    assert g.config()['graph_rule']['name'] == 'V3-G' and g.config_id() != frozen.config_id()
    assert extra['version_facts'] == [
        "document a1 amends document base (scope: the rate), effective 2026-04-01; terms set anew: Reserved B200 rate"]
    assert extra['v3']['switches']['version_context'] is True


def test_version_context_without_graph_has_no_facts_and_fill_only_applies_with_graph_candidates():
    output = raw(times=[{'text': '7 May 2026', 'role': 'validity'}])
    hits, extra = V3Retriever(FakeStore(), FakeInterpreter(output), fill_graph_only=True,
                              version_context=True).retrieve(Q, None, FakeEmbedder(), {})
    assert len(hits) == 5 and extra['version_facts'] == []             # no graph candidates: the fill stays


# --- performance: vector index modes and index-served filters (docs/performance.md) -------------

def _performance_statements() -> list[str]:
    """SQL statements of database/performance.sql without comments and psql meta-commands."""
    lines = [line for line in Path('database/performance.sql').read_text(encoding='utf-8').splitlines()
             if line.strip() and not line.lstrip().startswith(('--', '\\'))]
    return [statement.strip() for statement in '\n'.join(lines).split(';') if statement.strip()]


def test_vector_search_validates_mode_and_parameters():
    from wipro.store import VectorSearch
    assert VectorSearch().mode == 'exact'
    for bad in ({'mode': 'annoy'}, {'mode': 'hnsw', 'ef_search': 0}, {'mode': 'ivfflat', 'probes': 1.5}):
        with pytest.raises(ValueError):
            VectorSearch(**bad)


def test_v3_config_marks_only_an_ann_vector_index():
    output = raw(times=[{'text': '7 May 2026', 'role': 'validity'}])
    store = FakeStore()
    exact_config = V3Retriever(store, FakeInterpreter(output)).config()
    assert 'vector_index' not in exact_config                          # frozen V3 keeps its configuration ID
    store.vector_search_config = lambda: None
    assert V3Retriever(store, FakeInterpreter(output)).config() == exact_config
    store.vector_search_config = lambda: {'mode': 'hnsw', 'ef_search': 200}
    assert V3Retriever(store, FakeInterpreter(output)).config()['vector_index'] == {'mode': 'hnsw', 'ef_search': 200}


@pytest.mark.integration
def test_ann_modes_need_their_index_and_rank_like_exact(db, monkeypatch):
    from wipro.store import VectorSearch
    store, manifest = db
    monkeypatch.setattr(store, '_verify_ready', lambda manifest: None)
    for doc_id, vector in (('a', (1.0, 0.0)), ('b', (0.9, 0.1)), ('c', (0.5, 0.5)), ('d', (0.0, 1.0))):
        _doc(store, doc_id, vector=vector)
    exact = store.search_scoped([1.0, 0.0], manifest, exclude=['b'])
    assert [h['doc_id'] for h in exact] == ['a', 'c', 'd'] and store.vector_search_config() is None

    store.vector_search = VectorSearch('hnsw', ef_search=40)
    with pytest.raises(ValueError, match='hnsw index'):
        store.search_scoped([1.0, 0.0], manifest)
    store.conn.execute('CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops)')
    store._vector_index_definition = None
    assert store.search_scoped([1.0, 0.0], manifest, exclude=['b']) == exact
    assert [h['doc_id'] for h in store.search_scoped([1.0, 0.0], manifest, include=['d', 'c'])] == ['c', 'd']
    config = store.vector_search_config()
    assert config['mode'] == 'hnsw' and config['ef_search'] == 40 and 'USING hnsw' in config['index']

    # exact mode ignores an existing ANN index
    store.vector_search = VectorSearch()
    assert store.search_scoped([1.0, 0.0], manifest, exclude=['b']) == exact

    # a second ANN index makes the mode ambiguous
    store.conn.execute('CREATE INDEX chunks_embedding_ivfflat ON chunks USING ivfflat (embedding vector_cosine_ops) '
                       'WITH (lists = 1)')
    store.vector_search, store._vector_index_definition = VectorSearch('ivfflat', probes=1), None
    with pytest.raises(ValueError, match='no other ANN index'):
        store.search_scoped([1.0, 0.0], manifest)
    store.conn.execute('DROP INDEX chunks_embedding_hnsw')
    store._vector_index_definition = None
    assert store.search_scoped([1.0, 0.0], manifest, exclude=['b']) == exact

    # REINDEX CONCURRENTLY (maintenance.sql) briefly keeps a second valid copy; it is not a second index.
    store.conn.execute('CREATE INDEX chunks_embedding_ivfflat_ccnew ON chunks USING ivfflat '
                       '(embedding vector_cosine_ops) WITH (lists = 1)')
    store._vector_index_definition = None
    assert store.search_scoped([1.0, 0.0], manifest, exclude=['b']) == exact
    assert 'chunks_embedding_ivfflat ON' in store.vector_search_config()['index']


@pytest.mark.integration
def test_exclusions_and_customer_filter_are_unchanged_through_the_indexes(db):
    store, _ = db
    _doc(store, 'old', valid=(date(2025, 1, 1), date(2026, 4, 1)), customer='Redwood Inference, Inc.')
    _doc(store, 'other', customer='Other Corp', doc_type='invoice', service_period='2026-04-01/2026-05-01',
         supplier='Fjordhall Data Centers AS')
    _doc(store, 'unknown')
    args = {'validity': (date(2026, 5, 7), date(2026, 5, 8)), 'customers': ['Redwood Inference, Inc.'],
            'document_type': 'colocation_agreement'}
    before = (store.v3_exclusions(**args), store.v3_parties(), sorted(store.v3_catalog_rows()['customers']),
              store.list_documents(customer='Other Corp')['total'])
    assert before[0] == {'old': ['interval'], 'other': ['service_period', 'customer', 'document_type']}
    for statement in _performance_statements():
        if statement.startswith('CREATE INDEX'):
            store.conn.execute(statement)
    with store.conn.transaction():
        store.conn.execute('SET LOCAL enable_seqscan = off')            # force the index paths
        after = (store.v3_exclusions(**args), store.v3_parties(), sorted(store.v3_catalog_rows()['customers']),
                 store.list_documents(customer='Other Corp')['total'])
    assert after == before


@pytest.mark.integration
def test_performance_sql_keeps_every_chunk_column_but_the_text_inline(db):
    """With the 3 KB vector inline the row stays above the TOAST threshold; any column left
    EXTENDED (e.g. doc_id) would then be moved out and read from TOAST on every doc_id filter."""
    store, _ = db
    store.conn.execute(next(s for s in _performance_statements() if s.startswith('ALTER TABLE chunks')))
    storage = {row['attname']: row['attstorage'] for row in store.conn.execute(
        "SELECT attname, attstorage FROM pg_attribute WHERE attrelid = 'chunks'::regclass "
        "AND attnum > 0 AND NOT attisdropped AND attlen = -1")}
    assert storage.pop('chunk_text') == 'x'
    assert storage and set(storage.values()) == {'p'}, storage


# --- serve: catalog and parties follow imports -------------------------------------------------------

def test_serve_reloads_catalog_and_parties_only_after_writes():
    output = raw(times=[{'text': '7 May 2026', 'role': 'validity'}])
    store = FakeStore()
    loads = []
    rows = store.v3_catalog_rows
    store.v3_catalog_rows = lambda: loads.append(1) or rows()
    store.stamp = 1
    store.v3_data_stamp = lambda graph: store.stamp
    retriever = V3Retriever(store, FakeInterpreter(output), refresh_on_change=True)
    retriever.catalog(); retriever.refresh_if_changed(); retriever.catalog()
    assert len(loads) == 1                                               # unchanged: cached
    store.stamp = 2
    assert retriever.refresh_if_changed() is True
    retriever.catalog()
    assert len(loads) == 2
    frozen = V3Retriever(store, FakeInterpreter(output))                 # evaluate: one load per run
    frozen.catalog(); store.stamp = 3
    assert frozen.refresh_if_changed() is False and len(loads) == 3


@pytest.mark.integration
def test_data_stamp_counts_writes_to_documents(db):
    store, _ = db
    before = store.v3_data_stamp(None)
    _doc(store, 'stamp')
    store.conn.execute('SELECT pg_stat_force_next_flush()')
    assert store.v3_data_stamp(None) > before
