from hashlib import sha256

import pytest

from wipro.candidate_postprocess import ROLE_CONTEXT, SUPERSEDES_TRIGGER, apply
from wipro.extraction import build_candidates_from_entities

TEXT = ('INVOICE\nIssued by: Redwood Inference, Inc.\nBill to: Corvina Bank\n\n'
        'Contact: Odile Marchetti\nThis order supersedes Service Order 1.\n\n1.3 Fees\n'
        'See Order Form OF-1 for details. Corvina Bank pays monthly.')


def ent(text, field_text, score=0.9, nth=0):
    start = -1
    for _ in range(nth + 1):
        start = TEXT.index(field_text, start + 1)
    return {'text': field_text, 'start': start, 'end': start + len(field_text), 'confidence': score}


def row(entities):
    fields = tuple(entities)
    return build_candidates_from_entities(TEXT, 'd1', entities, fields, validate=False)


def values(r, field):
    return [c['raw_value'] for c in r['candidates'] if c['field'] == field]


def test_role_context_relabels_marked_organization_and_drops_unmarked_person():
    r = row({'organization_name': [ent(TEXT, 'Redwood Inference, Inc.'), ent(TEXT, 'Corvina Bank')],
             'customer_name': [ent(TEXT, 'Odile Marchetti')]})
    out = apply(r, TEXT, rules=(ROLE_CONTEXT,))
    assert values(out, 'customer_name') == ['Corvina Bank']
    assert values(out, 'organization_name') == ['Redwood Inference, Inc.', 'Corvina Bank']
    assert out['postprocess']['stats'][ROLE_CONTEXT]['dropped_customer'] == 1


def test_role_context_keeps_unmarked_customer_if_name_is_marked_elsewhere():
    r = row({'organization_name': [ent(TEXT, 'Corvina Bank')],
             'customer_name': [ent(TEXT, 'Corvina Bank', nth=1)]})
    out = apply(r, TEXT, rules=(ROLE_CONTEXT,))
    assert len(values(out, 'customer_name')) == 2


def test_supersedes_trigger_keeps_cued_span_cut_at_line_break_and_drops_uncued():
    span = 'Service Order 1.\n\n1.3'
    r = row({'supersedes_reference': [ent(TEXT, span), ent(TEXT, 'Order Form OF-1')]})
    out = apply(r, TEXT, rules=(SUPERSEDES_TRIGGER,))
    kept = [c for c in out['candidates'] if c['field'] == 'supersedes_reference']
    assert [c['raw_value'] for c in kept] == ['Service Order 1']
    assert TEXT[kept[0]['evidence']['start']:kept[0]['evidence']['end']] == 'Service Order 1'


def test_field_thresholds_drop_low_scores_per_field_only():
    r = row({'organization_name': [ent(TEXT, 'Corvina Bank', score=0.6)],
             'customer_name': [ent(TEXT, 'Odile Marchetti', score=0.6)]})
    out = apply(r, TEXT, thresholds={'organization_name': 0.7})
    assert values(out, 'organization_name') == []
    assert values(out, 'customer_name') == ['Odile Marchetti']


def test_apply_checks_text_hash_and_rule_names():
    r = row({'organization_name': [ent(TEXT, 'Corvina Bank')]})
    with pytest.raises(ValueError):
        apply(r, TEXT + 'x')
    with pytest.raises(ValueError):
        apply(r, TEXT, rules=('nope',))
    assert r['text_sha256'] == sha256(TEXT.encode()).hexdigest()


DATES = ('INVOICE\nInvoice date: 2026-06-03\nDate: 2026-06-04\n'
         '1.1 With effect from 2026-07-01 the fee changes.\n'
         'Proposed with effect from 2026-08-01.\n'
         'This agreement takes effect on 2026-01-01 and ends on 2027-12-31.\n'
         'Meeting on 2026-09-09.\n')


def date_row(field, values):
    ents = []
    for v in values:
        s = DATES.index(v)
        ents.append({'text': v, 'start': s, 'end': s + len(v), 'confidence': 0.9})
    return build_candidates_from_entities(DATES, 'd2', {field: ents}, (field,), validate=False)


def test_date_role_drops_other_roles_and_proposals_but_keeps_uncued_dates():
    from wipro.candidate_postprocess import DATE_ROLE
    r = date_row('effective_date', ['2026-06-03', '2026-06-04', '2026-07-01', '2026-08-01', '2026-09-09'])
    out = apply(r, DATES, rules=(DATE_ROLE,))
    assert sorted(c['raw_value'] for c in out['candidates']) == ['2026-07-01', '2026-09-09']


def test_date_cue_keeps_only_dates_with_matching_validity_cue():
    from wipro.candidate_postprocess import DATE_CUE
    r = date_row('effective_date', ['2026-06-03', '2026-07-01', '2026-01-01', '2026-09-09'])
    assert sorted(c['raw_value'] for c in apply(r, DATES, rules=(DATE_CUE,))['candidates']) == ['2026-01-01', '2026-07-01']
    r = date_row('expiration_date', ['2027-12-31', '2026-06-03'])
    assert [c['raw_value'] for c in apply(r, DATES, rules=(DATE_CUE,))['candidates']] == ['2027-12-31']


def test_date_rules_are_exclusive():
    from wipro.candidate_postprocess import DATE_CUE, DATE_ROLE
    r = date_row('effective_date', ['2026-07-01'])
    with pytest.raises(ValueError):
        apply(r, DATES, rules=(DATE_ROLE, DATE_CUE))
