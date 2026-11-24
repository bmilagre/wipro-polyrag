"""Project confirmed JSONB attributes onto the typed filter columns of `documents` (E41, E42).

The typed columns are consistent projections of confirmed document-level attributes
(database/schema.sql). Only `confirmed` candidates are used; `candidate`, `conflict` and
`rejected` never become a filter value. One field with two different confirmed values projects
nothing. Validity is half-open `[valid_from, valid_to)`: an expiration date names the last valid
day and is shifted to the following day (E-decisions, ingestion.md).

`attribute-projection-v2` (E42): `document_form` comes from the source system, and
`document_type` holds only a business category confirmed by `document-category-v1`. A
`document_type` confirmed by another rule (e.g. a form label such as `chat_thread` from
`field-context-v2`) projects `NULL`.
"""
from __future__ import annotations

from datetime import date, timedelta

from .document_category import CATEGORIES, RULE as CATEGORY_RULE, document_form

PROJECTION_VERSION = 'attribute-projection-v2'
COLUMNS = ('document_form', 'document_type', 'document_identifier', 'document_version', 'valid_from',
           'valid_to', 'validity_status')
_TEXT_FIELDS = {'document_type': 'document_type', 'document_identifier': 'document_identifier',
                'document_version': 'document_version'}


def _single(candidates: list[dict], field: str) -> tuple[str | None, bool]:
    """Confirmed value of one field and whether the field is in conflict."""
    values = {str(c['normalized_value']) for c in candidates
              if c.get('field') == field and c.get('status') == 'confirmed'
              and c.get('normalized_value') is not None}
    conflict = len(values) > 1 or any(c.get('field') == field and c.get('status') == 'conflict'
                                      for c in candidates)
    if conflict or not values:
        return None, conflict
    return next(iter(values)), False


def _day(value: str | None) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def project(candidates: list[dict], source_type: str | None = None) -> dict:
    """Typed column values for one document from its `extraction_candidates` and source system."""
    out = {'document_form': document_form(source_type)}
    out.update({column: _single(candidates, field)[0] for field, column in _TEXT_FIELDS.items()
                if field != 'document_type'})
    categories = [c for c in candidates if c.get('field') == 'document_type'
                  and (c.get('validation') or {}).get('rule') == CATEGORY_RULE]
    category = _single(categories, 'document_type')[0]
    out['document_type'] = category if category in CATEGORIES else None
    start_raw, start_conflict = _single(candidates, 'effective_date')
    end_raw, end_conflict = _single(candidates, 'expiration_date')
    start, last_day = _day(start_raw), _day(end_raw)
    end = last_day + timedelta(days=1) if last_day else None
    if start_conflict or end_conflict or (start and end and not start < end):
        out.update(valid_from=None, valid_to=None, validity_status='conflict')
    elif start or end:
        out.update(valid_from=start, valid_to=end, validity_status='confirmed')
    else:
        out.update(valid_from=None, valid_to=None, validity_status='unknown')
    return out
