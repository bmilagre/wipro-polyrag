from datetime import date

import pytest

from wipro.graph_search import document_node
from wipro.query_interpretation import check
from wipro.v3_retrieval import V3Retriever, asks_term_end, billing_period

from test_v3_retrieval import FakeEmbedder, FakeGraph, FakeInterpreter, FakeStore, raw, version


@pytest.mark.parametrize('question,month', [
    ('As of 6 December 2025, which rate was invoiced for November 2025 under the reservation?', (2025, 11)),
    ('Which amount was billed in March 2026?', (2026, 3)),
    ('What is the rate on 1 March 2026?', None),
])
def test_billing_month_is_read_from_the_question(question, month):
    period = billing_period(question)
    assert (period and (period.start.year, period.start.month)) == (month or None)


@pytest.mark.parametrize('question,term_end', [
    ('What is the current end of the reservation term?', True),
    ('When does the fixed lease term end?', True),
    ('Which rate applies from 1 September 2025?', False),
])
def test_term_end_questions_are_recognized(question, term_end):
    assert asks_term_end(question) is term_end


def test_document_type_is_dropped_when_the_question_names_a_second_type():
    question = 'Which rate was invoiced for November 2025, and does it match the contract?'
    result = check(raw(document_type='invoice', sought_fact='rate'), question, None)
    assert result.document_type is None and result.rejected[-1]['reason'] == 'several types named in question'
    lease = check(raw(document_type='lease_agreement', sought_fact='rent'), 'Which rent applies under the lease agreement?', None)
    assert lease.document_type == 'lease_agreement'


def test_v3_passes_billing_month_term_end_and_drafts_to_the_filter():
    store = FakeStore()
    question = 'As of 6 December 2025, which rate was invoiced for November 2025 under Fjordhall?'
    output = raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'}], intent='valid_value',
                 times=[{'text': '6 December 2025', 'role': 'validity'}])
    _, extra = V3Retriever(store, FakeInterpreter(output), graph=FakeGraph()).retrieve(question, None, FakeEmbedder(), {})
    kwargs = store.calls[0][1]
    assert kwargs['period'] == (date(2025, 11, 1), date(2025, 12, 1))
    assert kwargs['validity'] == (date(2025, 12, 6), date(2025, 12, 7))
    assert kwargs['drafts'] is True and kwargs['keep_future'] is False
    assert extra['v3']['time_rules']['billing_period']['start'] == '2025-11-01'
    a1 = FakeStore()
    V3Retriever(a1, FakeInterpreter(output), graph=FakeGraph(), interval_filter=False).retrieve(question, None, FakeEmbedder(), {})
    assert a1.calls[0][1]['period'] is None and a1.calls[0][1]['validity'] is None


def test_contradiction_keeps_drafts():
    store = FakeStore()
    output = raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'}], intent='contradiction')
    V3Retriever(store, FakeInterpreter(output), graph=FakeGraph()).retrieve('Do the Fjordhall racks differ?', '2026-05-07', FakeEmbedder(), {})
    assert store.calls[0][1]['drafts'] is False


def test_undated_whole_supersession_takes_the_confirmed_start_of_the_changing_document():
    store = FakeStore()
    store.STARTS = {'a1': '2026-04-01'}
    graph = FakeGraph([version('SUPERSEDES', 'a1', 'base', None, 'in its entirety', 'document')])
    output = raw(entities=[{'text': 'Fjordhall', 'kind': 'Organization'}], intent='valid_value',
                 times=[{'text': '7 May 2026', 'role': 'validity'}])
    question = "On 7 May 2026, which racks applied to Fjordhall?"
    _, extra = V3Retriever(store, FakeInterpreter(output), graph=graph).retrieve(question, None, FakeEmbedder(), {})
    [edge] = extra['v3']['version_edges']
    assert (edge['role'], edge['date_origin']) == ('superseded', 'source_document')
    assert extra['v3']['exclusions']['documents'] == {'base': ['superseded']}
    assert document_node('base')        # node ids unchanged
