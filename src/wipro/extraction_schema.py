"""Model-independent annotation contract; does not run extraction or create graph edges."""
import json
from importlib.resources import files


def load_schema() -> dict:
    """Return a fresh copy of the packaged, versioned field definitions."""
    return json.loads(files('wipro.schemas').joinpath('extraction-v1.json').read_text(encoding='utf-8'))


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
