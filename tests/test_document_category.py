import json
from pathlib import Path

import pytest

from wipro.attribute_projection import project
from wipro.candidate_postprocess import DOCUMENT_CATEGORY, FIELD_CONTEXT_V2, apply
from wipro.document_category import (CATEGORIES, CATEGORY_FORMS, CATEGORY_TERMS, FORM_LABELS, FORMS, SOURCE_FORM,
                                     confirm_category, document_form, heading_line)
from wipro.extraction import build_candidates_from_entities

INVOICE = ('INVOICE\n'
           'Invoice no.: RWI-2026-00020\n'
           'Bill to: Halvorsen Freight AS\n\n'
           'Amount due: 1200 USD\n')
CHAT = 'maya: the invoice for Acme is out, can someone check the order form?\n'
BACKSLASH_N = '\\n'   # the two characters backslash and n, as in some exported texts


def ent(text, value, label=None, located=True, nth=0):
    start = None
    if located:
        start = -1
        for _ in range(nth + 1):
            start = text.index(value, start + 1)
    out = {'text': value, 'start': start, 'end': None if start is None else start + len(value), 'confidence': 1.0}
    if label:
        out['label'] = label
    return out


def run(text, entities, source_type, rules=(DOCUMENT_CATEGORY, FIELD_CONTEXT_V2)):
    row = build_candidates_from_entities(text, 'd1', entities, tuple(entities), validate=False)
    return apply(row, text, rules=rules, source_type=source_type)


def types(row):
    return [(c.get('label'), c['status']) for c in row['candidates'] if c['field'] == 'document_type']


def outcome(row):
    return row['postprocess']['stats']['document-category-v1']


def test_every_label_is_either_a_form_or_a_category():
    pack = Path(__file__).parents[1] / 'docs/manifeste/document-type-labels-e24-v2.txt'
    labels = {line.strip() for line in pack.read_text(encoding='utf-8').splitlines() if line.strip()}
    assert labels == set(FORM_LABELS) | set(CATEGORIES)
    assert not set(FORM_LABELS) & set(CATEGORIES)
    assert set(FORM_LABELS.values()) | {'file'} == set(FORMS) == set(SOURCE_FORM.values())
    assert CATEGORY_FORMS <= set(FORMS)
    assert set(CATEGORY_TERMS) == set(CATEGORIES)


def test_form_follows_the_source_system_and_finance_tickets_are_issue_tickets():
    assert document_form('slack') == 'chat_thread'
    assert document_form('jira') == document_form('linear') == 'issue_ticket'
    assert document_form('google_drive') == 'file'
    assert document_form('unknown') is None and document_form(None) is None
    assert FORM_LABELS['finance_ticket'] == 'issue_ticket'


def test_file_with_a_self_designating_heading_is_confirmed_with_complete_validation():
    out = run(INVOICE, {'document_type': [ent(INVOICE, 'INVOICE', 'invoice')]}, 'google_drive')
    [c] = [c for c in out['candidates'] if c['field'] == 'document_type']
    assert (c['status'], c['normalized_value']) == ('confirmed', 'invoice')
    assert c['subject'] == {'kind': 'document', 'doc_id': 'd1'} and c['scope'] == {'kind': 'whole_document'}
    assert c['validation']['rule'] == 'document-category-v1' and c['validation']['pending'] == []
    assert c['validation']['document_form'] == 'file' and c['validation']['heading'] == 'INVOICE'
    assert outcome(out) == {'confirmed': 1}


def test_label_only_window_does_not_block_a_heading_in_another_window():
    # One window copied only the label (rejected by the span check), another the heading.
    out = run(INVOICE, {'document_type': [ent(INVOICE, 'invoice', 'invoice', located=False),
                                          ent(INVOICE, 'INVOICE', 'invoice')]}, 'google_drive')
    assert types(out) == [('invoice', 'rejected'), ('invoice', 'confirmed')]


def test_field_label_is_no_heading_and_the_earliest_heading_is_confirmed_once():
    text = 'INVOICE\nInvoice no.: RWI-1\n\nInvoice\n'
    label_start = text.index('Invoice no.')
    assert heading_line(text, label_start, label_start + len('Invoice no.')) is None
    out = run(text, {'document_type': [ent(text, 'Invoice no.:', 'invoice'), ent(text, 'INVOICE', 'invoice'),
                                       ent(text, 'Invoice', 'invoice', nth=1)]}, 'google_drive')
    confirmed = [c for c in out['candidates'] if c['status'] == 'confirmed']
    assert [c['evidence']['start'] for c in confirmed] == [0]
    assert confirmed[0]['validation']['category_votes'] == 3


def test_form_labels_are_no_category_and_are_never_confirmed():
    out = run(CHAT, {'document_type': [ent(CHAT, 'maya', 'chat_thread')]}, 'slack')
    assert types(out) == [('chat_thread', 'candidate')]
    assert outcome(out) == {'no_category_label': 1}
    assert project(out['candidates'], 'slack')['document_type'] is None
    assert project(out['candidates'], 'slack')['document_form'] == 'chat_thread'


def test_chat_ticket_or_wiki_page_about_an_invoice_has_no_category():
    for source in ('slack', 'confluence', 'jira', 'hubspot', 'github', 'fireflies', 'linear'):
        out = run(CHAT, {'document_type': [ent(CHAT, 'invoice', 'invoice')]}, source)
        assert types(out) == [('invoice', 'candidate')], source
        assert outcome(out) == {'form_without_category': 1}


def test_email_can_itself_be_a_business_document_but_a_subject_line_is_no_heading():
    text = ('Subject: Invoice correction RWI-2026-00020\n\n'
            'INVOICE CORRECTION No. RWI-2026-00020-C1\n'
            'Please find the corrected amount below.\n')
    out = run(text, {'document_type': [ent(text, 'Invoice correction', 'invoice_correction'),
                                       ent(text, 'INVOICE CORRECTION', 'invoice_correction'),
                                       ent(text, 'Subject:', 'email_thread')]}, 'gmail')
    assert types(out) == [('invoice_correction', 'candidate'), ('invoice_correction', 'confirmed'),
                          ('email_thread', 'candidate')]
    assert [c['evidence']['start'] for c in out['confirmed_attributes']] == [text.index('INVOICE CORRECTION')]
    assert project(out['candidates'], 'gmail') == {
        'document_form': 'email_thread', 'document_type': 'invoice_correction', 'document_identifier': None,
        'document_version': None, 'valid_from': None, 'valid_to': None, 'validity_status': 'unknown'}
    only_subject = run(text, {'document_type': [ent(text, 'Invoice correction', 'invoice_correction')]}, 'gmail')
    assert outcome(only_subject) == {'no_heading': 1}


def test_email_about_an_order_form_is_no_order_form():
    text = ('["From: a@x.com' + BACKSLASH_N + 'Subject: Order form redline' + BACKSLASH_N + BACKSLASH_N +
            'Hi, the order form needs a liability cap.')
    out = run(text, {'document_type': [ent(text, 'Order form', 'order_form'),
                                       ent(text, 'order form', 'order_form')]}, 'gmail')
    assert {s for _, s in types(out)} == {'candidate'}
    assert outcome(out) == {'no_heading': 1}


def test_heading_must_name_the_category_itself():
    annex = 'summary:' + BACKSLASH_N + 'Short-form Vendor Security Commitment Annex' + BACKSLASH_N + 'Controls.'
    out = run(annex, {'document_type': [ent(annex, 'Short-form Vendor Security Commitment Annex',
                                            'model_license_agreement')]}, 'google_drive')
    assert outcome(out) == {'no_heading': 1}
    addendum = 'Helio Health, Inc.\nAddendum to Master Services Agreement  Log Retention\n\n1. Definitions\n'
    out = run(addendum, {'document_type': [ent(addendum, 'Addendum to Master Services Agreement', 'amendment')]},
              'google_drive')
    assert out['confirmed_attributes'][0]['normalized_value'] == 'amendment'


def test_field_line_and_word_parts_are_no_self_designation():
    text = 'Invoice No.: RWI-1\nPlease review\n'
    assert heading_line(text, 0, 7) is None   # evidence `Invoice` on a field line
    please = 'Please review the attached notes\n'
    out = run(please, {'document_type': [ent(please, 'Please review the attached notes', 'lease_agreement')]},
              'google_drive')
    assert outcome(out) == {'no_heading': 1}
    incorrect = 'Incorrect totals reported\n'
    out = run(incorrect, {'document_type': [ent(incorrect, 'Incorrect totals reported', 'invoice_correction')]},
              'google_drive')
    assert outcome(out) == {'no_heading': 1}


def test_heading_line_handles_exported_line_breaks_mail_fields_and_late_positions():
    exported = '["INVOICE' + BACKSLASH_N + 'Invoice no.: 1'
    assert heading_line(exported, 2, 9) == 'INVOICE'
    mail = 'Subject: INVOICE 42\n'
    assert heading_line(mail, 9, 16) is None
    late = 'Notes\n' + 'x' * 700 + '\nINVOICE\n'
    assert heading_line(late, late.index('INVOICE'), late.index('INVOICE') + 7) is None
    long_line = 'INVOICE ' + 'y' * 100 + '\n'
    assert heading_line(long_line, 0, 7) is None


def test_two_categories_or_unknown_source_or_missing_evidence_confirm_nothing():
    text = 'ORDER FORM No. 01\nINVOICE\n'
    two = run(text, {'document_type': [ent(text, 'ORDER FORM', 'order_form'),
                                       ent(text, 'INVOICE', 'invoice')]}, 'google_drive')
    assert {s for _, s in types(two)} == {'candidate'}
    assert outcome(two) == {'ambiguous': 1}
    unknown = run(INVOICE, {'document_type': [ent(INVOICE, 'INVOICE', 'invoice')]}, None)
    assert outcome(unknown) == {'unknown_source': 1}
    spanless = run(INVOICE, {'document_type': [ent(INVOICE, 'invoice', 'invoice', located=False)]}, 'google_drive')
    assert types(spanless) == [('invoice', 'rejected')]
    assert outcome(spanless) == {'no_heading': 1}


def test_v2_still_confirms_the_other_fields_but_not_the_type():
    out = run(INVOICE, {'document_type': [ent(INVOICE, 'INVOICE', 'invoice')],
                        'document_identifier': [ent(INVOICE, 'RWI-2026-00020')]}, 'google_drive')
    stats = out['postprocess']['stats']
    assert stats['field-context-v2']['confirmed'] == {'document_identifier': 1}
    assert {c['validation']['rule'] for c in out['confirmed_attributes']} == {'document-category-v1',
                                                                               'field-context-v2'}
    # v2 alone keeps its original document_type rule.
    chat_v2 = run(CHAT, {'document_type': [ent(CHAT, 'maya', 'chat_thread')]}, 'slack', rules=(FIELD_CONTEXT_V2,))
    assert types(chat_v2) == [('chat_thread', 'confirmed')]


def test_rule_refuses_already_decided_types():
    out = run(CHAT, {'document_type': [ent(CHAT, 'maya', 'chat_thread')]}, 'slack', rules=(FIELD_CONTEXT_V2,))
    with pytest.raises(ValueError, match='already decided'):
        confirm_category(CHAT, 'd1', out['candidates'], 'slack')


def test_category_confirmation_passes_the_jsonb_import_checks(tmp_path):
    from wipro.config import text_hash
    from wipro.extraction_import import ExtractionRun
    out = run(INVOICE, {'document_type': [ent(INVOICE, 'invoice', 'invoice', located=False),
                                          ent(INVOICE, 'INVOICE', 'invoice')]}, 'google_drive')
    path = tmp_path / 'candidates.jsonl'
    path.write_bytes((json.dumps(out) + '\n').encode('utf-8'))
    path.with_suffix('.manifest.json').write_text(json.dumps(
        {'method': 'slm', 'model': 'test-model', 'model_digest': 'rev',
         'output_sha256': text_hash(path.read_bytes().decode('utf-8'))}), encoding='utf-8', newline='')
    payload = ExtractionRun.load(path).payload('d1', INVOICE, [{'chunk_id': 'c1', 'char_start': 0,
                                                                'char_end': len(INVOICE)}])
    [value] = payload['attributes']['values'].values()
    assert (value['field'], value['normalized_value']) == ('document_type', 'invoice')
