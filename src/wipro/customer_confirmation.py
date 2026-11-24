"""`customer-bill-to-v1`: the billed party of an invoice issued by the own organisation is the customer (E43).

`field-context-v2` confirms a customer only from a quoted party definition (`Name ("Customer")`)
and leaves `Bill to:` a candidate, because in a lease or licence invoice the billed party is no
customer. With the business category of E42 this can be decided precisely:

- the document's confirmed category (`document-category-v1`) is `invoice`;
- the header names the issuer on its own line (`Issued by:`, `Invoice from:`, `Aussteller:` ...)
  and the issuer is the own organisation (`OWN_ORGANISATIONS`, the company whose knowledge base
  the corpus is: Redwood Inference);
- the customer candidate is the value of a `Bill to:` line in the header, with source-checked
  evidence and nothing else on the line.
Then the billed party buys from the own organisation and is its customer. An invoice from a
supplier (lessor, licensor, data centre ...) to the own organisation is left alone: whether the own
organisation is a customer there depends on the contract type, which this rule does not decide.

Nothing reads gold. The rule only upgrades `candidate` to `confirmed`; a different customer that
is already confirmed in the document blocks the rule (`other_customer`).
"""
from __future__ import annotations

import re

RULE = 'customer-bill-to-v1'
# The organisation whose knowledge base the corpus is (EnterpriseRAG and Redwood both describe
# Redwood Inference). Legal-form suffixes and subsidiaries (`Inc.`, `GmbH`) are allowed.
OWN_ORGANISATIONS = (r'redwood\s+inference',)
HEADER_CHARS = 1500
_ISSUER = re.compile(r'^[ \t]*(?:issued by|invoice from|from|issuer|aussteller(?:in)?|rechnungssteller(?:in)?)'
                     r'[ \t]*:[ \t]*(?P<name>\S[^\n]*?)[ \t]*$', re.I | re.M)
_BILL_TO = re.compile(r'(?:bill(?:ed)? to|rechnungsempfänger(?:in)?|rechnung an)[ \t]*:[ \t]*$', re.I)
_OWN = re.compile(r'^(?:' + '|'.join(OWN_ORGANISATIONS) + r')\b', re.I)


def _norm(value: str) -> str:
    return ' '.join(value.casefold().split()).strip(' .,;:')


def issuer(text: str) -> str | None:
    """The issuer named on its own header line, if exactly one is named."""
    names = {m.group('name') for m in _ISSUER.finditer(text[:HEADER_CHARS])}
    return next(iter(names)) if len(names) == 1 else None


def _category(candidates: list[dict]) -> str | None:
    values = {c.get('normalized_value') for c in candidates
              if c['field'] == 'document_type' and c['status'] == 'confirmed'
              and (c.get('validation') or {}).get('rule') == 'document-category-v1'}
    return next(iter(values)) if len(values) == 1 else None


def _bill_to_value(text: str, c: dict) -> bool:
    start, end = c['evidence']['start'], c['evidence']['end']
    if start >= HEADER_CHARS:
        return False
    left = text.rfind('\n', 0, start) + 1
    right = text.find('\n', end)
    right = len(text) if right < 0 else right
    return bool(_BILL_TO.search(text[left:start])) and not text[end:right].strip()


def confirm_customer(text: str, doc_id: str, candidates: list[dict]) -> tuple[list[dict], dict]:
    """Confirm the `Bill to:` customer of an own invoice in place; return candidates and outcome."""
    name = issuer(text)
    customers = [c for c in candidates if c['field'] == 'customer_name']
    if _category(candidates) != 'invoice':
        return candidates, {'no_invoice': 1}
    if name is None or not _OWN.match(name.strip()):
        return candidates, {'issuer_not_own': 1}
    billed = [c for c in customers if c['status'] == 'candidate'
              and (c.get('validation') or {}).get('evidence_matches_source') and _bill_to_value(text, c)]
    values = {_norm(c['raw_value']) for c in billed}
    if len(values) != 1:
        return candidates, {'no_bill_to' if not values else 'ambiguous': 1}
    value = next(iter(values))
    if _OWN.match(value):
        return candidates, {'billed_own': 1}
    confirmed = {_norm(str(c.get('normalized_value'))) for c in customers if c['status'] == 'confirmed'}
    if confirmed - {value}:
        return candidates, {'other_customer': 1}
    c = min(billed, key=lambda x: x['evidence']['start'])
    left = text.rfind('\n', 0, c['evidence']['start']) + 1
    right = text.find('\n', c['evidence']['end'])
    right = len(text) if right < 0 else right
    c.update(status='confirmed', normalized_value=c['raw_value'].strip(), role='customer',
             subject={'kind': 'document', 'doc_id': doc_id}, scope={'kind': 'whole_document'})
    c['validation'] = {**c['validation'], 'rule': RULE, 'pending': [], 'issuer': name.strip(),
                       'reason': 'Billed party of an invoice issued by the own organisation',
                       'context_evidence': {'text': text[left:right], 'start': left, 'end': right}}
    return candidates, {'confirmed': 1}
