from wipro.candidate_postprocess import FIELD_CONTEXT_V2, apply
from wipro.extraction import build_candidates_from_entities
from wipro.field_confirmation import confirm_fields

CONTRACT = ('MASTER SERVICES AGREEMENT\n'
            'Contract no.: RWC-MSA-2025-0731\n'
            'Version 1.0 – executed copy\n\n'
            'between\n\n'
            'Redwood Inference, Inc. ("Provider")\n'
            'and\n'
            'Halvorsen Freight AS ("Customer")\n\n'
            '2.1 This agreement takes effect on 2025-08-01 and ends on 2027-07-31.\n')
AMENDMENT = ('AMENDMENT No. 1\n'
             'to the Model License Agreement\n'
             'Contract no.: ORL-LIC-2025-04\n'
             'Amendment no.: ORL-LIC-2025-04-A1\n\n'
             '1.1 With effect from 2026-01-01 the following terms apply:\n'
             '1.3 The term is not affected and ends on 2027-05-31.\n')


def ent(text, value, nth=0, label=None):
    start = -1
    for _ in range(nth + 1):
        start = text.index(value, start + 1)
    out = {'text': value, 'start': start, 'end': start + len(value), 'confidence': 1.0}
    if label:
        out['label'] = label
    return out


def run(text, entities, source_type='google_drive'):
    row = build_candidates_from_entities(text, 'd1', entities, tuple(entities), validate=False)
    return apply(row, text, rules=(FIELD_CONTEXT_V2,), source_type=source_type)


def status(row, field):
    return [(c['raw_value'], c['status']) for c in row['candidates'] if c['field'] == field]


def test_contract_header_party_and_validity_are_confirmed_with_complete_validation():
    out = run(CONTRACT, {
        'document_identifier': [ent(CONTRACT, 'RWC-MSA-2025-0731')],
        'document_version': [ent(CONTRACT, '1.0')],
        'customer_name': [ent(CONTRACT, 'Halvorsen Freight AS')],
        'effective_date': [ent(CONTRACT, '2025-08-01')],
        'expiration_date': [ent(CONTRACT, '2027-07-31')],
        'document_type': [ent(CONTRACT, 'MASTER SERVICES AGREEMENT', label='master_services_agreement')]})
    assert all(c['status'] == 'confirmed' for c in out['candidates'])
    assert out['confirmed_attributes'] == out['candidates']
    for c in out['candidates']:
        assert c['validation']['rule'] == 'field-context-v2' and c['validation']['pending'] == []
        assert c['subject'] == {'kind': 'document', 'doc_id': 'd1'}
        assert c['scope'] == {'kind': 'whole_document'} and c['normalized_value'] is not None
    assert {c['field']: c['normalized_value'] for c in out['candidates']}['document_type'] == 'master_services_agreement'


def test_amendment_keeps_underlying_contract_and_unaffected_term_as_candidates():
    out = run(AMENDMENT, {
        'document_identifier': [ent(AMENDMENT, 'ORL-LIC-2025-04'), ent(AMENDMENT, 'ORL-LIC-2025-04-A1')],
        'effective_date': [ent(AMENDMENT, '2026-01-01')],
        'expiration_date': [ent(AMENDMENT, '2027-05-31')]})
    assert status(out, 'document_identifier') == [('ORL-LIC-2025-04', 'candidate'),
                                                   ('ORL-LIC-2025-04-A1', 'confirmed')]
    assert status(out, 'effective_date') == [('2026-01-01', 'confirmed')]
    assert status(out, 'expiration_date') == [('2027-05-31', 'candidate')]


def test_proposals_drafts_and_body_dates_are_not_confirmed():
    draft = 'Status: DRAFT – not binding – Version 0.2\n\n1.1 With effect from 2026-02-01 the terms apply.\n'
    proposed = 'AMENDMENT No. 2\n\n1. Proposed with effect from 2026-08-01: new price\n'
    chat = 'maya: the new price is effective 2026-03-01 for everyone\n'
    assert status(run(draft, {'effective_date': [ent(draft, '2026-02-01')]}), 'effective_date')[0][1] == 'candidate'
    assert status(run(proposed, {'effective_date': [ent(proposed, '2026-08-01')]}), 'effective_date')[0][1] == 'candidate'
    assert status(run(chat, {'effective_date': [ent(chat, '2026-03-01')]}, 'slack'), 'effective_date')[0][1] == 'candidate'


def test_customer_needs_a_quoted_party_definition_not_a_chat_speaker_or_bill_to():
    text = ('INVOICE\nBill to: Redwood Inference, Inc.\n\nmaya (customer): thanks\n'
            'Corvina Bank ("Customer")\n')
    out = run(text, {'customer_name': [ent(text, 'Redwood Inference, Inc.'), ent(text, 'maya'),
                                       ent(text, 'Corvina Bank')]})
    assert status(out, 'customer_name') == [('Redwood Inference, Inc.', 'candidate'), ('maya', 'candidate'),
                                            ('Corvina Bank', 'confirmed')]


def test_document_type_needs_one_label_compatible_with_the_source():
    text = 'Hey team, quick update on the rollout.\n'
    evidence = ent(text, 'Hey team')
    wiki = run(text, {'document_type': [{**evidence, 'label': 'wiki_page'}]}, 'slack')
    chat = run(text, {'document_type': [{**evidence, 'label': 'chat_thread'}]}, 'slack')
    unknown = run(text, {'document_type': [{**evidence, 'label': 'chat_thread'}]}, None)
    assert status(wiki, 'document_type')[0][1] == 'candidate'
    assert status(chat, 'document_type')[0][1] == 'confirmed'
    assert status(unknown, 'document_type')[0][1] == 'candidate'
    drive_chat = run(text, {'document_type': [{**evidence, 'label': 'chat_thread'}]}, 'google_drive')
    assert status(drive_chat, 'document_type')[0][1] == 'candidate'


def test_two_labels_in_one_document_confirm_no_type():
    text = 'Line one\nLine two\n'
    out = run(text, {'document_type': [{**ent(text, 'Line one'), 'label': 'wiki_page'},
                                       {**ent(text, 'Line two'), 'label': 'meeting_transcript'}]})
    assert {s for _, s in status(out, 'document_type')} == {'candidate'}


def test_competing_confirmed_values_become_conflict_and_rejected_stay_rejected():
    text = 'INVOICE\nInvoice no.: INV-1\nInvoice no.: INV-2\n'
    out = run(text, {'document_identifier': [ent(text, 'INV-1'), ent(text, 'INV-2')]})
    assert status(out, 'document_identifier') == [('INV-1', 'conflict'), ('INV-2', 'conflict')]
    assert out['confirmed_attributes'] == []
    assert out['postprocess']['stats']['field-context-v2']['conflict'] == {'document_identifier': 2}
    row = build_candidates_from_entities(text, 'd1', {'document_identifier': [ent(text, 'INV-1')]},
                                         ('document_identifier',), validate=False)
    row['candidates'][0]['status'] = 'rejected'
    candidates, _ = confirm_fields(text, 'd1', row['candidates'])
    assert candidates[0]['status'] == 'rejected'


def test_issue_key_at_ticket_start_is_confirmed_only_for_ticket_sources():
    text = 'description:\nFIN-2264 – invoice check, November\n'
    jira = run(text, {'document_identifier': [ent(text, 'FIN-2264')]}, 'jira')
    slack = run(text, {'document_identifier': [ent(text, 'FIN-2264')]}, 'slack')
    assert status(jira, 'document_identifier')[0][1] == 'confirmed'
    assert status(slack, 'document_identifier')[0][1] == 'candidate'


def test_v2_confirmations_pass_the_jsonb_import_checks(tmp_path):
    import json
    from wipro.config import text_hash
    from wipro.extraction_import import ExtractionRun
    out = run(CONTRACT, {'document_identifier': [ent(CONTRACT, 'RWC-MSA-2025-0731')],
                         'effective_date': [ent(CONTRACT, '2025-08-01')]})
    path = tmp_path / 'candidates.jsonl'
    path.write_text(json.dumps(out) + '\n', encoding='utf-8', newline='')
    path.with_suffix('.manifest.json').write_text(json.dumps(
        {'method': 'slm', 'model': 'test-model', 'model_digest': 'rev', 'output_sha256': text_hash(path.read_text(encoding='utf-8'))}), encoding='utf-8', newline='')
    payload = ExtractionRun.load(path).payload('d1', CONTRACT, [{'chunk_id': 'c1', 'char_start': 0,
                                                                 'char_end': len(CONTRACT)}])
    assert {c['field'] for c in payload['attributes']['values'].values()} == {'document_identifier', 'effective_date'}
