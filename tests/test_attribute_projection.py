from datetime import date

from wipro.attribute_projection import project


def cand(field, value, status='confirmed'):
    return {'field': field, 'normalized_value': value, 'status': status}


def test_only_confirmed_values_are_projected_and_end_date_is_exclusive():
    out = project([cand('document_type', 'invoice'), cand('document_identifier', 'INV-1'),
                   cand('document_version', '1.0', 'candidate'), cand('effective_date', '2025-08-01'),
                   cand('expiration_date', '2027-07-31')])
    assert out == {'document_type': 'invoice', 'document_identifier': 'INV-1', 'document_version': None,
                   'valid_from': date(2025, 8, 1), 'valid_to': date(2027, 8, 1),
                   'validity_status': 'confirmed'}


def test_duplicate_confirmations_of_one_value_project_once():
    out = project([cand('document_type', 'chat_thread'), cand('document_type', 'chat_thread')])
    assert out['document_type'] == 'chat_thread' and out['validity_status'] == 'unknown'


def test_competing_values_and_conflict_status_project_nothing():
    assert project([cand('document_identifier', 'A'), cand('document_identifier', 'B')])['document_identifier'] is None
    out = project([cand('effective_date', '2026-01-01'), cand('effective_date', '2026-02-01', 'conflict')])
    assert (out['valid_from'], out['valid_to'], out['validity_status']) == (None, None, 'conflict')


def test_inverted_interval_is_a_conflict_and_one_sided_interval_is_confirmed():
    inverted = project([cand('effective_date', '2027-01-01'), cand('expiration_date', '2026-12-31')])
    assert inverted['validity_status'] == 'conflict' and inverted['valid_from'] is None
    open_end = project([cand('effective_date', '2026-01-01')])
    assert (open_end['valid_from'], open_end['valid_to'], open_end['validity_status']) == \
        (date(2026, 1, 1), None, 'confirmed')


def test_empty_document_stays_unknown():
    assert project([]) == {'document_type': None, 'document_identifier': None, 'document_version': None,
                           'valid_from': None, 'valid_to': None, 'validity_status': 'unknown'}
