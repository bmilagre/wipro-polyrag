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
    ('Nimbusforge', 'Product', None, []),                   # fallbacks only for organizations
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
        return self.exclusions

    def search_scoped(self, vector, manifest, *, include=None, exclude=()):
        self.calls.append(('search', list(exclude)))
        return [{'chunk_id': 'c1', 'doc_id': 'd1'}]


class FakeEmbedder:
    def embed(self, text, query=False):
        return Embedding([1.0, 0.0], 3, 'x')


def test_v3_filters_with_checked_conditions_and_records_every_step():
    store = FakeStore({'d-old': ['interval'], 'd-other': ['customer']})
    output = raw(entities=[{'text': 'FJH-CSA-2026-0007', 'kind': 'Contract'}],
                 customer='Redwood', intent='valid_value', times=[{'text': '7 May 2026', 'role': 'validity'}])
    question = "On 7 May 2026, which racks applied to Redwood under FJH-CSA-2026-0007?"
    hits, extra = V3Retriever(store, FakeInterpreter(output)).retrieve(question, '2026-06-15', FakeEmbedder(), {})
    assert hits == [{'chunk_id': 'c1', 'doc_id': 'd1'}]
    kwargs = store.calls[0][1]
    assert kwargs['validity'] == (date(2026, 5, 7), date(2026, 5, 8))
    assert kwargs['customers'] == ['Redwood Inference, Inc.']          # name_prefix on confirmed customers
    assert store.calls[1] == ('search', ['d-old', 'd-other'])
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
    assert [call[0] for call in store.calls] == ['search'] and store.calls[0][1] == []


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


def _doc(store, doc_id, *, valid=None, customer=None, doc_type=None, vector=(1.0, 0.0)):
    from wipro.config import text_hash
    text = f'text of {doc_id}'
    candidates = ([{'field': 'customer_name', 'status': 'confirmed', 'normalized_value': customer}]
                  if customer else [])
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
