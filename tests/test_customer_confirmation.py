import json

import pytest

from wipro.candidate_postprocess import CUSTOMER_BILL_TO, DOCUMENT_CATEGORY, FIELD_CONTEXT_V2, apply
from wipro.customer_confirmation import issuer
from wipro.extraction import build_candidates_from_entities

RULES = (FIELD_CONTEXT_V2, DOCUMENT_CATEGORY, CUSTOMER_BILL_TO)


def invoice(issued_by, bill_to):
    return ('INVOICE\n\n'
            'Invoice no.: RWI-2025-00311\n'
            'Contract: RWC-MSA-2025-0614\n\n'
            f'Issued by: {issued_by}\n'
            f'Bill to: {bill_to}\n\n'
            '| Monthly committed spend | USD 31,200 |\n')


def ent(text, value, label=None, nth=0):
    start = -1
    for _ in range(nth + 1):
        start = text.index(value, start + 1)
    out = {'text': value, 'start': start, 'end': start + len(value), 'confidence': 1.0}
    if label:
        out['label'] = label
    return out


def run(text, customers, label='invoice', rules=RULES, source_type='google_drive'):
    entities = {'document_type': [ent(text, 'INVOICE', label)],
                'customer_name': [ent(text, value) for value in customers]}
    row = build_candidates_from_entities(text, 'd1', entities, tuple(entities), validate=False)
    return apply(row, text, rules=rules, source_type=source_type)


def customers(row):
    return [(c['raw_value'], c['status']) for c in row['candidates'] if c['field'] == 'customer_name']


def outcome(row):
    return row['postprocess']['stats']['customer-bill-to-v1']


def test_billed_party_of_an_own_invoice_is_the_confirmed_customer():
    text = invoice('Redwood Inference, Inc.', 'Corvina Bank')
    out = run(text, ['Corvina Bank'])
    assert customers(out) == [('Corvina Bank', 'confirmed')]
    [c] = [c for c in out['confirmed_attributes'] if c['field'] == 'customer_name']
    assert (c['normalized_value'], c['role']) == ('Corvina Bank', 'customer')
    assert c['subject'] == {'kind': 'document', 'doc_id': 'd1'} and c['scope'] == {'kind': 'whole_document'}
    assert c['validation']['rule'] == 'customer-bill-to-v1' and c['validation']['pending'] == []
    assert c['validation']['issuer'] == 'Redwood Inference, Inc.'
    assert c['validation']['context_evidence']['text'] == 'Bill to: Corvina Bank'
    assert outcome(out) == {'confirmed': 1}


def test_supplier_invoice_to_the_own_organisation_is_left_alone():
    for supplier in ('Limmatblick Immobilien AG', 'Orrery Labs', 'Cobaltline Networks, Inc.'):
        text = invoice(supplier, 'Redwood Inference, Inc.')
        out = run(text, ['Redwood Inference, Inc.'])
        assert customers(out) == [('Redwood Inference, Inc.', 'candidate')]
        assert outcome(out) == {'issuer_not_own': 1}


def test_own_subsidiary_counts_as_own_issuer_but_never_as_customer():
    text = invoice('Redwood Inference GmbH', 'Redwood Inference, Inc.')
    out = run(text, ['Redwood Inference, Inc.'])
    assert outcome(out) == {'billed_own': 1}


def test_only_invoices_with_a_confirmed_category_qualify():
    text = invoice('Redwood Inference, Inc.', 'Corvina Bank')
    order = run(text, ['Corvina Bank'], label='order_form')   # heading INVOICE does not name an order form
    assert customers(order) == [('Corvina Bank', 'candidate')] and outcome(order) == {'no_invoice': 1}
    chat = run(text, ['Corvina Bank'], source_type='slack')
    assert outcome(chat) == {'no_invoice': 1}


def test_value_must_be_the_bill_to_line_and_mentions_elsewhere_do_not_count():
    text = invoice('Redwood Inference, Inc.', 'Corvina Bank') + 'Corvina Bank asked for a PO number.\n'
    out = run(text, ['Corvina Bank'], )
    assert customers(out) == [('Corvina Bank', 'confirmed')]
    only_body = build_candidates_from_entities(
        text, 'd1', {'document_type': [ent(text, 'INVOICE', 'invoice')],
                     'customer_name': [ent(text, 'Corvina Bank', nth=1)]},
        ('document_type', 'customer_name'), validate=False)
    out = apply(only_body, text, rules=RULES, source_type='google_drive')
    assert customers(out) == [('Corvina Bank', 'candidate')] and outcome(out) == {'no_bill_to': 1}


def test_two_issuers_or_a_different_confirmed_customer_block_the_rule():
    text = invoice('Redwood Inference, Inc.', 'Corvina Bank').replace('Bill to:', 'From: Orrery Labs\nBill to:')
    assert issuer(text) is None
    out = run(text, ['Corvina Bank'])
    assert outcome(out) == {'issuer_not_own': 1}
    party = invoice('Redwood Inference, Inc.', 'Corvina Bank') + '\nHalvorsen Freight AS ("Customer")\n'
    out = run(party, ['Corvina Bank', 'Halvorsen Freight AS'])
    assert customers(out) == [('Corvina Bank', 'candidate'), ('Halvorsen Freight AS', 'confirmed')]
    assert outcome(out) == {'other_customer': 1}


def test_rule_needs_the_category_rule():
    text = invoice('Redwood Inference, Inc.', 'Corvina Bank')
    with pytest.raises(ValueError, match='needs document-category-v1'):
        run(text, ['Corvina Bank'], rules=(FIELD_CONTEXT_V2, CUSTOMER_BILL_TO))


def test_customer_confirmation_passes_the_jsonb_import_checks(tmp_path):
    from wipro.config import text_hash
    from wipro.extraction_import import ExtractionRun
    text = invoice('Redwood Inference, Inc.', 'Corvina Bank')
    out = run(text, ['Corvina Bank'])
    path = tmp_path / 'candidates.jsonl'
    path.write_bytes((json.dumps(out) + '\n').encode('utf-8'))
    path.with_suffix('.manifest.json').write_text(json.dumps(
        {'method': 'slm', 'model': 'test-model', 'model_digest': 'rev',
         'output_sha256': text_hash(path.read_bytes().decode('utf-8'))}), encoding='utf-8', newline='')
    payload = ExtractionRun.load(path).payload('d1', text, [{'chunk_id': 'c1', 'char_start': 0,
                                                             'char_end': len(text)}])
    fields = sorted(c['field'] for c in payload['attributes']['values'].values())
    assert fields == ['customer_name', 'document_type']
