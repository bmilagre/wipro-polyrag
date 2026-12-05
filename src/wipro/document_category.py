"""Document form and document category (`document-category-v1`, E42).

`document_type` used to mix two things: the form of the artefact (chat thread, email, ticket ...)
and the business category of the document (contract, invoice, amendment ...). E42 separates them:

- **Form** (`document_form`): which artefact the document is. It follows from the source system
  (`source_metadata.source_type`) and is metadata, not a model statement. Google Drive files have
  the form `file`; their finer kind is not needed for filtering.
- **Category** (`document_type`): what the document is in business terms. Only an email or a file
  can itself be a contract or an invoice; a chat, ticket, pull request, transcript, CRM record or
  wiki page only talks about one. Every other document has no category (`NULL`), which is correct
  and not a gap.

Rule `document-category-v1` (no new model run, nothing reads gold):
- only the classification labels of the existing `document_type` candidates count; form labels
  (`chat_thread`, `wiki_page` ...) are no category vote;
- the form must allow a category (email, file);
- self-designation: the supporting evidence is a heading line in the document header that names
  the category itself (`INVOICE`, `AMENDMENT No. 1`, `Addendum to Master Services Agreement`).
  The model labels alone do not separate "is an order form" from "talks about an order form":
  on EnterpriseRAG 168 of 176 category labels without this check were emails or notes about a
  contract or invoice (E42). A heading line starts a line (only whitespace or markup before it),
  is at most 80 characters long, starts within the first 600 characters and contains no colon (so no
  email header field such as `Subject:` and no field line such as `Invoice no.: RWI-1`). The category
  word must stand as a word (`lease` does not match `Please`). Line breaks are real newlines or
  the literal two characters backslash-n found in some exported texts;
- exactly one category named in headings: the earliest such candidate becomes `confirmed`; two
  different categories stay candidates (ambiguous).
It replaces the `document_type` part of `field-context-v2`; the other v2 fields stay unchanged.
"""
from __future__ import annotations

import re

RULE = 'document-category-v1'

# Source system -> form. `finance_ticket` is no separate form (E42): a ticket is an issue ticket.
SOURCE_FORM = {
    'slack': 'chat_thread',
    'gmail': 'email_thread',
    'jira': 'issue_ticket',
    'linear': 'issue_ticket',
    'github': 'pull_request',
    'fireflies': 'meeting_transcript',
    'hubspot': 'crm_record',
    'confluence': 'wiki_page',
    'google_drive': 'file',
}
FORMS = tuple(sorted(set(SOURCE_FORM.values())))
# Form labels of the extraction label pack; `finance_ticket` maps to the issue-ticket form.
FORM_LABELS = {'chat_thread': 'chat_thread', 'email_thread': 'email_thread', 'issue_ticket': 'issue_ticket',
               'finance_ticket': 'issue_ticket', 'pull_request': 'pull_request',
               'meeting_transcript': 'meeting_transcript', 'crm_record': 'crm_record', 'wiki_page': 'wiki_page'}
CATEGORIES = ('adjustment_notice', 'amendment', 'capacity_reservation_agreement', 'colocation_agreement',
              'draft_amendment', 'equipment_lease_agreement', 'invoice', 'invoice_correction',
              'ip_transit_agreement', 'lease_agreement', 'master_services_agreement', 'model_license_agreement',
              'order_form', 'renewal_order')
# Forms that can themselves be a business document.
CATEGORY_FORMS = frozenset({'email_thread', 'file'})
# Words with which a document names itself as this category (English and German).
_AGREEMENT = r'agreement|contract|vertrag'
CATEGORY_TERMS = {
    'adjustment_notice': r'adjustment|anpassung',
    'amendment': r'amendment|addendum|nachtrag',
    'capacity_reservation_agreement': _AGREEMENT,
    'colocation_agreement': _AGREEMENT,
    'draft_amendment': r'amendment|addendum|nachtrag',
    'equipment_lease_agreement': _AGREEMENT + r'|lease',
    'invoice': r'invoice|rechnung',
    'invoice_correction': r'correct|credit note|korrektur|gutschrift',
    'ip_transit_agreement': _AGREEMENT,
    'lease_agreement': _AGREEMENT + r'|lease',
    'master_services_agreement': _AGREEMENT,
    'model_license_agreement': _AGREEMENT,
    'order_form': r'order form|bestellformular|bestellung',
    'renewal_order': r'renewal|verlängerung',
}
# Ablation V3-T (E52): with the switch on, a type asked for no longer excludes the documents that
# change or continue it. (1) A contract type keeps its contract family (E47): amendments, order
# forms, renewal orders and adjustment notices. (2) Types named by the same specific word do not
# exclude each other (`lease`, E16). The frozen V3 (E51) excludes every other type.
CONTRACT_FAMILY = ('adjustment_notice', 'amendment', 'order_form', 'renewal_order')
SAME_TERM = (('equipment_lease_agreement', 'lease_agreement'),)


def admitted_types(document_type: str) -> tuple[str, ...]:
    """Further types a V3-T question for `document_type` keeps (E52), sorted; empty if none."""
    admitted = set(CONTRACT_FAMILY) if document_type.endswith('_agreement') else set()
    for group in SAME_TERM:
        if document_type in group:
            admitted.update(group)
    admitted.discard(document_type)
    return tuple(sorted(admitted))


HEADER_CHARS = 600
HEADING_CHARS = 80
_BREAK = re.compile(r'\n|\\n')   # real newline or the literal two characters backslash-n
_LEAD = ' \t#*_"\'[>-'
_MAIL_FIELD = re.compile(r'^\s*(?:from|to|cc|bcc|date|sent|subject|re|fwd?|attachments?|von|an|betreff)\s*:', re.I)


def document_form(source_type: str | None) -> str | None:
    return SOURCE_FORM.get(source_type)


def heading_line(text: str, start: int, end: int) -> str | None:
    """The line of a span if the span starts a short heading line in the header, else None."""
    if start >= HEADER_CHARS:
        return None
    left = max((m.end() for m in _BREAK.finditer(text, 0, start)), default=0)
    following = _BREAK.search(text, end)
    line = text[left:following.start() if following else len(text)]
    if text[left:start].strip(_LEAD) or len(line.strip()) > HEADING_CHARS or _MAIL_FIELD.match(line):
        return None
    if ':' in line:
        return None   # field line such as `Invoice no.: RWI-1` or `Subject: ...`, not a heading
    return line.strip(_LEAD)


def names_category(line: str, label: str) -> bool:
    """Whether the line names the category as a word (`lease` not in `Please`)."""
    return re.search(r'\b(?:' + CATEGORY_TERMS[label] + r')', line, re.I) is not None


def confirm_category(text: str, doc_id: str, candidates: list[dict], source_type: str | None
                     ) -> tuple[list[dict], dict]:
    """Confirm at most one category candidate in place; return the candidates and an outcome count."""
    types = [c for c in candidates if c['field'] == 'document_type']
    if any(c['status'] in ('confirmed', 'conflict') for c in types):
        raise ValueError(f'{doc_id}: document_type is already decided; apply {RULE} to the candidates '
                         'before field-context-v2 confirmed them (final/, not confirmed-v2/).')
    votes = [c for c in types if c.get('label') in CATEGORIES]
    form = document_form(source_type)
    headed = []
    for c in votes:
        if c['status'] == 'rejected' or not c.get('validation', {}).get('evidence_matches_source'):
            continue
        line = heading_line(text, c['evidence']['start'], c['evidence']['end'])
        if line is not None and names_category(line, c['label']):
            headed.append((c, line))
    labels = {c['label'] for c, _ in headed}
    if form is None:
        outcome = 'unknown_source'
    elif not votes:
        outcome = 'no_category_label'
    elif form not in CATEGORY_FORMS:
        outcome = 'form_without_category'
    elif not labels:
        outcome = 'no_heading'
    elif len(labels) > 1:
        outcome = 'ambiguous'
    else:
        label = next(iter(labels))
        c, line = min(headed, key=lambda x: (x[0]['evidence']['start'], x[0]['evidence']['end']))
        c.update(status='confirmed', normalized_value=label,
                 subject={'kind': 'document', 'doc_id': doc_id}, scope={'kind': 'whole_document'})
        c['validation'] = {**c['validation'], 'rule': RULE, 'pending': [],
                           'reason': f'The {form} names itself as {label} in a heading line',
                           'heading': line.strip(), 'category_votes': len(votes), 'document_form': form}
        outcome = 'confirmed'
    return candidates, {outcome: 1}
