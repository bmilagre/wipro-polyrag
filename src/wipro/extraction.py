"""Automatic extraction candidates with mandatory source-evidence validation.

Source-span validation is followed by conservative field-specific context rules.
Only explicitly attributed, consistent values can be confirmed; unresolved
contract roles and clause dates remain candidates.
"""
from hashlib import sha256
import math

from .extraction_schema import DEFAULT_LABELS_PACK, load_labels_pack
from .extraction_validation import validate_fields

CORE_FIELDS = ('document_type', 'document_identifier', 'document_version', 'effective_date',
               'expiration_date', 'organization_name', 'customer_name', 'product_name',
               'supersedes_reference')


def extract_document(document, extractor, *, threshold=0.5, labels_pack: str = DEFAULT_LABELS_PACK):
    if not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError('Extraction threshold must be finite and between 0 and 1.')
    labels = load_labels_pack(labels_pack)
    if set(labels) != set(CORE_FIELDS):
        raise ValueError(f'Labels pack {labels_pack!r} must cover exactly the core fields.')
    result = extractor.extract_entities_long(
        document.text, labels, threshold=threshold, chunk_size=384, chunk_overlap=64,
        batch_size=1, include_spans=True, include_confidence=True)
    if not isinstance(result, dict) or not isinstance(result.get('entities'), dict):
        raise ValueError('Extractor returned an unexpected entity structure.')
    candidates = []
    seen = set()
    for field, values in result['entities'].items():
        if field not in CORE_FIELDS:
            raise ValueError(f'Unknown extracted field: {field}')
        for value in values:
            start, end, text = value.get('start'), value.get('end'), value.get('text')
            score = value.get('confidence')
            valid_span = (type(start) is int and type(end) is int and
                          0 <= start < end <= len(document.text) and isinstance(text, str) and
                          document.text[start:end] == text)
            valid_score = (type(score) in (int, float) and math.isfinite(score) and 0 <= score <= 1)
            key = (field, start, end, text) if valid_span else None
            if key is not None and key in seen:
                continue
            if key is not None:
                seen.add(key)
            candidates.append({
                # classification label (document_type), if the extractor provides one
                **({'label': value['label']} if isinstance(value.get('label'), str) else {}),
                'field': field, 'raw_value': text, 'normalized_value': None,
                'evidence': {'text': text, 'start': start, 'end': end},
                'score': score if valid_score else None,
                'status': 'candidate' if valid_span and valid_score else 'rejected',
                'subject': None, 'scope': None,
                'validation': {'rule': 'source-span-v1', 'evidence_matches_source': valid_span,
                               'score_is_finite': valid_score,
                               'pending': ['field_meaning', 'subject_and_scope', 'normalization', 'consistency'],
                               'reason': 'Semantic checks pending' if valid_span and valid_score else 'Invalid extraction evidence or score'},
            })
    validate_fields(document.text, document.doc_id, candidates)
    confirmed = [c for c in candidates if c['status'] == 'confirmed']
    return {'schema_version': 'extraction-candidates-v2', 'doc_id': document.doc_id,
            'text_sha256': sha256(document.text.encode('utf-8')).hexdigest(),
            'candidates': candidates, 'confirmed_attributes': confirmed, 'confirmed_edges': []}
