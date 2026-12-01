"""`ticket-references-v1`: an issue ticket references the documents it names (E49).

A ticket about an invoice check (Redwood `FIN-2264 … does not match the contract`) is the third
piece of evidence of a contradiction question (class W), next to the invoice and the contract
document. It names both in its body (`Invoice KLD-INV-2025-1187 …`, `contract value … (KLD-RSV-
2025-03-A1)`), not in a header, and has no confirmed category (E42: a ticket is a form, not a
subject type), so `contract-family-v1` gives it no edge and V3's graph search never reaches it.

This opt-in resolver rule (`wipro sync-graph --rule ticket-references-v1`) derives, without a model
run, one REFERENCES edge Document -> Document from a document of form `issue_ticket` to every other
document whose confirmed identifier (E41) the ticket names word-exactly. The evidence is the line
with the identifier. Only tickets take part: wiki pages, CRM records, mails and chats also name
identifiers, but as overviews or in passing, and they are not evidence of one case. Nothing reads
gold; edges carry no validity.
"""
from __future__ import annotations

import re

RULE = 'ticket-references-v1'
TICKET_FORMS = frozenset({'issue_ticket'})
_ID = re.compile(r'(?<![\w/.-])[A-Z0-9][A-Za-z0-9/._-]*\d[A-Za-z0-9/._-]*')


def _key(value: str) -> str:
    """Same key as Resolver.identifiers (case- and space-insensitive, trailing punctuation off)."""
    return ' '.join(value.casefold().split()).strip(' .,;:')


def _line(text, start, end):
    left = text.rfind('\n', 0, start) + 1
    right = text.find('\n', end)
    right = len(text) if right < 0 else right
    return {'text': text[left:right], 'start': left, 'end': right}


def derive(text: str, doc_id: str, form: str | None, identifiers: dict[str, set[str]]) -> list[dict]:
    """Rule candidates for one document (without candidate_id, status and validation)."""
    if form not in TICKET_FORMS:
        return []
    out, seen = [], set()
    for match in _ID.finditer(text):
        value = match.group(0).rstrip('.,;:')
        key = _key(value)
        docs = set(identifiers.get(key, set()))
        # exactly one other document carries this confirmed identifier; the ticket's own key is skipped
        if key in seen or len(docs) != 1 or doc_id in docs:
            continue
        seen.add(key)
        start = match.start()
        out.append({'type': 'REFERENCES',
                    'source': {'kind': 'Document', 'text': '', 'current_document': True, 'evidence': None},
                    'target': {'kind': 'Document', 'text': value, 'current_document': False,
                               'evidence': {'text': value, 'start': start, 'end': start + len(value)}},
                    'evidence': _line(text, start, start + len(value)),
                    'role': '', 'scope': '', 'conditions': '', 'valid_from': '', 'valid_to': '', 'origin': RULE})
    return out
