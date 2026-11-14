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


def build_candidates_from_entities(text: str, doc_id: str, entities: dict,
                                   wanted: tuple[str, ...], *, validate: bool = True) -> dict:
    """Map model entity spans to extraction-candidates-v2 rows for the given fields only."""
    candidates = []
    seen = set()
    for field, values in entities.items():
        if field not in wanted:
            raise ValueError(f'Unexpected field for processor: {field!r}')
        for value in values or []:
            start, end, span_text = value.get('start'), value.get('end'), value.get('text')
            score = value.get('confidence')
            valid_span = (type(start) is int and type(end) is int and
                          0 <= start < end <= len(text) and isinstance(span_text, str) and
                          text[start:end] == span_text)
            valid_score = (type(score) in (int, float) and math.isfinite(score) and 0 <= score <= 1)
            key = (field, start, end, span_text) if valid_span else None
            if key is not None and key in seen:
                continue
            if key is not None:
                seen.add(key)
            candidates.append({
                # classification label (document_type), if the extractor provides one
                **({'label': value['label']} if isinstance(value.get('label'), str) else {}),
                'field': field, 'raw_value': span_text, 'normalized_value': None,
                'evidence': {'text': span_text, 'start': start, 'end': end},
                'score': score if valid_score else None,
                'status': 'candidate' if valid_span and valid_score else 'rejected',
                'subject': None, 'scope': None,
                'validation': {'rule': 'source-span-v1', 'evidence_matches_source': valid_span,
                               'score_is_finite': valid_score,
                               'pending': ['field_meaning', 'subject_and_scope', 'normalization',
                                           'consistency'],
                               'reason': ('Semantic checks pending' if valid_span and valid_score
                                          else 'Invalid extraction evidence or score')},
            })
    if validate:
        validate_fields(text, doc_id, candidates)
    confirmed = [c for c in candidates if c['status'] == 'confirmed']
    return {
        'schema_version': 'extraction-candidates-v2',
        'doc_id': doc_id,
        'text_sha256': sha256(text.encode('utf-8')).hexdigest(),
        'candidates': candidates,
        'confirmed_attributes': confirmed,
        'confirmed_edges': [],
        'requested_fields': list(wanted),
    }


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
    entities = {}
    for field, values in result['entities'].items():
        if field not in CORE_FIELDS:
            raise ValueError(f'Unknown extracted field: {field}')
        entities[field] = values
    row = build_candidates_from_entities(
        document.text, document.doc_id, entities, CORE_FIELDS, validate=True)
    return {k: row[k] for k in ('schema_version', 'doc_id', 'text_sha256', 'candidates',
                                'confirmed_attributes', 'confirmed_edges')}
