"""Targeted tests for opt-in optimized-twopass GLiNER (experiment-6 freeze)."""
import pytest

from wipro.corpus import Document
from wipro.extraction import CORE_FIELDS
from wipro.gliner_extraction import GlinerLabelExtractor
from wipro.gliner_strategy import (
    DISTRACTOR_ORDER,
    EIGHT_FIELDS,
    OPTIMIZED_CORE_LABELS_PACK,
    OPTIMIZED_TWOPASS,
    distractor_descriptions_sha256,
    extract_document_optimized_twopass,
    labels_dict_sha256,
    pass1_entity_labels,
    pass2_entity_labels,
    resolve_gliner_labels_pack,
    strategy_manifest_fields,
)

# Frozen digests from runs/gliner-diagnostics/experiment-6/labels_manifest.json
EXP6_PASS1_SHA = 'd5c52c502ea83292d33d098c724baaef33bca5d6d46b0a1a0cf078bf03873b9d'
EXP6_PASS2_SHA = '98300248bce85b9b8174bb1a80442aca4f913265b25953370155b754805b4f2a'
EXP6_DIST_SHA = 'a4566ea4f6826283789dfce039b832e6f0c974bda0e19419e7b90ee3cc8dd132'

TEXT = (
    'INVOICE\n\nInvoice no.: KLD-INV-2026-0020\nInvoice date: 2026-06-03\n'
    'Issued by: Kaldera Cloud Oy\nContact: Tobias Keller\nSoftware: API 2.1.0'
)


class RecordingGliner:
    """Fake model that records label schemas and returns canned entities per call."""

    def __init__(self):
        self.calls = []
        self._n = 0

    def extract_entities_long(self, text, labels, **kw):
        self.calls.append(('entities', list(labels), dict(labels), kw))
        self._n += 1
        if self._n == 1:
            # Pass1: full nine — document_type span + one other field (discarded after retain)
            return {'entities': {
                'document_type': [{'text': 'INVOICE', 'start': 0, 'end': 7, 'confidence': 0.9}],
                'document_identifier': [
                    {'text': 'KLD-INV-2026-0020', 'start': 22, 'end': 39, 'confidence': 0.85}],
                'organization_name': [
                    {'text': 'Kaldera Cloud Oy', 'start': 76, 'end': 92, 'confidence': 0.8}],
            }}
        # Pass2: eight + distractors (no document_type)
        return {'entities': {
            'document_identifier': [
                {'text': 'KLD-INV-2026-0020', 'start': 22, 'end': 39, 'confidence': 0.88}],
            'organization_name': [
                {'text': 'Kaldera Cloud Oy', 'start': 76, 'end': 92, 'confidence': 0.82}],
            'contact person': [
                {'text': 'Tobias Keller', 'start': 102, 'end': 115, 'confidence': 0.7}],
            'invoice date': [
                {'text': '2026-06-03', 'start': 54, 'end': 64, 'confidence': 0.75}],
            'payment due date': [],
            'software version': [
                {'text': '2.1.0', 'start': 130, 'end': 135, 'confidence': 0.65}],
        }}

    def classify_text_long(self, text, tasks, **kw):
        self.calls.append(('classify', tasks, kw))
        return {'document_type': {'label': 'invoice', 'confidence': 0.95}}


def test_optimized_defaults_to_frozen_tf1_v1_and_rejects_v2():
    assert resolve_gliner_labels_pack(OPTIMIZED_TWOPASS, None) == OPTIMIZED_CORE_LABELS_PACK
    assert resolve_gliner_labels_pack(OPTIMIZED_TWOPASS, 'tf1-v1') == 'tf1-v1'
    with pytest.raises(ValueError, match='tf1-v1'):
        resolve_gliner_labels_pack(OPTIMIZED_TWOPASS, 'tf1-v2')
    assert resolve_gliner_labels_pack('original', None) == 'tf1-v2'
    assert resolve_gliner_labels_pack('original', 'tf1-v1') == 'tf1-v1'
    with pytest.raises(ValueError, match='nine-field'):
        resolve_gliner_labels_pack('original', 'slm-v3-v1')
    with pytest.raises(ValueError):
        resolve_gliner_labels_pack(OPTIMIZED_TWOPASS, 'slm-v3-v1')


def test_optimized_accepts_tf1_v1_en_only_as_explicit_language_ablation():
    assert resolve_gliner_labels_pack(OPTIMIZED_TWOPASS, 'tf1-v1-en') == 'tf1-v1-en'
    p1, p2 = pass1_entity_labels('tf1-v1-en'), pass2_entity_labels('tf1-v1-en')
    assert list(p1) == list(CORE_FIELDS)
    assert list(p2) == list(EIGHT_FIELDS) + list(DISTRACTOR_ORDER)
    assert labels_dict_sha256(p1) != EXP6_PASS1_SHA
    manifest = strategy_manifest_fields(OPTIMIZED_TWOPASS, 'tf1-v1-en')
    assert manifest['language_ablation'] is True
    assert strategy_manifest_fields(OPTIMIZED_TWOPASS, 'tf1-v1')['language_ablation'] is False
    processed, _ = extract_document_optimized_twopass(
        Document('d1', TEXT), GlinerLabelExtractor(RecordingGliner(), label_vocab=['invoice']),
        labels_pack='tf1-v1-en', validate=False)
    assert processed['twopass']['labels_pack'] == 'tf1-v1-en'


def test_pass1_schema_is_full_nine_not_type_alone_and_matches_exp6_hash():
    labels = pass1_entity_labels()
    assert list(labels) == list(CORE_FIELDS)
    assert 'document_type' in labels
    assert labels_dict_sha256(labels) == EXP6_PASS1_SHA


def test_pass2_labels_are_eight_plus_distractors_without_type_matching_exp6():
    labels = pass2_entity_labels()
    assert 'document_type' not in labels
    assert list(labels) == list(EIGHT_FIELDS) + list(DISTRACTOR_ORDER)
    assert labels_dict_sha256(labels) == EXP6_PASS2_SHA
    assert distractor_descriptions_sha256() == EXP6_DIST_SHA


def test_twopass_pass1_uses_full_schema_pass2_omits_type_no_distractor_leak_valid_merge():
    model = RecordingGliner()
    extractor = GlinerLabelExtractor(model, label_vocab=['invoice', 'amendment', 'contract'])
    processed, raw = extract_document_optimized_twopass(
        Document('d1', TEXT), extractor, threshold=0.5, validate=False)

    # Pass1: full nine labels in order; classify invoked because document_type present
    assert model.calls[0][0] == 'entities'
    assert model.calls[0][1] == list(CORE_FIELDS)
    assert model.calls[1][0] == 'classify'
    # Pass2: eight + four distractors; no second classify
    assert model.calls[2][0] == 'entities'
    assert model.calls[2][1] == list(EIGHT_FIELDS) + list(DISTRACTOR_ORDER)
    assert sum(1 for c in model.calls if c[0] == 'classify') == 1
    assert extractor.stats['documents'] == 1  # classify only for pass1

    fields = {c['field'] for c in processed['candidates']}
    assert 'document_type' in fields
    assert fields <= set(CORE_FIELDS)
    assert not (fields & set(DISTRACTOR_ORDER))
    assert all(c['field'] not in DISTRACTOR_ORDER for c in processed['candidates'])

    doc_type = [c for c in processed['candidates'] if c['field'] == 'document_type']
    assert len(doc_type) == 1
    assert doc_type[0]['label'] == 'invoice'
    assert doc_type[0]['evidence']['text'] == 'INVOICE'
    assert TEXT[doc_type[0]['evidence']['start']:doc_type[0]['evidence']['end']] == 'INVOICE'

    ids = [c for c in processed['candidates'] if c['field'] == 'document_identifier']
    assert ids and ids[0]['raw_value'] == 'KLD-INV-2026-0020'
    assert TEXT[ids[0]['evidence']['start']:ids[0]['evidence']['end']] == ids[0]['raw_value']

    # Pass1 discarded non-type entities from the merged scored set: only pass2 eight + pass1 type
    assert processed['twopass']['pass1_n_document_type'] == 1
    assert processed['twopass']['pass2_n_eight_candidates'] >= 1
    assert processed['twopass']['pass2_n_distractor_hits'] >= 1
    hit_labels = {h['distractor_label'] for h in processed['distractor_hits']}
    assert 'contact person' in hit_labels
    assert 'invoice date' in hit_labels
    assert raw['pass1']['classify_text_long'] is True
    assert raw['pass2']['classify_text_long'] is False
    assert 'contact person' in raw['pass2']['raw_entities_distractors']
