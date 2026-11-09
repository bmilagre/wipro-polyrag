"""Conservative field checks; ambiguous context never becomes a hard constraint.

Only explicit own-document header attributes can be confirmed here. A detected
contract role or clause date still needs subject/scope resolution downstream.
"""
from collections import defaultdict
from datetime import date
import re

RULE_VERSION = 'field-context-v1'
DOCUMENT_TITLES = re.compile(
    r'^(?:amendment|agreement|contract|renewal order|order form|document|'
    r'vertrag|nachtrag|bestellformular|verlängerung)\b', re.I)
BODY_START = re.compile(r'^\s*(?:between|zwischen|signatures|unterschriften|\d+[.)]\s|```|>)', re.I | re.M)
DATE_ROLES = {
    'signature': r'(?:date of signature|signature date|signed(?: on)?|unterzeichnet(?: am)?|unterschriftsdatum)',
    'effective': r'(?:document effective date|effective date(?: of this (?:document|amendment|agreement))?|with effect from|wirksam(?: ab)?|gültig ab|wirksamkeitsbeginn)',
    'expiration': r'(?:document expiration date|expiration date|expiry date|ends on|gültig bis|ablaufdatum)',
    'publication': r'(?:publication date|published(?: on)?|veröffentlicht(?: am)?)',
}
OWN_LABELS = {
    'document_identifier': r'(?:document (?:id|identifier|number|no\.)|amendment (?:no\.|number)|renewal order (?:no\.|number)|contract (?:no\.|number)|agreement (?:no\.|number)|order form (?:no\.|number)|dokumentkennung|vertragsnummer|nachtragsnummer)',
    'document_version': r'(?:document version|version|dokumentversion)',
}


def _context(source, evidence):
    start, end = evidence['start'], evidence['end']
    left = source.rfind('\n', 0, start) + 1
    right = source.find('\n', end)
    if right < 0:
        right = len(source)
    return source[left:start], source[end:right], left, right


def _header(source, position):
    title = next((line.strip() for line in source.splitlines() if line.strip()), '')
    return (bool(DOCUMENT_TITLES.match(title)) and position < 2000
            and BODY_START.search(source[:position]) is None)


def _own_label(field, prefix, source):
    # A contract number in an amendment can refer to the underlying contract.
    title = next((line.strip() for line in source.splitlines() if line.strip()), '')
    if field == 'document_identifier':
        for label, expected_title in ((r'(?:contract|agreement)\b', r'(?:contract|agreement)\b'),
                                      (r'amendment\b', r'amendment\b'),
                                      (r'renewal order\b', r'renewal order\b'),
                                      (r'order form\b', r'order form\b'),
                                      (r'vertragsnummer\b', r'vertrag\b'),
                                      (r'nachtragsnummer\b', r'nachtrag\b')):
            if re.match(r'\s*' + label, prefix, re.I) and not re.match(expected_title, title, re.I):
                return False
    colon = r'\s*:\s*' if field == 'document_identifier' else r'(?:\s*:\s*|\s+)'
    return bool(re.fullmatch(r'\s*(?:' + OWN_LABELS[field] + r')' + colon, prefix, re.I))


def _header_values(source, field):
    """Check competing explicit header assertions even if the model missed one."""
    values = []
    offset = 0
    for line in source.splitlines(keepends=True):
        if _header(source, offset):
            if field in OWN_LABELS:
                colon = r'\s*:\s*' if field == 'document_identifier' else r'(?:\s*:\s*|\s+)'
                match = re.match(r'\s*(?:' + OWN_LABELS[field] + r')' + colon, line, re.I)
                if match and _own_label(field, line[:match.end()], source):
                    value = line[match.end():].strip()
                    if field == 'document_version':
                        value = re.sub(r'\s+[–-]\s*executed copy$', '', value, flags=re.I)
                    if value:
                        values.append((value, None, offset, offset + len(line.rstrip('\r\n'))))
            elif field in ('effective_date', 'expiration_date'):
                label = 'effective' if field == 'effective_date' else 'expiration'
                match = re.match(r'\s*document ' + label + r' date\s*:\s*', line, re.I)
                if match:
                    raw = line[match.end():].strip()
                    normalized, precision = _date_value(raw)
                    if raw:
                        values.append((normalized or raw, precision, offset, offset + len(line.rstrip('\r\n'))))
        offset += len(line)
    return values


def _set(candidate, *, status, reason, meaning=False, subject=None, scope=None, normalized=None, precision=None):
    candidate.update(status=status, subject=subject, scope=scope, normalized_value=normalized)
    if precision:
        candidate['precision'] = precision
    validation = candidate['validation']
    validation.update(rule=RULE_VERSION, reason=reason)
    pending = []
    if not meaning:
        pending.append('field_meaning')
    if subject is None or scope is None:
        pending.append('subject_and_scope')
    if normalized is None:
        pending.append('normalization')
    if status != 'confirmed':
        pending.append('consistency')
    validation['pending'] = pending


def _date_value(text):
    """Only unambiguous ISO dates; retain month/year precision without invented days."""
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
        try:
            return date.fromisoformat(text).isoformat(), 'day'
        except ValueError:
            return None, 'invalid'
    if re.fullmatch(r'\d{4}-\d{2}', text):
        try:
            date.fromisoformat(text + '-01')
            return text, 'month'
        except ValueError:
            return None, 'invalid'
    if re.fullmatch(r'\d{4}', text) and 1 <= int(text) <= 9999:
        return text, 'year'
    return None, None


def _date_role(prefix):
    # Only an immediately preceding cue, never a nearby date's cue across a clause.
    for role, pattern in DATE_ROLES.items():
        if re.search(r'(?:' + pattern + r')\s*[:–-]?\s*$', prefix, re.I):
            return role
    return None


def validate_fields(source, doc_id, candidates):
    for candidate in candidates:
        if candidate['status'] == 'rejected':
            continue
        field = candidate['field']
        before, after, left, right = _context(source, candidate['evidence'])
        header = _header(source, left)
        raw = candidate['raw_value']
        subject = {'kind': 'document', 'doc_id': doc_id}
        scope = {'kind': 'whole_document'}
        if field in OWN_LABELS:
            own = _own_label(field, before, source)
            if header and own and (not after.strip() or (field == 'document_version' and re.fullmatch(r'\s*[–-]\s*executed copy\s*', after, re.I))):
                candidate['validation']['context_evidence'] = {'text': source[left:right], 'start': left, 'end': right}
                _set(candidate, status='confirmed', reason='Explicit own-document attribute in header',
                     meaning=True, subject=subject, scope=scope, normalized=raw)
            elif header and re.match(r'\s*(?:to\b|zu\b|zum\b|reference(?:d)?\b|referenz\b)', before, re.I):
                _set(candidate, status='rejected', reason='Reference to another document is not an own-document attribute')
            elif field == 'document_version' and re.search(r'(?:software|database|postgresql|product|produkt)\b[^;\n]*$', before, re.I):
                _set(candidate, status='rejected', reason='Product/software version does not establish document version')
            else:
                _set(candidate, status='candidate', reason='Own-document attribution is not explicit')
        elif field in ('effective_date', 'expiration_date'):
            normalized, precision = _date_value(raw)
            role = _date_role(before)
            candidate['temporal_role'] = role
            if role:
                candidate['validation']['context_evidence'] = {'text': source[left:right], 'start': left, 'end': right}
            expected = 'effective' if field == 'effective_date' else 'expiration'
            if role and role != expected:
                _set(candidate, status='rejected', reason=f'{role} date is not a {expected} date',
                     normalized=normalized, precision=precision)
            elif precision == 'invalid':
                _set(candidate, status='rejected', reason='Invalid calendar date')
            elif (header and normalized is not None and
                  re.fullmatch(r'\s*document ' + ('effective' if expected == 'effective' else 'expiration') + r' date\s*:\s*', before, re.I)
                  and not after.strip()):
                _set(candidate, status='confirmed', reason='Explicit document-wide date in header',
                     meaning=True, subject=subject, scope=scope, normalized=normalized, precision=precision)
            else:
                _set(candidate, status='candidate', reason='Date needs explicit subject/scope and consistency checks',
                     meaning=role == expected, normalized=normalized, precision=precision)
        elif field in ('customer_name', 'supplier_name'):
            role = 'customer' if field == 'customer_name' else 'supplier'
            other = 'supplier' if role == 'customer' else 'customer'
            names = {'customer': r'(?:customer|kunde|kundin)', 'supplier': r'(?:supplier|anbieter|lieferant)'}
            own_prefix = re.fullmatch(r'\s*' + names[role] + r'\s*:\s*', before, re.I)
            own_suffix = re.fullmatch(r'\s*\(["“\']?' + names[role] + r'["”\']?\)\s*[.,;]?\s*', after, re.I)
            other_prefix = re.fullmatch(r'\s*' + names[other] + r'\s*:\s*', before, re.I)
            other_suffix = re.fullmatch(r'\s*\(["“\']?' + names[other] + r'["”\']?\)\s*[.,;]?\s*', after, re.I)
            if other_prefix or other_suffix or re.fullmatch(r'\s*(?:reference customer|referenzkunde)\s*:\s*', before, re.I):
                _set(candidate, status='rejected', reason='Different or reference role does not establish the requested contract role')
            elif own_prefix or own_suffix:
                candidate['validation']['context_evidence'] = {'text': source[left:right], 'start': left, 'end': right}
                candidate['role'] = role
                _set(candidate, status='candidate', reason='Explicit role mention; contract identity and scope remain unresolved',
                     meaning=True, normalized=raw)
            else:
                _set(candidate, status='candidate', reason='Name alone or a signature does not establish a customer/supplier role')
    # Compare only attributes proved to concern the very same subject and scope.
    groups = defaultdict(list)
    for candidate in candidates:
        if candidate['status'] == 'confirmed':
            groups[candidate['field']].append(candidate)
    for field, values in groups.items():
        assertions = _header_values(source, field)
        identities = {(c['normalized_value'], c.get('precision')) for c in values}
        identities.update((value, precision) for value, precision, _, _ in assertions)
        if len(identities) > 1:
            for candidate in values:
                candidate['status'] = 'conflict'
                candidate['validation'].update(reason='Competing explicit values for the same document attribute', pending=['consistency'],
                                               competing_evidence=[{'text': source[start:end], 'start': start, 'end': end}
                                                                   for _, _, start, end in assertions])
    return candidates
