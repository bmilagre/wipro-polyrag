import json

import pytest

from wipro.candidate_postprocess import CUSTOMER_BILL_TO, DOCUMENT_CATEGORY, FIELD_CONTEXT_V2, INVOICE_HEADER, apply
from wipro.extraction import build_candidates_from_entities
from wipro.extraction_schema import FIELD_NAMES
from wipro.invoice_header import month_interval

RULES = (FIELD_CONTEXT_V2, DOCUMENT_CATEGORY, CUSTOMER_BILL_TO, INVOICE_HEADER)


def invoice(issuer='Kaldera Cloud Oy', period='January 2026', bill_to='Redwood Inference, Inc.'):
    return ('INVOICE\n\n'
            'Invoice no.: KLD-INV-2026-0007\n'
            'Invoice date: 2026-02-03\n'
            f'Service period: {period}\n'
            'Contract: KLD-RSV-2025-03\n\n'
            f'Issued by: {issuer}\n'
            f'Bill to: {bill_to}\n\n'
            '| Reserved H100 SXM | 256 |\n')


def ent(text, value, label=None):
    start = text.index(value)
    out = {'text': value, 'start': start, 'end': start + len(value), 'confidence': 1.0}
    if label:
        out['label'] = label
    return out


def run(text, entities, source_type='google_drive', rules=RULES):
    entities = {'document_type': [ent(text, 'INVOICE', 'invoice')], **entities}
    row = build_candidates_from_entities(text, 'd1', entities, tuple(entities), validate=False)
    return apply(row, text, rules=rules, source_type=source_type)


def confirmed(row, field):
    return [c for c in row['confirmed_attributes'] if c['field'] == field]


def test_service_period_is_a_half_open_month_interval():
    assert month_interval('January 2026') == '2026-01-01/2026-02-01'
    assert month_interval('December 2025') == '2025-12-01/2026-01-01'
    assert month_interval('Q1 2026') is None and month_interval('January') is None
    assert 'service_period' in FIELD_NAMES


def test_invoice_header_confirms_period_and_issuer_as_supplier():
    text = invoice()
    out = run(text, {})
    [period] = confirmed(out, 'service_period')
    assert (period['raw_value'], period['normalized_value']) == ('January 2026', '2026-01-01/2026-02-01')
    assert period['validation']['rule'] == 'invoice-header-v1' and period['validation']['origin'] == 'rule'
    assert period['subject'] == {'kind': 'document', 'doc_id': 'd1'} and period['scope'] == {'kind': 'whole_document'}
    [supplier] = confirmed(out, 'supplier_name')
    assert (supplier['normalized_value'], supplier['role']) == ('Kaldera Cloud Oy', 'supplier')
    assert supplier['validation']['context_evidence']['text'] == 'Issued by: Kaldera Cloud Oy'
    assert out['postprocess']['stats']['invoice-header-v1'] == {'service_period': 1, 'supplier': 1}


def test_existing_model_candidate_on_the_issuer_line_is_confirmed_not_duplicated():
    text = invoice(issuer='Redwood Inference, Inc.', bill_to='Corvina Bank')
    out = run(text, {'supplier_name': [ent(text, 'Redwood Inference, Inc.')],
                     'customer_name': [ent(text, 'Corvina Bank')]})
    suppliers = [c for c in out['candidates'] if c['field'] == 'supplier_name']
    assert len(suppliers) == 1 and suppliers[0]['status'] == 'confirmed'
    assert 'origin' not in suppliers[0]['validation']
    assert [c['normalized_value'] for c in confirmed(out, 'customer_name')] == ['Corvina Bank']   # E43 unchanged


def test_only_confirmed_invoices_and_single_header_values_count():
    chat = run(invoice(), {}, source_type='slack')
    assert chat['postprocess']['stats']['invoice-header-v1'] == {'no_invoice': 1}
    assert confirmed(chat, 'service_period') == []
    two = invoice().replace('Contract:', 'Service period: February 2026\nContract:')
    out = run(two, {})
    assert confirmed(out, 'service_period') == [] and out['postprocess']['stats']['invoice-header-v1']['no_service_period'] == 1
    quarter = run(invoice(period='Q1 2026'), {})
    assert confirmed(quarter, 'service_period') == []
    body = invoice().replace('Service period: January 2026\n', '') + '\n' * 30 + 'x' * 600 + '\nService period: May 2026\n'
    assert confirmed(run(body, {}), 'service_period') == []


def test_rule_needs_the_category_rule():
    with pytest.raises(ValueError, match='needs document-category-v1'):
        run(invoice(), {}, rules=(FIELD_CONTEXT_V2, INVOICE_HEADER))


def test_derived_candidates_pass_the_jsonb_import_checks(tmp_path):
    from wipro.config import text_hash
    from wipro.extraction_import import ExtractionRun
    text = invoice()
    out = run(text, {})
    path = tmp_path / 'candidates.jsonl'
    path.write_bytes((json.dumps(out) + '\n').encode('utf-8'))
    path.with_suffix('.manifest.json').write_text(json.dumps(
        {'method': 'slm', 'model': 'test-model', 'model_digest': 'rev',
         'output_sha256': text_hash(path.read_bytes().decode('utf-8'))}), encoding='utf-8', newline='')
    payload = ExtractionRun.load(path).payload('d1', text, [{'chunk_id': 'c1', 'char_start': 0, 'char_end': len(text)}])
    fields = sorted(c['field'] for c in payload['attributes']['values'].values())
    assert fields == ['document_type', 'service_period', 'supplier_name']
