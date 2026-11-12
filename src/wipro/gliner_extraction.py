"""GLiNER2 extractor with a document_type label (TF1, E36).

`GlinerLabelExtractor` wraps a loaded GLiNER2 model and keeps the interface used by
`extract_document`: the same word windows, field labels and descriptions as the SLM.
In addition it classifies the whole document into one label from `label_vocab`
(`classify_text_long`, single label, same windows) and attaches that label to every
`document_type` text span the entity extraction found. As for the SLM, a label needs a
supporting text span: without a `document_type` span the label is not reported.
"""
from __future__ import annotations


def best_label(value) -> tuple[str | None, float | None]:
    """Label and confidence from a GLiNER2 classification result (label, dict or list)."""
    if isinstance(value, str):
        return value, None
    if isinstance(value, dict) and isinstance(value.get('label'), str):
        return value['label'], value.get('confidence')
    if isinstance(value, (list, tuple)):
        options = [best_label(v) for v in value]
        options = [o for o in options if o[0] is not None]
        if options:
            return max(options, key=lambda o: -1.0 if o[1] is None else o[1])
    return None, None


class GlinerLabelExtractor:
    def __init__(self, model, *, label_vocab: list[str]):
        self.model = model
        self.label_vocab = sorted(set(label_vocab))
        self.log: list[dict] = []          # classification per document, for provenance
        self.stats = {'documents': 0, 'labelled': 0, 'label_without_span': 0}

    def extract_entities_long(self, text, labels, *, threshold=0.5, chunk_size=384, chunk_overlap=64,
                              batch_size=1, include_spans=True, include_confidence=True):
        result = self.model.extract_entities_long(
            text, labels, threshold=threshold, chunk_size=chunk_size, chunk_overlap=chunk_overlap,
            batch_size=batch_size, include_spans=include_spans, include_confidence=include_confidence)
        if 'document_type' not in labels:
            return result
        self.stats['documents'] += 1
        classified = self.model.classify_text_long(
            text, {'document_type': self.label_vocab}, chunk_size=chunk_size, chunk_overlap=chunk_overlap,
            batch_size=batch_size, include_confidence=True)
        label, confidence = best_label(classified.get('document_type') if isinstance(classified, dict) else None)
        self.log.append({'label': label, 'confidence': confidence, 'raw': classified})
        if label is None:
            return result
        spans = (result.get('entities') or {}).get('document_type') or []
        if not spans:
            self.stats['label_without_span'] += 1
        for value in spans:
            if isinstance(value, dict):
                value['label'] = label
        self.stats['labelled'] += 1
        return result
