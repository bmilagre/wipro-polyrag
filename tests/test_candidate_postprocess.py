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
