"""Named GLiNER extraction strategies (opt-in; original single-pass remains default).

`optimized-twopass` freezes the experiment-6 method: Pass1 = full original nine-entity
schema + classify_text_long (retain only document_type); Pass2 = other eight core fields
plus four distractors, without document_type / classify. Core field descriptions are
always tf1-v1 for this strategy (not the global tf1-v2 default). That input scheme is
GLiNER-specific and is not identical to SLM with shared tf1-v2. The only other accepted
pack is tf1-v1-en (explicit opt-in), a literal English translation of tf1-v1 used to
measure the effect of description language alone.
"""
from __future__ import annotations

from hashlib import sha256
import json
import math

from .extraction import CORE_FIELDS, build_candidates_from_entities
from .extraction_schema import DEFAULT_LABELS_PACK, TF1_LABELS_PACKS, load_labels_pack, labels_pack_sha256

GLINER_STRATEGIES = ('original', 'optimized-twopass')
DEFAULT_GLINER_STRATEGY = 'original'
OPTIMIZED_TWOPASS = 'optimized-twopass'
# Frozen for optimized-twopass regardless of the global DEFAULT_LABELS_PACK (tf1-v2).
OPTIMIZED_CORE_LABELS_PACK = 'tf1-v1'
# Opt-in language ablation: same tf1-v1 content, literally translated to English. Must be
# requested explicitly; the default stays the frozen experiment-6 pack.
OPTIMIZED_ABLATION_LABELS_PACKS = ('tf1-v1-en',)
OPTIMIZED_ALLOWED_LABELS_PACKS = (OPTIMIZED_CORE_LABELS_PACK,) + OPTIMIZED_ABLATION_LABELS_PACKS

EIGHT_FIELDS = tuple(f for f in CORE_FIELDS if f != 'document_type')

# Exact labels/order/descriptions from gliner-diagnostics experiment-5 / experiment-6.
DISTRACTOR_ORDER = ('contact person', 'invoice date', 'payment due date', 'software version')
DISTRACTOR_DESCRIPTIONS = {
    'contact person': 'Person named as a contact or signatory on the document.',
    'invoice date': 'Issuance date of an invoice related to this document.',
    'payment due date': 'Deadline by which payment must be made.',
    'software version': 'Version of software mentioned; not the source document revision.',
}


def labels_dict_sha256(labels: dict[str, str]) -> str:
    return sha256(json.dumps(labels, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def resolve_gliner_labels_pack(strategy: str, labels_pack: str | None) -> str:
    """Resolve pack for a strategy; reject incompatible optimized + non-v1 packs."""
    if strategy not in GLINER_STRATEGIES:
        raise ValueError(f'Unknown GLiNER strategy {strategy!r}; choose one of {GLINER_STRATEGIES}')
    if strategy == 'original':
        if labels_pack is not None and labels_pack not in TF1_LABELS_PACKS:
            raise ValueError(f'GLiNER requires a nine-field TF1 pack, got {labels_pack!r}')
        return labels_pack if labels_pack is not None else DEFAULT_LABELS_PACK
    # optimized-twopass
    if labels_pack is None:
        return OPTIMIZED_CORE_LABELS_PACK
    if labels_pack not in OPTIMIZED_ALLOWED_LABELS_PACKS:
        raise ValueError(
            f'strategy {strategy!r} requires labels pack {OPTIMIZED_CORE_LABELS_PACK!r} '
            f'(frozen experiment-6 field descriptions); got {labels_pack!r}. '
            'Do not combine optimized-twopass with tf1-v2 — that would silently change '
            'the frozen method. Omit --labels-pack or pass --labels-pack tf1-v1 '
            '(language ablation: --labels-pack tf1-v1-en).')
    return labels_pack


def pass1_entity_labels(labels_pack: str = OPTIMIZED_CORE_LABELS_PACK) -> dict[str, str]:
    """Full original nine-field schema in CORE_FIELDS order (do not reduce to document_type)."""
    pack = load_labels_pack(labels_pack)
    return {name: pack[name] for name in CORE_FIELDS}


def pass2_entity_labels(labels_pack: str = OPTIMIZED_CORE_LABELS_PACK) -> dict[str, str]:
    """Other eight core descriptions + four distractors; no document_type."""
    pack = load_labels_pack(labels_pack)
    labels = {name: pack[name] for name in EIGHT_FIELDS}
    labels.update({k: DISTRACTOR_DESCRIPTIONS[k] for k in DISTRACTOR_ORDER})
    return labels


def distractor_descriptions_sha256() -> str:
    return labels_dict_sha256({k: DISTRACTOR_DESCRIPTIONS[k] for k in DISTRACTOR_ORDER})


def split_pass2_entities(entities: dict) -> tuple[dict, dict]:
    eight, distractors = {}, {}
    for key, values in entities.items():
        if key == 'document_type':
            raise ValueError('Pass2 must not return document_type entities')
        if key in EIGHT_FIELDS:
            eight[key] = values
        elif key in DISTRACTOR_ORDER:
            distractors[key] = values
        else:
            raise ValueError(f'Unexpected entity key from pass2 model: {key!r}')
    for field in EIGHT_FIELDS:
        eight.setdefault(field, [])
    return eight, distractors


def serialize_distractor_hits(distractors: dict, text: str) -> list[dict]:
    rows = []
    for label in DISTRACTOR_ORDER:
        for value in distractors.get(label) or []:
            start, end, span_text = value.get('start'), value.get('end'), value.get('text')
            score = value.get('confidence')
            valid_span = (type(start) is int and type(end) is int and
                          0 <= start < end <= len(text) and isinstance(span_text, str) and
                          text[start:end] == span_text)
            rows.append({
                'distractor_label': label,
                'text': span_text,
                'start': start,
                'end': end,
                'confidence': score,
                'evidence_matches_source': valid_span,
            })
    return rows


def _threshold_ok(threshold: float) -> None:
    if not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError('Extraction threshold must be finite and between 0 and 1.')


def extract_document_optimized_twopass(document, extractor, *, threshold: float = 0.5,
                                       labels_pack: str = OPTIMIZED_CORE_LABELS_PACK,
                                       validate: bool = True) -> tuple[dict, dict]:
    """Run frozen experiment-6 two-pass extraction; return (processed, raw_provenance)."""
    _threshold_ok(threshold)
    if labels_pack not in OPTIMIZED_ALLOWED_LABELS_PACKS:
        raise ValueError(
            f'optimized-twopass requires one of {OPTIMIZED_ALLOWED_LABELS_PACKS!r}, got {labels_pack!r}')
    labels_p1 = pass1_entity_labels(labels_pack)
    labels_p2 = pass2_entity_labels(labels_pack)
    if list(labels_p1) != list(CORE_FIELDS):
        raise ValueError('Pass1 must use full original CORE_FIELDS order')
    if 'document_type' in labels_p2:
        raise ValueError('Pass2 labels must omit document_type')
    if list(labels_p2) != list(EIGHT_FIELDS) + list(DISTRACTOR_ORDER):
        raise ValueError('Pass2 labels order must be eight core + four distractors')

    # Pass1: full nine-schema + classify (via GlinerLabelExtractor when document_type present).
    result1 = extractor.extract_entities_long(
        document.text, labels_p1, threshold=threshold, chunk_size=384, chunk_overlap=64,
        batch_size=1, include_spans=True, include_confidence=True)
    if not isinstance(result1, dict) or not isinstance(result1.get('entities'), dict):
        raise ValueError('Pass1 extractor returned an unexpected entity structure.')
    entities1 = result1['entities']
    full_nine = {field: entities1.get(field) or [] for field in CORE_FIELDS}
    pass1_all = build_candidates_from_entities(
        document.text, document.doc_id, full_nine, CORE_FIELDS, validate=validate)
    pass1_doc_type = [c for c in pass1_all['candidates'] if c['field'] == 'document_type']
    pass1_meta = {
        'source': 'live_pass1_full_baseline9',
        'labels_order': list(labels_p1),
        'labels_sha256': labels_dict_sha256(labels_p1),
        'classify_text_long': True,
        'raw_entities_all_nine': entities1,
        'n_document_type_retained': len(pass1_doc_type),
        'n_other_discarded': sum(len(full_nine[f]) for f in EIGHT_FIELDS),
        'model_result_keys': sorted(result1.keys()),
    }

    # Pass2: eight + distractors; no document_type → no classify_text_long.
    classify_before = extractor.stats.get('documents', 0)
    result2 = extractor.extract_entities_long(
        document.text, labels_p2, threshold=threshold, chunk_size=384, chunk_overlap=64,
        batch_size=1, include_spans=True, include_confidence=True)
    if not isinstance(result2, dict) or not isinstance(result2.get('entities'), dict):
        raise ValueError('Pass2 extractor returned an unexpected entity structure.')
    if 'document_type' in (result2.get('entities') or {}):
        raise ValueError('Model returned document_type in pass2 entities')
    if extractor.stats.get('documents', 0) != classify_before:
        raise RuntimeError('classify_text_long was invoked during pass2')
    eight, distractors = split_pass2_entities(result2['entities'])
    pass2_processed = build_candidates_from_entities(
        document.text, document.doc_id, eight, EIGHT_FIELDS, validate=validate)
    if any(c['field'] == 'document_type' for c in pass2_processed['candidates']):
        raise ValueError('Pass2 processor produced document_type candidates')
    # Guard: distractors must not leak into scored candidates.
    if any(c['field'] in DISTRACTOR_ORDER for c in pass2_processed['candidates']):
        raise ValueError('Distractor labels leaked into core candidates')
    distractor_hits = serialize_distractor_hits(distractors, document.text)
    combined = list(pass1_doc_type) + list(pass2_processed['candidates'])
    if any(c['field'] in DISTRACTOR_ORDER for c in combined):
        raise ValueError('Distractor leakage in merged candidates')
    text_hash = sha256(document.text.encode('utf-8')).hexdigest()
    confirmed = [c for c in combined if c['status'] == 'confirmed']
    processed = {
        'schema_version': 'extraction-candidates-v2',
        'doc_id': document.doc_id,
        'text_sha256': text_hash,
        'candidates': combined,
        'confirmed_attributes': confirmed,
        'confirmed_edges': [],
        'requested_fields': list(CORE_FIELDS),
        'strategy': OPTIMIZED_TWOPASS,
        'distractor_hits': distractor_hits,
        'twopass': {
            'pass1_n_document_type': len(pass1_doc_type),
            'pass2_n_eight_candidates': len(pass2_processed['candidates']),
            'pass2_n_distractor_hits': len(distractor_hits),
            'labels_pack': labels_pack,
        },
    }
    raw = {
        'doc_id': document.doc_id,
        'text_sha256': text_hash,
        'strategy': OPTIMIZED_TWOPASS,
        'pass1': pass1_meta,
        'pass2': {
            'labels_order': list(labels_p2),
            'labels_sha256': labels_dict_sha256(labels_p2),
            'classify_text_long': False,
            'raw_entities_eight': eight,
            'raw_entities_distractors': distractors,
            'raw_entities_all': result2['entities'],
            'distractor_hits': distractor_hits,
            'model_result_keys': sorted(result2.keys()),
        },
        'combined_n_candidates': len(combined),
    }
    return processed, raw


def strategy_manifest_fields(strategy: str, labels_pack: str) -> dict:
    """Provenance fields shared by CLI manifests for the active strategy."""
    base = {
        'strategy': strategy,
        'labels_pack': labels_pack,
        'labels_pack_sha256': labels_pack_sha256(labels_pack),
        'word_window': 384,
        'word_overlap': 64,
        'batch_size': 1,
    }
    if strategy != OPTIMIZED_TWOPASS:
        base['note'] = (
            'Original single-pass GLiNER; same nine fields/processor as SLM for the chosen '
            'labels pack. Not the optimized two-pass method.')
        return base
    p1 = pass1_entity_labels(labels_pack)
    p2 = pass2_entity_labels(labels_pack)
    base.update({
        'optimized_core_labels_pack': OPTIMIZED_CORE_LABELS_PACK,
        'language_ablation': labels_pack in OPTIMIZED_ABLATION_LABELS_PACKS,
        'pass1_labels_order': list(p1),
        'pass1_labels_sha256': labels_dict_sha256(p1),
        'pass1_retain': ['document_type'],
        'pass1_classify_text_long': True,
        'pass2_labels_order': list(p2),
        'pass2_labels_sha256': labels_dict_sha256(p2),
        'pass2_classify_text_long': False,
        'distractor_order': list(DISTRACTOR_ORDER),
        'distractor_descriptions_sha256': distractor_descriptions_sha256(),
        'note': (
            'Optimized GLiNER two-pass (experiment-6): Pass1 full baseline9 + classify, '
            'retain document_type only; Pass2 eight core + four distractors, no type/classify. '
            'Core descriptions frozen tf1-v1. Input scheme differs from SLM with shared tf1-v2; '
            'distractors stripped before shared validation/scoring; raw outputs preserved.'
        ),
    })
    return base
