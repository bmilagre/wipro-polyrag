"""Project confirmed JSONB attributes onto the typed filter columns of `documents` (E41).

The typed columns are consistent projections of confirmed document-level attributes
(database/schema.sql). Only `confirmed` candidates are used; `candidate`, `conflict` and
`rejected` never become a filter value. One field with two different confirmed values projects
nothing. Validity is half-open `[valid_from, valid_to)`: an expiration date names the last valid
day and is shifted to the following day (E-decisions, ingestion.md).
"""
from __future__ import annotations

from datetime import date, timedelta

PROJECTION_VERSION = 'attribute-projection-v1'
COLUMNS = ('document_type', 'document_identifier', 'document_version', 'valid_from', 'valid_to',
           'validity_status')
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


def project(candidates: list[dict]) -> dict:
    """Typed column values for one document from its `extraction_candidates`."""
    out = {column: _single(candidates, field)[0] for field, column in _TEXT_FIELDS.items()}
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
