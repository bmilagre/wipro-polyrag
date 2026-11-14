import pytest

from wipro.corpus import Document
from wipro.extraction import extract_document
from wipro.extraction_schema import load_labels_pack


class Extractor:
    def __init__(self, values):
        self.values = values
        self.labels = None

    def extract_entities_long(self, text, labels, **kwargs):
        self.labels = labels
        return {'entities': {'effective_date': self.values}}


def test_signature_date_is_rejected_as_effective_date_despite_high_model_score():
    text = 'Signed 10 June; effective 1 July.'
    value = {'text': '10 June', 'start': 7, 'end': 14, 'confidence': 0.99}
    row = extract_document(Document('d', text), Extractor([value]))
    candidate = row['candidates'][0]
    assert candidate['status'] == 'rejected'
    assert candidate['temporal_role'] == 'signature'
    assert candidate['validation']['evidence_matches_source']
    assert 'field_meaning' in candidate['validation']['pending']
    assert not row['confirmed_attributes'] and not row['confirmed_edges']


def test_wrong_offsets_are_rejected_not_repaired_by_fuzzy_matching():
    value = {'text': '1 July', 'start': 0, 'end': 6, 'confidence': 0.95}
    row = extract_document(Document('d', 'Signed 10 June; effective 1 July.'), Extractor([value]))
    assert row['candidates'][0]['status'] == 'rejected'


def test_overlap_duplicates_are_removed_without_confirming_the_value():
    value = {'text': 'July', 'start': 0, 'end': 4, 'confidence': 0.7}
    row = extract_document(Document('d', 'July'), Extractor([value, value]))
    assert len(row['candidates']) == 1
    assert row['candidates'][0]['status'] == 'candidate'


def test_nonfinite_model_score_is_rejected_and_safe_to_serialize():
    value = {'text': 'July', 'start': 0, 'end': 4, 'confidence': float('nan')}
    row = extract_document(Document('d', 'July'), Extractor([value]))
    assert row['candidates'][0]['status'] == 'rejected'
    assert row['candidates'][0]['score'] is None


@pytest.mark.parametrize('threshold', [-0.1, 1.1, float('nan')])
def test_invalid_threshold_fails_before_inference(threshold):
    with pytest.raises(ValueError):
        extract_document(Document('d', 'July'), Extractor([]), threshold=threshold)


def test_extract_document_uses_tf1_v2_labels_by_default():
    extractor = Extractor([])
    extract_document(Document('d', 'July'), extractor)
    assert extractor.labels == load_labels_pack('tf1-v2')


def test_extract_document_can_use_tf1_v1_labels_pack():
    extractor = Extractor([])
    extract_document(Document('d', 'July'), extractor, labels_pack='tf1-v1')
    assert extractor.labels == load_labels_pack('tf1-v1')
