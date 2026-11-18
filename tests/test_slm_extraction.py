import json

import httpx
import pytest

from wipro.corpus import Document
from wipro.extraction import extract_document
from wipro.extraction_scoring import score
from wipro.slm_extraction import OllamaSlmExtractor, locate, response_schema, word_windows

TEXT = ('AMENDMENT No. 1\nto the GPU Capacity Reservation Agreement NFC-CRA-2025-0042\n\n'
        'Amendment no.: NFC-CRA-2025-0042-A1\nbetween\nNimbusforge Compute, Inc. ("Supplier")')


def fake_client(answers):
    """httpx client whose /api/chat returns the given JSON objects in order."""
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        answer = answers[len(calls) - 1]
        content = answer if isinstance(answer, str) else json.dumps(answer)
        return httpx.Response(200, json={'message': {'content': content}, 'eval_count': 7})
    client = httpx.Client(base_url='http://ollama', transport=httpx.MockTransport(handler))
    return client, calls


def test_word_windows_cover_text_with_overlap():
    text = ' '.join(f'w{i}' for i in range(10))
    windows = word_windows(text, 4, 1)
    assert [text[s:e].split()[0] for s, e in windows] == ['w0', 'w3', 'w6']
    assert text[windows[-1][0]:windows[-1][1]].split()[-1] == 'w9'
    with pytest.raises(ValueError):
        word_windows(text, 4, 4)


def test_locate_exact_then_tolerant():
    assert locate('Hello  World', 'Hello  World') == (0, 12)
    assert locate('Hello\nWorld', 'hello world') == (0, 11)
    assert locate('Hello World', 'Goodbye') is None


def test_schema_restricts_document_type_labels():
    schema = response_schema(['document_type', 'organization_name'], ['amendment', 'invoice'])
    assert schema['properties']['document_type']['items']['properties']['label']['enum'] == ['amendment', 'invoice']
    assert schema['required'] == ['document_type', 'organization_name']


def test_slm_values_get_source_offsets_and_pass_the_shared_processor():
    client, calls = fake_client([{
        'document_type': [{'label': 'amendment', 'text': 'AMENDMENT No. 1'}],
        'document_identifier': [{'text': 'NFC-CRA-2025-0042-A1'}],
        'organization_name': [{'text': 'nimbusforge compute, inc.'}, {'text': 'Acme Holdings'}],
    }])
    extractor = OllamaSlmExtractor('http://ollama', 'm', label_vocab=['invoice', 'amendment'], client=client)
    row = extract_document(Document('d1', TEXT), extractor)
    assert calls[0]['options']['temperature'] == 0 and calls[0]['format']['type'] == 'object'
    by_field = {}
    for c in row['candidates']:
        by_field.setdefault(c['field'], []).append(c)
    ident = by_field['document_identifier'][0]
    assert TEXT[ident['evidence']['start']:ident['evidence']['end']] == 'NFC-CRA-2025-0042-A1'
    orgs = {c['raw_value']: c['validation']['evidence_matches_source'] for c in by_field['organization_name']}
    assert orgs == {'Nimbusforge Compute, Inc.': True, 'Acme Holdings': False}   # hallucination -> invalid
    assert by_field['document_type'][0]['label'] == 'amendment'
    assert extractor.stats == {'windows': 1, 'invalid_json': 0, 'values': 4, 'unlocated': 1}


def test_invalid_json_window_is_counted_and_skipped():
    client, _ = fake_client(['not json'])
    extractor = OllamaSlmExtractor('http://ollama', 'm', label_vocab=['invoice'], client=client)
    row = extract_document(Document('d1', TEXT), extractor)
    assert row['candidates'] == [] and extractor.stats['invalid_json'] == 1


def test_email_classification_requests_short_evidence_and_preserves_source_span():
    header = 'Subject: RFP encryption clarifications'
    text = 'From: Tom Hsu\n' + header + '\n\n' + 'Please clarify the encryption options. ' * 40
    client, calls = fake_client([{'document_type': [{'label': 'email_thread', 'text': header}]}])
    extractor = OllamaSlmExtractor('http://ollama', 'm', label_vocab=['email_thread'],
                                   num_predict=1024, client=client)
    result = extractor.extract_entities_long(text, {'document_type': 'Document type'})
    evidence = result['entities']['document_type'][0]
    assert evidence['text'] == header
    assert text[evidence['start']:evidence['end']] == header
    assert calls[0]['options']['num_predict'] == 1024
    assert 'shortest contiguous phrase or header fragment' in calls[0]['messages'][0]['content']
    assert 'not the whole document' in calls[0]['messages'][1]['content']


def test_label_is_scored_for_document_type():
    client, _ = fake_client([{'document_type': [{'label': 'amendment', 'text': 'AMENDMENT No. 1'}]}])
    extractor = OllamaSlmExtractor('http://ollama', 'm', label_vocab=['amendment'], client=client)
    row = extract_document(Document('d1', TEXT), extractor)
    gold = {'doc_id': 'd1', 'text_sha256': row['text_sha256'], 'split': 'test',
            'fields': {f: {'review_status': 'unreviewed', 'values': []} for f in
                       ('document_type', 'document_identifier', 'document_version', 'effective_date',
                        'expiration_date', 'organization_name', 'customer_name', 'product_name',
                        'supersedes_reference')}}
    gold['fields']['document_type'] = {'review_status': 'present', 'values': [
        {'raw_value': 'amendment', 'evidence': [{'start': 0, 'end': 9, 'text': 'AMENDMENT'}]}]}
    report = score({'d1': row}, {'d1': gold})
    assert report['stages']['A']['test/value']['document_type']['f1'] == 1.0


def test_audit_recounts_extractor_stats_from_raw_answers():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location('audit', Path(__file__).parents[1] / 'scripts/audit_slm_run.py')
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    answers = [{'content': json.dumps({'document_identifier': [{'text': 'NFC-CRA-2025-0042-A1'}],
                                       'organization_name': [{'text': 'Acme Holdings'}, 'bad']})}]
    stats = audit.window_stats(TEXT, answers, ['document_identifier', 'organization_name'])
    assert stats == {'windows': 1, 'invalid_json': 0, 'values': 2, 'unlocated': 1, 'window_mismatch': False}
    assert audit.window_stats(TEXT, [{'content': 'x'}], ['document_identifier'])['invalid_json'] == 1
