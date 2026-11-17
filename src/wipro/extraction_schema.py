"""Model-independent annotation contract; does not run extraction or create graph edges."""
import json
from importlib.resources import files

DEFAULT_LABELS_PACK = 'tf1-v2'
# tf1-v1-en: literal English translation of tf1-v1 (language-only ablation, no new examples).
TF1_LABELS_PACKS = ('tf1-v1', 'tf1-v2', 'tf1-v1-en')
SLM_V3_LABELS_PACK = 'slm-v3-v1'
LABELS_PACKS = TF1_LABELS_PACKS + (SLM_V3_LABELS_PACK,)
# Nine TF1 core fields; must stay aligned with wipro.extraction.CORE_FIELDS.
_EXTRACTION_CORE_FIELDS = (
    'document_type', 'document_identifier', 'document_version', 'effective_date',
    'expiration_date', 'organization_name', 'customer_name', 'product_name',
    'supersedes_reference',
)
SLM_V3_FIELDS = _EXTRACTION_CORE_FIELDS + (
    'supplier_name', 'contract_identifier',
    'amends_reference', 'references_document', 'email_address',
)


def load_schema() -> dict:
    """Return a fresh copy of the packaged, versioned field definitions."""
    return json.loads(files('wipro.schemas').joinpath('extraction-v1.json').read_text(encoding='utf-8'))


def load_labels_pack(name: str = DEFAULT_LABELS_PACK) -> dict[str, str]:
    """Versioned field descriptions; legacy TF1 packs keep their original nine fields."""
    if name not in LABELS_PACKS:
        raise ValueError(f'Unknown labels pack {name!r}; choose one of {LABELS_PACKS}')
    if name == 'tf1-v1':
        schema = {f['name']: f['description'] for f in load_schema()['fields']}
        return {field: schema[field] for field in _EXTRACTION_CORE_FIELDS}
    data = json.loads(_pack_file(name).read_text(encoding='utf-8'))
    if data.get('labels_pack') != name:
        raise ValueError(f'Pack file for {name!r} declares labels_pack {data.get("labels_pack")!r}')
    fields = data['fields']
    wanted = SLM_V3_FIELDS if name == SLM_V3_LABELS_PACK else _EXTRACTION_CORE_FIELDS
    missing = [f for f in wanted if f not in fields]
    if missing:
        raise ValueError(f'{name} pack missing fields: {missing}')
    if set(fields) != set(wanted):
        raise ValueError(f'{name} pack has unexpected fields: {sorted(set(fields) - set(wanted))}')
    return {field: fields[field] for field in wanted}


def _pack_file(name: str):
    """Packaged JSON file of a file-based pack (every pack except tf1-v1)."""
    return files('wipro.schemas').joinpath(f'extraction-labels-{name}.json')


def labels_pack_sha256(name: str = DEFAULT_LABELS_PACK) -> str:
    """Provenance hash for the active pack (core descriptions for v1, pack file otherwise)."""
    from hashlib import sha256
    if name == 'tf1-v1':
        payload = json.dumps(load_labels_pack('tf1-v1'), ensure_ascii=False, sort_keys=True)
        return sha256(payload.encode()).hexdigest()
    if name not in LABELS_PACKS:
        raise ValueError(f'Unknown labels pack {name!r}; choose one of {LABELS_PACKS}')
    return sha256(_pack_file(name).read_bytes()).hexdigest()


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
