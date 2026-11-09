from copy import deepcopy

import pytest

from wipro.corpus import Document
from wipro.extraction import extract_document


class Extractor:
    def __init__(self, entities):
        self.entities = entities

    def extract_entities_long(self, *args, **kwargs):
        return {'entities': deepcopy(self.entities)}


def run(source, *specs):
    entities = {}
    for field, text, occurrence in specs:
        start = -1
        for _ in range(occurrence + 1):
            start = source.index(text, start + 1)
        entities.setdefault(field, []).append({'text': text, 'start': start, 'end': start + len(text), 'confidence': 0.99})
    return extract_document(Document('original-source-id', source), Extractor(entities))


def test_own_identifier_is_separate_from_referenced_contract_and_original_source_id():
    source = 'AMENDMENT No. 1\nto contract CTR-2025-042\nAmendment no.: CTR-2025-042-A1\n'
    result = run(source, ('document_identifier', 'CTR-2025-042', 0),
                 ('document_identifier', 'CTR-2025-042-A1', 0))
    reference, own = result['candidates']
    assert reference['status'] == 'rejected'
    assert own['status'] == 'confirmed'
    assert own['normalized_value'] == 'CTR-2025-042-A1'
    assert own['subject'] == {'kind': 'document', 'doc_id': 'original-source-id'}
    assert result['doc_id'] == 'original-source-id'
    assert len(result['confirmed_attributes']) == 1
    assert not result['confirmed_edges']
    assert own['validation']['context_evidence']['text'] == 'Amendment no.: CTR-2025-042-A1'


def test_software_version_cannot_replace_own_document_version():
    source = 'AGREEMENT\nDocument version: 1.0\nSupported database: PostgreSQL 18\n'
    result = run(source, ('document_version', '1.0', 0), ('document_version', '18', 0))
    assert [c['status'] for c in result['candidates']] == ['confirmed', 'rejected']


def test_competing_explicit_versions_stay_conflict_without_choosing_the_largest():
    source = 'AGREEMENT\nDocument version: 1.0\nDocument version: 2.0\n'
    result = run(source, ('document_version', '1.0', 0), ('document_version', '2.0', 0))
    assert {c['status'] for c in result['candidates']} == {'conflict'}
    assert not result['confirmed_attributes']


def test_repeated_same_value_is_not_a_conflict():
    source = 'AGREEMENT\nDocument version: 1.0\nDocument version: 1.0\n'
    result = run(source, ('document_version', '1.0', 0), ('document_version', '1.0', 1))
    assert all(c['status'] == 'confirmed' for c in result['candidates'])


@pytest.mark.parametrize('source', [
    'Email from a colleague\nDocument version: 1.0\n',
    'AGREEMENT\n1. REFERENCED DOCUMENT\nDocument version: 1.0\n',
    'AGREEMENT\nbetween\nCompany A and Company B\nDocument version: 1.0\n',
    'AGREEMENT\n> Document version: 1.0\n',
    'AGREEMENT\nDocument version: 1.0 or 2.0\n',
])
def test_non_own_or_ambiguous_context_never_confirms(source):
    result = run(source, ('document_version', '1.0', 0))
    assert not result['confirmed_attributes']


def test_signature_and_clause_effective_date_remain_different_with_no_documentwide_projection():
    source = 'AMENDMENT\nDate of signature: 2025-06-10\n1. CHANGES\nWith effect from 2025-07-01 the capacity increases.\n'
    result = run(source, ('effective_date', '2025-06-10', 0), ('effective_date', '2025-07-01', 0))
    signature, effective = result['candidates']
    assert signature['status'] == 'rejected'
    assert signature['temporal_role'] == 'signature'
    assert effective['status'] == 'candidate'
    assert effective['temporal_role'] == 'effective'
    assert effective['normalized_value'] == '2025-07-01'
    assert effective['subject'] is None and effective['scope'] is None
    assert not result['confirmed_attributes']


def test_explicit_document_date_can_confirm_with_precise_scope():
    source = 'AGREEMENT\nDocument effective date: 2025-07-01\n'
    result = run(source, ('effective_date', '2025-07-01', 0))
    value = result['confirmed_attributes'][0]
    assert value['precision'] == 'day'
    assert value['scope'] == {'kind': 'whole_document'}


def test_partial_date_does_not_gain_a_day():
    source = 'AGREEMENT\nDocument effective date: 2025-07\n'
    result = run(source, ('effective_date', '2025-07', 0))
    value = result['candidates'][0]
    assert value['normalized_value'] == '2025-07'
    assert value['precision'] == 'month'


def test_conditional_date_is_not_confirmed():
    source = 'AGREEMENT\nDocument effective date: 2025-07-01 subject to approval\n'
    result = run(source, ('effective_date', '2025-07-01', 0))
    assert not result['confirmed_attributes']


def test_invalid_iso_date_is_rejected_and_missing_end_stays_unknown():
    source = 'AGREEMENT\nDocument effective date: 2025-02-30\n'
    result = run(source, ('effective_date', '2025-02-30', 0))
    assert result['candidates'][0]['status'] == 'rejected'
    assert not any(c['field'] == 'expiration_date' for c in result['candidates'])


def test_party_mention_needs_contract_resolution_and_signatory_does_not_become_customer():
    source = ('AGREEMENT\nbetween\nSupplier One ("Supplier")\nand\nBuyer Two ("Customer")\n'
              'Reference customer: Third Company\nSIGNATURES\nFor Buyer Two:\n'
              'Alex Example, Director signed 2025-06-10\n')
    result = run(source, ('customer_name', 'Supplier One', 0), ('customer_name', 'Buyer Two', 0),
                 ('customer_name', 'Third Company', 0), ('customer_name', 'Alex Example', 0))
    supplier, buyer, reference, signatory = result['candidates']
    assert supplier['status'] == reference['status'] == 'rejected'
    assert buyer['role'] == 'customer'
    assert buyer['status'] == 'candidate'
    assert buyer['scope'] is None
    assert signatory['status'] == 'candidate'
    assert 'field_meaning' in signatory['validation']['pending']
    assert not result['confirmed_attributes']


def test_contract_roles_are_not_merged_across_parallel_contracts():
    source = 'AGREEMENT\nCustomer: Buyer A\n1. ANOTHER CONTRACT\nCustomer: Buyer B\n'
    result = run(source, ('customer_name', 'Buyer A', 0), ('customer_name', 'Buyer B', 0))
    assert all(c['status'] == 'candidate' for c in result['candidates'])
    assert all(c['subject'] is None for c in result['candidates'])
    assert not result['confirmed_attributes']


def test_underlying_contract_number_is_not_confirmed_as_amendment_identifier():
    source = 'AMENDMENT\nContract no.: BASE-42\nAmendment no.: BASE-42-A1\n'
    result = run(source, ('document_identifier', 'BASE-42', 0),
                 ('document_identifier', 'BASE-42-A1', 0))
    assert result['candidates'][0]['status'] == 'candidate'
    assert result['candidates'][1]['status'] == 'confirmed'


def test_missed_competing_version_in_source_still_blocks_confirmation():
    source = 'AGREEMENT\nDocument version: 1.0\nDocument version: 2.0\n'
    result = run(source, ('document_version', '1.0', 0))
    assert result['candidates'][0]['status'] == 'conflict'
    assert not result['confirmed_attributes']
    assert len(result['candidates'][0]['validation']['competing_evidence']) == 2


def test_missed_competing_date_in_source_still_blocks_confirmation():
    source = 'AGREEMENT\nDocument effective date: 2025-07-01\nDocument effective date: 2025-08-01\n'
    result = run(source, ('effective_date', '2025-07-01', 0))
    assert result['candidates'][0]['status'] == 'conflict'
    assert not result['confirmed_attributes']
