"""Method-neutral, versioned post-processing of extraction candidates (opt-in).

Works on `extraction-candidates-v2` rows from any extractor (GLiNER or SLM), so a comparison
can apply the same rules to both. Every rule only uses the source text and the candidates;
nothing reads gold. Applied rules and counts are recorded per row under `postprocess`.

Rules:
- `role-context-v1`: customer_name only from spans with an explicit role marker in the same
  line (`Customer:`, `Bill to:`, `Client:`, `("Customer")` ...). Marked organization_name
  spans become customer_name candidates (a span model gives one label per span, so a customer
  is usually labelled as organization). Unmarked customer_name spans are kept only if the same
  name is role-marked elsewhere in the document; all other customer_name spans are dropped.
- `supersedes-trigger-v1`: supersedes_reference only if a supersession cue (`supersedes`,
  `replaces`, `in place of`, `ersetzt` ...) precedes the span in the same line; the span is
  cut at the first line break and trailing punctuation.
- `date-role-v1`: drop effective_date / expiration_date candidates whose same-line cue names
  another date role (invoice or issue date, message `Date:` header, signature, due, publication,
  last update) or a non-binding proposal (`proposed`). Dates without a cue are kept.
- `date-cue-v1`: stricter alternative; keep effective_date / expiration_date candidates only
  if the same-line text before them carries a validity cue of the right kind (`effective`,
  `with effect from`, `takes effect`, `valid from` ... / `ends on`, `expires`, `valid until` ...).
  Choose between the two date rules on development only.
- field thresholds: drop candidates of a field whose score is below that field's threshold.
- `field-context-v2`: confirm document-level attributes for the typed filter columns
  (see `wipro.field_confirmation`); runs after all other rules and needs the source type.
- `document-category-v1`: confirm the business category of a document (see
  `wipro.document_category`, E42). Together with `field-context-v2` it replaces the v2
  `document_type` rule; v2 then confirms only the other five fields.
- `customer-bill-to-v1`: confirm the `Bill to:` party of an invoice issued by the own
  organisation as customer (see `wipro.customer_confirmation`, E43); runs last and needs the
  category from `document-category-v1`.
- `invoice-header-v1`: confirm service period and issuer (supplier) of an invoice from its header
  (see `wipro.invoice_header`, E46); needs the category from `document-category-v1`.
"""
from __future__ import annotations

import copy
import re

from .customer_confirmation import RULE as CUSTOMER_BILL_TO, confirm_customer
from .document_category import RULE as DOCUMENT_CATEGORY, confirm_category
from .invoice_header import RULE as INVOICE_HEADER, confirm_invoice_header
from .field_confirmation import FIELDS as FIELD_CONTEXT_V2_FIELDS, RULE as FIELD_CONTEXT_V2, confirm_fields

ROLE_CONTEXT = 'role-context-v1'
SUPERSEDES_TRIGGER = 'supersedes-trigger-v1'
DATE_ROLE = 'date-role-v1'
DATE_CUE = 'date-cue-v1'
RULES = (ROLE_CONTEXT, SUPERSEDES_TRIGGER, DATE_ROLE, DATE_CUE, FIELD_CONTEXT_V2, DOCUMENT_CATEGORY,
         CUSTOMER_BILL_TO, INVOICE_HEADER)
_DATE_FIELDS = ('effective_date', 'expiration_date')
_OTHER_DATE_ROLE = re.compile(
    r'(?:invoice date|date of invoice|issue date|issued(?: on)?|^\s*date\s*:|sent\s*:|'
    r'signature date|date of signature|signed(?: on)?|due date|payable by|payment due|due on|'
    r'publication date|published(?: on)?|last updated|last modified|updated(?: on)?|'
    r'proposed|rechnungsdatum|unterzeichnet|fällig|veröffentlicht|zuletzt aktualisiert)'
    r'[^\n]{0,40}$', re.I)
_VALIDITY_CUE = {
    'effective_date': re.compile(
        r'(?:effective|with effect from|takes? effect|applies from|valid from|commenc\w* on|'
        r'starts? on|start date|wirksam|gültig ab|in kraft)[^\n]{0,30}$', re.I),
    'expiration_date': re.compile(
        r'(?:ends? on|expir\w*|expiry|valid until|valid through|until|terminat\w* on|end date|'
        r'gültig bis|endet|läuft ab)[^\n]{0,30}$', re.I),
}

_ROLE_PREFIX = re.compile(
    r'(?:bill(?:ed)? to|customer|client|kunde|kundin|rechnungsempfänger(?:in)?)\s*:\s*$', re.I)
_ROLE_SUFFIX = re.compile(
    r'^\s*\(\s*(?:the\s+|hereinafter\s+)?["“\']?(?:customer|client|kunde|kundin)["”\']?\s*\)', re.I)
_SUPERSEDES_CUE = re.compile(
    r'(?:supersed\w*|replac\w*|in place of|instead of|ersetzt|ersetzen|tritt an die stelle)'
    r'[^\n]{0,80}$', re.I)


def _norm(text: str) -> str:
    return ' '.join(text.casefold().split()).strip(' .,;:()"\'“”')


def _line_context(text: str, start: int, end: int) -> tuple[str, str]:
    left = text.rfind('\n', 0, start) + 1
    right = text.find('\n', end)
    return text[left:start], text[end:len(text) if right < 0 else right]


def _valid(c: dict) -> bool:
    return bool(c.get('validation', {}).get('evidence_matches_source'))


def _role_marked(text: str, c: dict) -> bool:
    before, after = _line_context(text, c['evidence']['start'], c['evidence']['end'])
    return bool(_ROLE_PREFIX.search(before) or _ROLE_SUFFIX.match(after))


def _derived(c: dict, field: str, rule: str, reason: str) -> dict:
    d = copy.deepcopy(c)
    d.pop('label', None)
    d.update(field=field, status='candidate', subject=None, scope=None, normalized_value=None)
    d['validation'] = {**d['validation'], 'rule': rule, 'reason': reason}
    return d


def role_context(text: str, candidates: list[dict]) -> tuple[list[dict], dict]:
    sources = [c for c in candidates if c['field'] in ('customer_name', 'organization_name') and _valid(c)]
    marked = [c for c in sources if _role_marked(text, c)]
    marked_names = {_norm(c['evidence']['text']) for c in marked}
    keep, stats = [], {'derived_from_organization': 0, 'kept_customer': 0, 'dropped_customer': 0}
    seen = set()
    for c in candidates:
        if c['field'] != 'customer_name':
            keep.append(c)
            continue
        if _valid(c) and _norm(c['evidence']['text']) in marked_names:
            keep.append(c)
            seen.add((c['evidence']['start'], c['evidence']['end']))
            stats['kept_customer'] += 1
        else:
            stats['dropped_customer'] += 1
    for c in marked:
        span = (c['evidence']['start'], c['evidence']['end'])
        if c['field'] == 'organization_name' and span not in seen:
            seen.add(span)
            keep.append(_derived(c, 'customer_name', ROLE_CONTEXT, 'Explicit role marker in the same line'))
            stats['derived_from_organization'] += 1
    return keep, stats


def supersedes_trigger(text: str, candidates: list[dict]) -> tuple[list[dict], dict]:
    keep, stats = [], {'kept': 0, 'trimmed': 0, 'dropped': 0}
    for c in candidates:
        if c['field'] != 'supersedes_reference':
            keep.append(c)
            continue
        if not _valid(c):
            stats['dropped'] += 1
            continue
        start, end = c['evidence']['start'], c['evidence']['end']
        span = text[start:end]
        cut = span.split('\n', 1)[0].rstrip(' .,;:')
        if not cut.strip():
            stats['dropped'] += 1
            continue
        before, _ = _line_context(text, start, start + len(cut))
        if not _SUPERSEDES_CUE.search(before):
            stats['dropped'] += 1
            continue
        if cut != span:
            c = _derived(c, 'supersedes_reference', SUPERSEDES_TRIGGER, 'Span cut at line break')
            c['raw_value'] = cut
            c['evidence'] = {'text': cut, 'start': start, 'end': start + len(cut)}
            stats['trimmed'] += 1
        keep.append(c)
        stats['kept'] += 1
    return keep, stats


def date_rule(text: str, candidates: list[dict], rule: str) -> tuple[list[dict], dict]:
    keep, stats = [], {'kept': 0, 'dropped': 0}
    for c in candidates:
        if c['field'] not in _DATE_FIELDS:
            keep.append(c)
            continue
        if not _valid(c):
            stats['dropped'] += 1
            continue
        before, _ = _line_context(text, c['evidence']['start'], c['evidence']['end'])
        if rule == DATE_ROLE:
            ok = not _OTHER_DATE_ROLE.search(before)
        else:
            ok = bool(_VALIDITY_CUE[c['field']].search(before))
        stats['kept' if ok else 'dropped'] += 1
        if ok:
            keep.append(c)
    return keep, stats


def field_thresholds(candidates: list[dict], thresholds: dict[str, float]) -> tuple[list[dict], dict]:
    keep, dropped = [], {}
    for c in candidates:
        t = thresholds.get(c['field'])
        score = c.get('score')
        if t is not None and (score is None or score < t):
            dropped[c['field']] = dropped.get(c['field'], 0) + 1
            continue
        keep.append(c)
    return keep, {'dropped': dropped}


def apply(row: dict, text: str, *, rules: tuple[str, ...] = (), thresholds: dict[str, float] | None = None,
          source_type: str | None = None) -> dict:
    """Return a new row; `text` must be the document text (hash-checked).

    `source_type` (`source_metadata.source_type`) is only used by `field-context-v2` and
    `document-category-v1`.
    """
    from hashlib import sha256
    if sha256(text.encode('utf-8')).hexdigest() != row['text_sha256']:
        raise ValueError(f"{row['doc_id']}: text hash differs from candidate row")
    unknown = set(rules) - set(RULES)
    if unknown:
        raise ValueError(f'Unknown post-processing rules: {sorted(unknown)}')
    out = copy.deepcopy(row)
    candidates = out['candidates']
    info = {}
    if thresholds:
        candidates, info['field_thresholds'] = field_thresholds(candidates, thresholds)
    if ROLE_CONTEXT in rules:
        candidates, info[ROLE_CONTEXT] = role_context(text, candidates)
    if SUPERSEDES_TRIGGER in rules:
        candidates, info[SUPERSEDES_TRIGGER] = supersedes_trigger(text, candidates)
    if DATE_ROLE in rules and DATE_CUE in rules:
        raise ValueError('Use either date-role-v1 or date-cue-v1, not both')
    for rule in (DATE_ROLE, DATE_CUE):
        if rule in rules:
            candidates, info[rule] = date_rule(text, candidates, rule)
    if DOCUMENT_CATEGORY in rules:
        # Before v2, so that it sees the undecided document_type candidates.
        candidates, info[DOCUMENT_CATEGORY] = confirm_category(text, row['doc_id'], candidates, source_type)
    if FIELD_CONTEXT_V2 in rules:
        fields = tuple(f for f in FIELD_CONTEXT_V2_FIELDS
                       if f != 'document_type' or DOCUMENT_CATEGORY not in rules)
        candidates, info[FIELD_CONTEXT_V2] = confirm_fields(text, row['doc_id'], candidates, source_type,
                                                            fields=fields)
    if CUSTOMER_BILL_TO in rules:
        if DOCUMENT_CATEGORY not in rules:
            raise ValueError(f'{CUSTOMER_BILL_TO} needs {DOCUMENT_CATEGORY} in the same run')
        candidates, info[CUSTOMER_BILL_TO] = confirm_customer(text, row['doc_id'], candidates)
    if INVOICE_HEADER in rules:
        if DOCUMENT_CATEGORY not in rules:
            raise ValueError(f'{INVOICE_HEADER} needs {DOCUMENT_CATEGORY} in the same run')
        candidates, info[INVOICE_HEADER] = confirm_invoice_header(text, row['doc_id'], candidates)
    out['candidates'] = candidates
    out['confirmed_attributes'] = [c for c in candidates if c['status'] == 'confirmed']
    out['postprocess'] = {'rules': list(rules), 'thresholds': thresholds or {}, 'stats': info}
    return out
