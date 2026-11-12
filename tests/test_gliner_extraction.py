from wipro.corpus import Document
from wipro.extraction import extract_document
from wipro.gliner_extraction import GlinerLabelExtractor, best_label

TEXT = 'INVOICE\n\nInvoice no.: KLD-INV-2026-0020\nIssued by: Kaldera Cloud Oy'


class FakeGliner:
    def __init__(self, entities, classification):
        self.entities, self.classification, self.calls = entities, classification, []

    def extract_entities_long(self, text, labels, **kw):
        self.calls.append(('entities', kw))
        return {'entities': {k: [dict(v) for v in vs] for k, vs in self.entities.items()}}

    def classify_text_long(self, text, tasks, **kw):
        self.calls.append(('classify', tasks, kw))
        return self.classification


def test_best_label_accepts_all_result_shapes():
    assert best_label('invoice') == ('invoice', None)
    assert best_label({'label': 'invoice', 'confidence': 0.8}) == ('invoice', 0.8)
    assert best_label([{'label': 'a', 'confidence': 0.2}, {'label': 'b', 'confidence': 0.7}]) == ('b', 0.7)
    assert best_label(None) == (None, None)


def test_label_is_attached_to_document_type_spans_and_uses_same_windows():
    model = FakeGliner({'document_type': [{'text': 'INVOICE', 'start': 0, 'end': 7, 'confidence': 0.9}],
                        'organization_name': [{'text': 'Kaldera Cloud Oy', 'start': 49, 'end': 65, 'confidence': 0.8}]},
                       {'document_type': {'label': 'invoice', 'confidence': 0.95}})
    extractor = GlinerLabelExtractor(model, label_vocab=['invoice', 'amendment', 'invoice'])
    row = extract_document(Document('d1', TEXT), extractor)
    doc_type = [c for c in row['candidates'] if c['field'] == 'document_type']
    assert doc_type[0]['label'] == 'invoice'
    assert not any('label' in c for c in row['candidates'] if c['field'] != 'document_type')
    _, tasks, kw = model.calls[1]
    assert tasks == {'document_type': ['amendment', 'invoice']}
    assert kw['chunk_size'] == 384 and kw['chunk_overlap'] == 64
    assert extractor.stats == {'documents': 1, 'labelled': 1, 'label_without_span': 0}


def test_label_without_span_is_counted_not_invented():
    model = FakeGliner({'document_type': []}, {'document_type': 'invoice'})
    extractor = GlinerLabelExtractor(model, label_vocab=['invoice'])
    row = extract_document(Document('d1', TEXT), extractor)
    assert [c for c in row['candidates'] if c['field'] == 'document_type'] == []
    assert extractor.stats['label_without_span'] == 1
