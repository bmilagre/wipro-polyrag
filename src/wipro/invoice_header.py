"""`invoice-header-v1`: service period and issuer of an invoice from its header (E46).

The testkatalog shows why invoices matter for V3: on Redwood development 412 of 614 temporally
invalid documents are invoices of other months that repeat old prices or quantities, and many
factually invalid documents are invoices of another supplier (the billed party is then always
Redwood, so the customer cannot tell them apart). Every invoice names both in its header:

    INVOICE
    Invoice no.: RWI-2026-00020
    Invoice date: 2026-02-03
    Service period: January 2026
    Contract: RWC-MSA-2025-0731
    Issued by: Redwood Inference, Inc.
    Bill to: Corvina Bank

Rule (no model run, nothing reads gold), only for documents whose category `document-category-v1`
confirmed as `invoice`:

- `service_period`: exactly one header line `Service period: <Month> <Year>` (also `Leistungszeitraum`,
  `Billing period`) -> confirmed, normalized as the half-open interval `YYYY-MM-01/YYYY-MM-01` of
  that month, e.g. `2026-01-01/2026-02-01`. The period is what the invoice bills, not a validity of
  the document; it never fills `valid_from`/`valid_to`.
- `supplier_name`: exactly one header line `Issued by: <name>` -> the issuer is the supplier of the
  billed service (`role: supplier`). An existing model candidate on that line is confirmed; without
  one, a candidate is derived from the line (`validation.origin = rule`).

The value must be the whole rest of its header line (first 600 characters). Two different values
of one field confirm nothing.
"""
from __future__ import annotations

from datetime import date
import re

RULE = 'invoice-header-v1'
HEADER_CHARS = 600
_MONTHS = {m: i for i, m in enumerate(
    ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october',
     'november', 'december'), 1)}
_PERIOD_LINE = re.compile(r'^[ \t]*(?:service|billing|leistungs)[ \t-]*(?:period|zeitraum)[ \t]*:[ \t]*'
                          r'(?P<value>[A-Za-z]+[ \t]+\d{4})[ \t]*$', re.I | re.M)
_ISSUER_LINE = re.compile(r'^[ \t]*(?:issued by|aussteller(?:in)?)[ \t]*:[ \t]*(?P<value>\S[^\n]*?)[ \t]*$',
                          re.I | re.M)


def month_interval(value: str) -> str | None:
    parts = value.split()
    month = _MONTHS.get(parts[0].casefold()) if len(parts) == 2 else None
    if not month or not parts[1].isdigit():
        return None
    start = date(int(parts[1]), month, 1)
    end = date(start.year + (month == 12), month % 12 + 1, 1)
    return f'{start.isoformat()}/{end.isoformat()}'


def _category(candidates: list[dict]) -> str | None:
    values = {c.get('normalized_value') for c in candidates
              if c['field'] == 'document_type' and c['status'] == 'confirmed'
              and (c.get('validation') or {}).get('rule') == 'document-category-v1'}
    return next(iter(values)) if len(values) == 1 else None


def _single(pattern: re.Pattern, text: str) -> tuple[str, int, int] | None:
    matches = list(pattern.finditer(text[:HEADER_CHARS]))
    values = {m.group('value') for m in matches}
    if len(values) != 1:
        return None
    m = matches[0]
    return m.group('value'), m.start('value'), m.end('value')


def _line(text: str, start: int, end: int) -> dict:
    left = text.rfind('\n', 0, start) + 1
    right = text.find('\n', end)
    right = len(text) if right < 0 else right
    return {'text': text[left:right], 'start': left, 'end': right}


def _confirm(c: dict, text: str, doc_id: str, normalized: str, reason: str) -> None:
    c.update(status='confirmed', normalized_value=normalized,
             subject={'kind': 'document', 'doc_id': doc_id}, scope={'kind': 'whole_document'})
    c['validation'] = {**c['validation'], 'rule': RULE, 'reason': reason, 'pending': [],
                       'context_evidence': _line(text, c['evidence']['start'], c['evidence']['end'])}


def _derived(field: str, text: str, start: int, end: int) -> dict:
    return {'field': field, 'raw_value': text[start:end], 'normalized_value': None,
            'evidence': {'text': text[start:end], 'start': start, 'end': end}, 'score': None,
            'status': 'candidate', 'subject': None, 'scope': None,
            'validation': {'rule': RULE, 'origin': 'rule', 'evidence_matches_source': True,
                           'pending': ['field_meaning'], 'reason': 'Derived from the invoice header'}}


def confirm_invoice_header(text: str, doc_id: str, candidates: list[dict]) -> tuple[list[dict], dict]:
    """Confirm service period and issuer of a confirmed invoice; return candidates and counts."""
    stats = {}
    if _category(candidates) != 'invoice':
        return candidates, {'no_invoice': 1}
    found = _single(_PERIOD_LINE, text)
    interval = month_interval(found[0]) if found else None
    if interval:
        c = _derived('service_period', text, found[1], found[2])
        _confirm(c, text, doc_id, interval, 'Service period line in the invoice header')
        candidates.append(c)
        stats['service_period'] = 1
    else:
        stats['no_service_period'] = 1
    found = _single(_ISSUER_LINE, text)
    if found:
        value, start, end = found
        existing = [c for c in candidates if c['field'] == 'supplier_name' and c['status'] == 'candidate'
                    and (c.get('validation') or {}).get('evidence_matches_source')
                    and c['evidence']['start'] == start and c['evidence']['end'] == end]
        c = existing[0] if existing else _derived('supplier_name', text, start, end)
        if not existing:
            candidates.append(c)
        others = {str(o.get('normalized_value')).casefold() for o in candidates
                  if o['field'] == 'supplier_name' and o['status'] == 'confirmed'}
        if others - {value.casefold()}:
            stats['other_supplier'] = 1
        else:
            _confirm(c, text, doc_id, value.strip(), 'Issuer line in the invoice header')
            c['role'] = 'supplier'
            stats['supplier'] = 1
    else:
        stats['no_issuer'] = 1
    return candidates, stats
