"""13-field SLM extraction and scoring, without Ollama or downloaded runs."""
import importlib.util
from hashlib import sha256
import json
from pathlib import Path
import sys

import httpx
import pytest

from wipro.corpus import Document
from wipro.extraction import CORE_FIELDS, extract_document
from wipro.extraction_schema import SLM_V3_FIELDS, SLM_V3_LABELS_PACK, labels_pack_sha256
from wipro.extraction_scoring import score
from wipro.slm_extraction import OllamaSlmExtractor


VALUES = {
    'supplier_name': 'Acme Ltd', 'contract_identifier': 'MSA-2025-001',
    'amends_reference': 'MSA-2024-001', 'references_document': 'schedule-a.pdf',
}
TEXT = ('AGREEMENT\nSupplier: Acme Ltd\nContract: MSA-2025-001\nStatus: Draft\n'
        'Issue date: 2026-01-15\nAmends MSA-2024-001.\n'
        'See schedule-a.pdf')


def script(name):
    path = Path(__file__).parents[1] / 'scripts' / f'{name}.py'
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def client_and_calls():
    calls = []
    def handler(request):
        if request.url.path == '/api/tags':
            return httpx.Response(200, json={'models': [{'name': 'test-model', 'digest': 'test-revision'}]})
        if request.url.path == '/api/version':
            return httpx.Response(200, json={'version': 'test-runtime'})
        assert request.url.path == '/api/chat'
        calls.append(json.loads(request.content))
        values = {field: [{'text': value}] for field, value in VALUES.items()}
        return httpx.Response(200, json={'message': {'content': json.dumps(values)}})
    return httpx.Client(base_url='http://test', transport=httpx.MockTransport(handler)), calls


def test_all_new_fields_have_source_spans_and_no_graph_edges():
    client, calls = client_and_calls()
    extractor = OllamaSlmExtractor('http://test', 'test-model', label_vocab=['agreement'], client=client)
    row = extract_document(Document('d1', TEXT), extractor, labels_pack=SLM_V3_LABELS_PACK)
    assert calls[0]['format']['required'] == list(SLM_V3_FIELDS)
    assert row['requested_fields'] == list(SLM_V3_FIELDS)
    assert row['labels_pack'] == SLM_V3_LABELS_PACK
    by_field = {c['field']: c for c in row['candidates']}
    assert set(by_field) == set(VALUES)
    for field, value in VALUES.items():
        candidate = by_field[field]
        assert candidate['raw_value'] == value
        assert candidate['validation']['evidence_matches_source']
        assert TEXT[candidate['evidence']['start']:candidate['evidence']['end']] == value
    assert not row['confirmed_edges']
    assert all(c['status'] == 'candidate' for c in by_field.values())


def test_extended_fields_cannot_leak_into_legacy_profile():
    class WrongFieldExtractor:
        def extract_entities_long(self, *args, **kwargs):
            return {'entities': {'references_document': []}}
    with pytest.raises(ValueError, match='Unknown extracted field'):
        extract_document(Document('d1', TEXT), WrongFieldExtractor())


def test_hallucinated_reference_is_rejected_by_the_source_check():
    def handler(request):
        return httpx.Response(200, json={'message': {'content': json.dumps({
            'references_document': [{'text': 'invented-document.pdf'}]})}})
    client = httpx.Client(base_url='http://test', transport=httpx.MockTransport(handler))
    extractor = OllamaSlmExtractor('http://test', 'test-model', label_vocab=['agreement'], client=client)
    row = extract_document(Document('d1', TEXT), extractor, labels_pack=SLM_V3_LABELS_PACK)
    assert row['candidates'][0]['status'] == 'rejected'
    assert not row['candidates'][0]['validation']['evidence_matches_source']


def test_extended_scoring_ignores_missing_or_unreviewed_gold():
    client, _ = client_and_calls()
    extractor = OllamaSlmExtractor('http://test', 'test-model', label_vocab=['agreement'], client=client)
    row = extract_document(Document('d1', TEXT), extractor, labels_pack=SLM_V3_LABELS_PACK)
    gold = {'doc_id': 'd1', 'text_sha256': row['text_sha256'], 'split': 'test', 'fields': {
        'references_document': {'review_status': 'present', 'values': [{'raw_value': VALUES['references_document']}]},
        'supplier_name': {'review_status': 'unreviewed', 'values': []},
    }}
    report = score({'d1': row}, {'d1': gold}, fields=SLM_V3_FIELDS)
    fields = report['stages']['A']['test/value']
    assert fields['references_document']['f1'] == 1
    assert fields['supplier_name']['unscored_predictions'] == 1
    assert fields['supplier_name']['predictions'] == 0
    assert fields['contract_identifier']['unscored_predictions'] == 1
    assert report['fields'] == list(SLM_V3_FIELDS)
    legacy = score({'d1': row}, {'d1': gold})
    assert 'references_document' not in legacy['stages']['A']['test/value']
    assert legacy['fields'] == list(CORE_FIELDS)


def test_cli_writes_profile_and_resumes_without_rewriting_manifest(tmp_path, monkeypatch):
    module = script('extract_documents_slm')
    client, calls = client_and_calls()
    monkeypatch.setattr(module.httpx, 'Client', lambda **kwargs: client)
    corpus = tmp_path / 'corpus.jsonl'
    corpus.write_text(json.dumps({'doc_id': 'd1', 'text': TEXT}) + '\n', encoding='utf-8', newline='')
    labels = tmp_path / 'labels.txt'
    labels.write_text('agreement\n', encoding='utf-8', newline='')
    output = tmp_path / 'candidates.jsonl'
    args = ['extract_documents_slm.py', str(corpus), '--model', 'test-model', '--doc-id', 'd1',
            '--labels', str(labels), '--labels-pack', SLM_V3_LABELS_PACK, '--output', str(output)]
    monkeypatch.setattr(sys, 'argv', args)
    module.main()
    row = json.loads(output.read_text(encoding='utf-8'))
    assert row['labels_pack_sha256'] == labels_pack_sha256(SLM_V3_LABELS_PACK)
    assert calls[0]['options']['num_ctx'] == 8192
    assert calls[0]['options']['num_predict'] == 1024
    manifest = output.with_suffix('.manifest.json')
    before = manifest.read_bytes()
    assert json.loads(before)['requested_fields'] == list(SLM_V3_FIELDS)
    module.main()
    assert len(calls) == 1 and manifest.read_bytes() == before
    args[args.index(SLM_V3_LABELS_PACK)] = 'tf1-v2'
    with pytest.raises(SystemExit):
        module.main()
    assert len(calls) == 1


def test_resume_refuses_unversioned_nine_field_file(tmp_path):
    output = tmp_path / 'candidates.jsonl'
    output.write_text(json.dumps({'doc_id': 'd1', 'candidates': []}) + '\n', encoding='utf-8', newline='')
    with pytest.raises(ValueError, match='unversioned'):
        script('extract_documents_slm').resume_ids(output, SLM_V3_LABELS_PACK)


def test_audit_uses_the_recorded_profile():
    audit = script('audit_slm_run')
    labels = audit.field_labels({'labels_pack': SLM_V3_LABELS_PACK,
        'labels_pack_sha256': labels_pack_sha256(SLM_V3_LABELS_PACK)})
    assert tuple(labels) == SLM_V3_FIELDS
    assert audit.window_stats(TEXT, [{'content': json.dumps({'references_document': [{'text': VALUES['references_document']}]})}], labels)['values'] == 1
    with pytest.raises(ValueError, match='hash differs'):
        audit.field_labels({'labels_pack': SLM_V3_LABELS_PACK, 'labels_pack_sha256': 'wrong'})


def test_scoring_cli_infers_thirteen_fields_from_run_metadata(tmp_path, monkeypatch):
    predictions = tmp_path / 'candidates.jsonl'
    gold_folder = tmp_path / 'gold'
    gold_folder.mkdir()
    text_hash = sha256(TEXT.encode()).hexdigest()
    predictions.write_text(json.dumps({'doc_id': 'd1', 'text_sha256': text_hash,
        'labels_pack': SLM_V3_LABELS_PACK, 'candidates': []}) + '\n', encoding='utf-8', newline='')
    (gold_folder / 'd1.json').write_text(json.dumps({'doc_id': 'd1', 'text_sha256': text_hash,
        'fields': {'references_document': {'review_status': 'not_stated', 'values': []}}}), encoding='utf-8', newline='')
    output = tmp_path / 'score.json'
    monkeypatch.setattr(sys, 'argv', ['score_extraction.py', str(predictions), str(gold_folder), '--out', str(output)])
    script('score_extraction').main()
    report = json.loads(output.read_text(encoding='utf-8'))
    assert report['fields'] == list(SLM_V3_FIELDS)
    assert report['labels_pack'] == SLM_V3_LABELS_PACK
