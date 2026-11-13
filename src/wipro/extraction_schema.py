"""Model-independent annotation contract; does not run extraction or create graph edges."""
import json
from importlib.resources import files

DEFAULT_LABELS_PACK = 'tf1-v2'
LABELS_PACKS = ('tf1-v1', 'tf1-v2')
# Nine TF1 core fields; must stay aligned with wipro.extraction.CORE_FIELDS.
_EXTRACTION_CORE_FIELDS = (
    'document_type', 'document_identifier', 'document_version', 'effective_date',
    'expiration_date', 'organization_name', 'customer_name', 'product_name',
    'supersedes_reference',
)


def load_schema() -> dict:
    """Return a fresh copy of the packaged, versioned field definitions."""
    return json.loads(files('wipro.schemas').joinpath('extraction-v1.json').read_text(encoding='utf-8'))


def load_labels_pack(name: str = DEFAULT_LABELS_PACK) -> dict[str, str]:
    """Field name → description for extraction. Default is tf1-v2 (shared by GLiNER and SLM)."""
    if name not in LABELS_PACKS:
        raise ValueError(f'Unknown labels pack {name!r}; choose one of {LABELS_PACKS}')
    if name == 'tf1-v1':
        schema = {f['name']: f['description'] for f in load_schema()['fields']}
        return {field: schema[field] for field in _EXTRACTION_CORE_FIELDS}
    data = json.loads(
        files('wipro.schemas').joinpath('extraction-labels-tf1-v2.json').read_text(encoding='utf-8'))
    fields = data['fields']
    missing = [f for f in _EXTRACTION_CORE_FIELDS if f not in fields]
    if missing:
        raise ValueError(f'tf1-v2 pack missing fields: {missing}')
    return {field: fields[field] for field in _EXTRACTION_CORE_FIELDS}


def labels_pack_sha256(name: str = DEFAULT_LABELS_PACK) -> str:
    """Provenance hash for the active pack (schema file for v1, pack file for v2)."""
    from hashlib import sha256
    if name == 'tf1-v1':
        payload = json.dumps(load_labels_pack('tf1-v1'), ensure_ascii=False, sort_keys=True)
        return sha256(payload.encode()).hexdigest()
    return sha256(files('wipro.schemas').joinpath('extraction-labels-tf1-v2.json').read_bytes()).hexdigest()


FIELD_NAMES = tuple(field['name'] for field in load_schema()['fields'])
REVIEW_STATUSES = ('present', 'not_stated', 'ambiguous', 'unreviewed')


def annotation_template(doc_id: str, text_sha256: str) -> dict:
    """Missing review is never an implicit negative gold label."""
    if not isinstance(doc_id, str) or not doc_id.strip():
        raise ValueError('doc_id must be a nonempty source identifier')
    if (not isinstance(text_sha256, str) or len(text_sha256) != 64
            or any(c not in '0123456789abcdef' for c in text_sha256)):
        raise ValueError('text_sha256 must be a lowercase SHA-256 hex digest')
    return {'schema_version': load_schema()['schema_version'], 'doc_id': doc_id,
            'text_sha256': text_sha256, 'split': 'development',
            'fields': {name: {'review_status': 'unreviewed', 'values': []}
                       for name in FIELD_NAMES}}
