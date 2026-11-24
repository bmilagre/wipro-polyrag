"""`field-context-v2`: confirm document-level attributes for typed filter columns (E41).

`field-context-v1` (extraction_validation) confirms only own-document labels in contract headers
and never confirms document type, customer or most dates. V3 needs confirmed values as hard
filters, so v2 adds explicit, versioned rules for six fields. It only upgrades `candidate` to
`confirmed` (or `conflict`); it never changes values, evidence or rejected candidates, and keeps
every v1 confirmation. Nothing reads gold. Precision target on Redwood development: >= 0.95.

Rules (same line as the evidence unless stated):
- document_type: exactly one distinct label in the document and the label is compatible with
  the source system (`source_metadata.source_type`; a Slack export is never a wiki page).
- document_identifier: own-document label at the start of a header line (`Invoice no.:`,
  `Contract no.:`, `Amendment no.:`, `Order Form no.:`, `Draft no.:`, `Our ref.:` ...); a contract
  number inside an amendment, order form or renewal still refers to the underlying contract.
  Issue keys (`FIN-2264`) at the start of the first lines of Jira/Linear exports.
- document_version: `Version` / `Document version` label in the header.
- effective_date / expiration_date: the document's own validity (`This agreement takes effect
  on X and ends on Y`, `With effect from X` as a clause start, `The term is extended and now ends
  on Y`, `Effective date:` header line). Proposals, drafts and unaffected terms stay candidates.
- customer_name: quoted contract party definition `Name ("Customer")` on its own line.
  `Bill to:` and `Customer:` stay candidates: in lease and licence invoices the billed party is no
  customer, and in CRM notes `Customer:` introduces a description, not a name.
- consistency: two different confirmed values of one field make all of them `conflict`.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
import re

RULE = 'field-context-v2'
FIELDS = ('document_type', 'document_identifier', 'document_version', 'effective_date',
          'expiration_date', 'customer_name')
HEADER_CHARS = 1500

_ANY_TYPE = None
_CONVERSATION_TYPES = {'chat_thread', 'email_thread', 'issue_ticket', 'finance_ticket', 'pull_request',
                       'crm_record'}
# Labels a document from this source system can carry. Unknown sources confirm no type.
SOURCE_TYPES = {
    'slack': {'chat_thread'},
    'gmail': {'email_thread', 'invoice_correction', 'adjustment_notice'},
    'jira': {'issue_ticket', 'finance_ticket'},
    'linear': {'issue_ticket', 'finance_ticket'},
    'github': {'pull_request'},
    'fireflies': {'meeting_transcript'},
    'hubspot': {'crm_record'},
    'confluence': {'wiki_page'},
    'google_drive': _ANY_TYPE,   # every document label except conversation exports
}
_BODY_START = re.compile(r'^\s*(?:between\b|zwischen\b|signatures\b|unterschriften\b|\d+(?:\.\d+)*[.)]?\s|```|>)',
                         re.I | re.M)
_OWN_ID_LABEL = re.compile(
    r'^\s*(?:(?P<kind>contract|agreement|amendment|renewal order|order form|invoice|credit note|draft|'
    r'document|vertrag|nachtrag|rechnung)\s*(?:no\.?|number|nr\.?|id|identifier|#)|'
    r'document (?:id|identifier)|our ref\.?|vertragsnummer|rechnungsnummer)\s*:\s*$', re.I)
_TITLE_KIND = {'amendment': r'amendment|nachtrag', 'renewal order': r'renewal order',
               'order form': r'order form', 'invoice': r'invoice|rechnung', 'credit note': r'credit note',
               'draft': r'.', 'document': r'.', 'contract': r'(?!amendment|order form|renewal|nachtrag)',
               'agreement': r'(?!amendment|order form|renewal|nachtrag)', 'vertrag': r'(?!nachtrag)',
               'nachtrag': r'nachtrag', 'rechnung': r'rechnung'}
_ISSUE_KEY = re.compile(r'[A-Z][A-Z0-9]+-\d+')
_VERSION_LABEL = re.compile(r'(?:^|[–-])\s*(?:document version|version|dokumentversion)\s*:?\s*$', re.I)
_VERSION_TAIL = re.compile(r'\s*(?:[–-]\s*executed copy)?\s*$', re.I)
_SELF = r'(?:agreement|contract|amendment|order form|renewal order|addendum|document|policy|vertrag|nachtrag)'
_EFFECTIVE = re.compile(
    r'(?:\bthis ' + _SELF + r' (?:takes effect|becomes effective|is effective|enters into force|'
    r'commences)(?: on| from| as of)?\s*$|'
    r'^\s*(?:\d+(?:\.\d+)*\s+)?with effect from\s*$|'
    r'^\s*(?:document )?effective date\s*:\s*$)', re.I)
_EXPIRATION = re.compile(
    r'(?:\bthis ' + _SELF + r'\b[^.\n]*\b(?:ends|expires|terminates) on\s*$|'
    r'^\s*(?:\d+(?:\.\d+)*\s+)?the term is extended and (?:now )?ends on\s*$|'
    r'^\s*(?:document )?(?:expiration|expiry|end) date\s*:\s*$)', re.I)
_NOT_BINDING = re.compile(r'\b(?:proposed|proposal|draft|not binding|unverbindlich|entwurf|not affected|'
                          r'unchanged|remains)\b', re.I)
# Only a quoted party definition; `maya (customer): ...` is a chat speaker tag, not a contract party.
_CUSTOMER_SUFFIX = re.compile(r'^\s*\(\s*(?:the\s+|hereinafter\s+)?["“\'](?:customer|kunde|kundin)["”\']\s*\)\s*(?:[,;]|and\b|und\b|$)',
                              re.I)


def _line(text: str, start: int, end: int) -> tuple[str, str, int, int]:
    left = text.rfind('\n', 0, start) + 1
    right = text.find('\n', end)
    right = len(text) if right < 0 else right
    return text[left:start], text[end:right], left, right


def _title(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), '')


def _in_header(text: str, position: int) -> bool:
    return position < HEADER_CHARS and _BODY_START.search(text[:position]) is None


def _iso_day(value: str) -> str | None:
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value or ''):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _norm_name(value: str) -> str:
    return ' '.join(value.casefold().split()).strip(' .,;:')


def _identifier(text: str, c: dict, source_type: str | None) -> str | None:
    before, after, left, _ = _line(text, c['evidence']['start'], c['evidence']['end'])
    value = c['raw_value'].strip()
    if source_type in ('jira', 'linear') and not before.strip() and left < 300 and _ISSUE_KEY.fullmatch(value):
        return 'Issue key at the start of the ticket'
    match = _OWN_ID_LABEL.match(before)
    if not match or after.strip() or not _in_header(text, left):
        return None
    kind = (match.group('kind') or '').lower()
    if kind and not re.match(_TITLE_KIND[kind], _title(text), re.I):
        return None   # e.g. `Contract no.:` in an amendment names the underlying contract
    return 'Own-document identifier label in the header'


def _version(text: str, c: dict) -> str | None:
    before, after, left, _ = _line(text, c['evidence']['start'], c['evidence']['end'])
    if _VERSION_LABEL.search(before) and _VERSION_TAIL.fullmatch(after) and _in_header(text, left):
        return 'Own-document version label in the header'
    return None


def _date(text: str, c: dict, field: str) -> str | None:
    before, _, left, right = _line(text, c['evidence']['start'], c['evidence']['end'])
    if _iso_day(c['raw_value']) is None or _NOT_BINDING.search(text[left:right]):
        return None
    if re.search(r'\b(?:draft|not binding|entwurf|unverbindlich)\b', _title(text), re.I):
        return None   # a draft has no validity of its own
    pattern = _EFFECTIVE if field == 'effective_date' else _EXPIRATION
    if not pattern.search(before):
        return None
    if re.search(r'date\s*:\s*$', before, re.I) and not _in_header(text, left):
        return None
    return f'Document-wide {"start" if field == "effective_date" else "end"} of validity'


def _customer(text: str, c: dict) -> str | None:
    before, after, _, _ = _line(text, c['evidence']['start'], c['evidence']['end'])
    if not before.strip() and _CUSTOMER_SUFFIX.match(after):
        return 'Contract party defined as customer'
    return None


def _document_types(candidates: list[dict], source_type: str | None) -> str | None:
    labels = {c.get('label') for c in candidates
              if c['field'] == 'document_type' and c['status'] != 'rejected'}
    if len(labels) != 1 or None in labels or source_type not in SOURCE_TYPES:
        return None
    label = next(iter(labels))
    allowed = SOURCE_TYPES[source_type]
    if (allowed is None and label in _CONVERSATION_TYPES) or (allowed is not None and label not in allowed):
        return None
    return label


def _confirm(c: dict, text: str, reason: str, normalized: str, doc_id: str) -> None:
    _, _, left, right = _line(text, c['evidence']['start'], c['evidence']['end'])
    c.update(status='confirmed', normalized_value=normalized,
             subject={'kind': 'document', 'doc_id': doc_id}, scope={'kind': 'whole_document'})
    if c['field'] in ('effective_date', 'expiration_date'):
        c['precision'] = 'day'
    if c['field'] == 'customer_name':
        c['role'] = 'customer'
    c['validation'] = {**c['validation'], 'rule': RULE, 'reason': reason, 'pending': [],
                       'context_evidence': {'text': text[left:right], 'start': left, 'end': right}}


def confirm_fields(text: str, doc_id: str, candidates: list[dict], source_type: str | None = None,
                   fields: tuple[str, ...] = FIELDS) -> tuple[list[dict], dict]:
    """Return candidates with v2 confirmations (in place on the given list) and counts per field.

    `fields` restricts the rule to a subset; `document-category-v1` (E42) takes over `document_type`.
    """
    if set(fields) - set(FIELDS):
        raise ValueError(f'Unknown field-context-v2 fields: {sorted(set(fields) - set(FIELDS))}')
    stats = {'confirmed': defaultdict(int), 'conflict': defaultdict(int)}
    type_label = _document_types(candidates, source_type) if 'document_type' in fields else None
    for c in candidates:
        if c['field'] not in fields or c['status'] != 'candidate':
            continue
        if not c.get('validation', {}).get('evidence_matches_source'):
            continue
        field = c['field']
        reason, normalized = None, c['raw_value'].strip()
        if field == 'document_type':
            if type_label is not None:
                reason, normalized = f'Single label compatible with source {source_type}', type_label
        elif field == 'document_identifier':
            reason = _identifier(text, c, source_type)
        elif field == 'document_version':
            reason = _version(text, c)
        elif field in ('effective_date', 'expiration_date'):
            reason = _date(text, c, field)
            normalized = _iso_day(c['raw_value'])
        elif field == 'customer_name':
            reason = _customer(text, c)
        if reason:
            _confirm(c, text, reason, normalized, doc_id)
            stats['confirmed'][field] += 1
    groups = defaultdict(list)
    for c in candidates:
        if c['field'] in fields and c['status'] == 'confirmed':
            groups[c['field']].append(c)
    for field, values in groups.items():
        distinct = {_norm_name(str(c['normalized_value'])) for c in values}
        if len(distinct) > 1:
            for c in values:
                c['status'] = 'conflict'
                c['validation'] = {**c['validation'], 'rule': RULE, 'pending': ['consistency'],
                                   'reason': 'Competing confirmed values for the same document attribute'}
                stats['conflict'][field] += 1
    return candidates, {k: dict(v) for k, v in stats.items()}
