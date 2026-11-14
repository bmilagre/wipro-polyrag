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
- field thresholds: drop candidates of a field whose score is below that field's threshold.
"""
from __future__ import annotations

import copy
import re

ROLE_CONTEXT = 'role-context-v1'
SUPERSEDES_TRIGGER = 'supersedes-trigger-v1'
RULES = (ROLE_CONTEXT, SUPERSEDES_TRIGGER)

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


def apply(row: dict, text: str, *, rules: tuple[str, ...] = (), thresholds: dict[str, float] | None = None) -> dict:
    """Return a new row; `text` must be the document text (hash-checked)."""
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
    out['candidates'] = candidates
    out['confirmed_attributes'] = [c for c in candidates if c['status'] == 'confirmed']
    out['postprocess'] = {'rules': list(rules), 'thresholds': thresholds or {}, 'stats': info}
    return out
