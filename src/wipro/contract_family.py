"""`contract-family-v1`: contract family edges from the document header (E47).

The E24 graph connects only 61 of 281 Redwood documents; organizations are linked to few
documents (e.g. `Nimbusforge Compute, Inc.` to 6) and the model returned HAS_PARTY with the
contract number line as its only evidence. V3 therefore cannot reach a contract family from a
named organization. Every Redwood contract, change document and invoice states its family in its
header, and the identifiers are confirmed attributes (E41), so this opt-in resolver rule
(`wipro sync-graph --rule contract-family-v1`) derives three edge types without a model run:

- DESCRIBES  Document -> Contract: a contract document (confirmed category: agreement, order form,
  renewal order, amendment) describes the contract node of its own confirmed identifier, quoted on
  its header line (`Contract no.: X`, `Amendment no.: X`, ...).
- HAS_PARTY  Contract -> Organization: the parties defined in that header
  (`Orrery Labs ("Licensor")`), role customer for Customer/Licensee/Lessee/Tenant, supplier for
  Provider/Supplier/Licensor/Lessor/Landlord.
- REFERENCES Document -> Document: an invoice, change document or draft names the contract it
  belongs to (`Contract: X` header line, or `... to the <...> Agreement X` heading); the target is
  the document whose confirmed identifier is X (exactly one, not the document itself).

Only documents with a confirmed category take part; documents without one (mails, chats, wiki
pages) get no family edge. Every edge quotes its header line; nothing reads gold. Edges carry no
validity; their dates stay with the documents.
"""
from __future__ import annotations

import re

RULE = 'contract-family-v1'
HEADER_CHARS = 1500
CONTRACT_CATEGORIES = frozenset({
    'master_services_agreement', 'lease_agreement', 'equipment_lease_agreement', 'colocation_agreement',
    'ip_transit_agreement', 'capacity_reservation_agreement', 'model_license_agreement', 'order_form',
    'renewal_order', 'amendment'})
REFERRING_CATEGORIES = frozenset({'invoice', 'invoice_correction', 'adjustment_notice', 'amendment',
                                  'draft_amendment', 'renewal_order', 'order_form'})
ROLES = {'customer': 'customer', 'client': 'customer', 'licensee': 'customer', 'lessee': 'customer',
         'tenant': 'customer', 'kunde': 'customer', 'provider': 'supplier', 'supplier': 'supplier',
         'licensor': 'supplier', 'lessor': 'supplier', 'landlord': 'supplier', 'anbieter': 'supplier'}
_ID = r'(?P<id>[A-Z0-9][A-Za-z0-9/._-]*\d[A-Za-z0-9/._-]*)'
_OWN_ID_LINE = re.compile(r'^[ \t]*(?:(?:contract|agreement|amendment|order[ \t]+form|renewal[ \t]+order|draft|'
                          r'document)[ \t]+(?:no\.?|number|nr\.?|identifier)|document[ \t]+identifier)[ \t]*:[ \t]*'
                          + _ID + r'[ \t]*$', re.I | re.M)
_CONTRACT_LINE = re.compile(r'^[ \t]*contract(?:[ \t]+(?:no\.?|number))?[ \t]*:[ \t]*' + _ID + r'[ \t]*$', re.I | re.M)
_TO_THE = re.compile(r'\bto[ \t]+the[ \t]+(?:[\w-]+[ \t]+){0,5}?(?:agreement|contract|msa|order[ \t]+form)[ \t]+'
                     + _ID + r'[ \t]*$', re.I | re.M)
_PARTY = re.compile(r'^[ \t]*(?P<name>[^\n("“]*?\S)[ \t]*\([ \t]*["“](?P<role>[A-Za-z]+)["”][ \t]*\)[ \t]*(?:and)?[ \t]*$',
                    re.M)


def _endpoint(kind, text='', start=None, current=False):
    evidence = None if current else {'text': text, 'start': start, 'end': start + len(text)}
    return {'kind': kind, 'text': '' if current else text, 'current_document': current, 'evidence': evidence}


def _candidate(relation, source, target, line, role=''):
    return {'type': relation, 'source': source, 'target': target,
            'evidence': {'text': line['text'], 'start': line['start'], 'end': line['end']},
            'role': role, 'scope': '', 'conditions': '', 'valid_from': '', 'valid_to': '',
            'origin': RULE}


def _line(text, start, end):
    left = text.rfind('\n', 0, start) + 1
    right = text.find('\n', end)
    right = len(text) if right < 0 else right
    return {'text': text[left:right], 'start': left, 'end': right}


def _unique(matches):
    values = {m.group('id') for m in matches}
    return matches[0] if len(values) == 1 else None


def derive(text: str, doc_id: str, category: str | None, identifier: str | None,
           identifiers: dict[str, set[str]]) -> list[dict]:
    """Rule candidates for one document (without candidate_id, status and validation)."""
    head = text[:HEADER_CHARS]
    out = []
    if category in CONTRACT_CATEGORIES and identifier:
        own = [m for m in _OWN_ID_LINE.finditer(head) if m.group('id') == identifier]
        if own:
            m = own[0]
            line = _line(text, m.start('id'), m.end('id'))
            contract = _endpoint('Contract', identifier, m.start('id'))
            out.append(_candidate('DESCRIBES', _endpoint('Document', current=True), contract, line))
            for party in _PARTY.finditer(head):
                role = ROLES.get(party.group('role').casefold())
                if role:
                    party_line = _line(text, party.start('name'), party.end())
                    # The relation quotes the party line; the contract identity comes from the
                    # identifier line of the same header (two evidence spans, kept on the edge).
                    candidate = _candidate('HAS_PARTY', dict(contract),
                                           _endpoint('Organization', party.group('name'), party.start('name')),
                                           party_line, role)
                    candidate['contract_evidence'] = line
                    out.append(candidate)
    if category in REFERRING_CATEGORIES:
        m = _unique(list(_CONTRACT_LINE.finditer(head))) or _unique(list(_TO_THE.finditer(head[:400])))
        if m:
            docs = set(identifiers.get(' '.join(m.group('id').casefold().split()), set())) - {doc_id}
            if len(docs) == 1 and m.group('id') != identifier:
                out.append(_candidate('REFERENCES', _endpoint('Document', current=True),
                                      _endpoint('Document', m.group('id'), m.start('id')),
                                      _line(text, m.start('id'), m.end('id'))))
    return out
