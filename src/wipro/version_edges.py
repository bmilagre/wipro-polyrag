"""`version-edges-v1`: resolve executed AMENDS/SUPERSEDES statements to their target document (E44).

`relation-checks-v1` confirmed almost no version edge: on the Redwood relation gold (development)
2 of 16 AMENDS/SUPERSEDES edges. The model usually found the statement; the edge failed on
endpoint resolution or on cues the checks only look for before the target. This opt-in rule,
applied by `Resolver` (`wipro sync-graph --rule version-edges-v1`), repairs exactly these cases for
candidates whose source is the current document:

1. Target identifier inside the target text: `Order Form OF-RWC-MSA-2025-0731-01` resolves to the
   document whose confirmed `document_identifier` is `OF-RWC-MSA-2025-0731-01` (whole token,
   exactly one document).
2. Partial supersession or amendment of a provision: `This Amendment No. 1 supersedes Clause 4.1`
   names a clause, schedule or annex. The affected document is the one the heading names
   (`AMENDMENT No. 1` / `to the Model License Agreement ORL-LIC-2025-04`); the provision becomes
   the scope. The heading line is added as evidence.
3. Executed statement without `this <document>` as subject: `The parties supplement Clause 4 of
   X`, `Clause 4 of X is deleted and replaced in full`, `The parties substitute a new Annex T for
   the whole of Annex T in X`. The current document is the instrument that makes the change.
4. Type: an AMENDS whose statement replaces the provision (`deleted and replaced`, `replaced in
   full`, `substitute a new ... for the whole of`, `in its entirety`) is a SUPERSEDES (gold
   semantics: replacement, complete or limited to a clause/annex).

Scope kind (E45): every AMENDS/SUPERSEDES edge resolved with this rule carries `scope_kind`,
decided here from the scope copied from the statement, so that V3 never interprets free text:
`document` for a whole-document change (`in its entirety`, `entire document`, `the whole
agreement`), `part` for any other explicit scope (clause, schedule, annex, paragraph), `None`
without scope. `scope_kind` is no part of the edge identity.

Only these issues can be lifted: unresolved document endpoint, target outside the evidence,
implicit source, missing cue before the target, missing scope. Any other issue (negation,
proposal or draft, condition, invalid date, wrong kinds, evidence not in the source) keeps the
candidate unconfirmed, and so does a heading that marks a draft or proposal or a modal verb
(`would`, `may`) in the statement. Nothing reads gold.
"""
from __future__ import annotations

import re

RULE = 'version-edges-v1'
REPAIRABLE = frozenset({
    'Document endpoint is missing or ambiguous',
    'target mention is not supported by the relation evidence',
    'Implicit source is not explicitly the current document',
    'Missing explicit relationship cue before target',
    'Affected scope is not explicit',
})
HEADER_CHARS = 400
_PROVISION = re.compile(r'^\s*(?:clause|section|schedule|annex|appendix|exhibit|attachment|article|'
                        r'ziffer|klausel|anlage|anhang|abschnitt)\b', re.I)
_DRAFT_HEADING = re.compile(r'\b(?:draft|proposal|discussion|not binding|entwurf|unverbindlich)\b', re.I)
_MODAL = re.compile(r'\b(?:would|could|may|might|shall be proposed|proposed|intend\w*|plan\w*|würde|könnte)\b', re.I)
_EXECUTED = re.compile(
    r'\b(?:this|the present)\s+(?:amendment|addendum|order\s+form|renewal\s+order|agreement|contract|document)\b'
    r'[^.;]{0,80}?\b(?:amend|supplement|supersed|replac|substitut)\w*'
    r'|\bthe\s+parties\s+(?:hereby\s+)?(?:supplement|amend|substitut|replac|add|agree)\w*'
    r'|\b(?:is|are)\s+(?:hereby\s+)?(?:amended|supplemented|deleted\s+and\s+replaced|replaced)\b', re.I)
_REPLACES = re.compile(
    r'\bdeleted\s+and\s+replaced\b|\breplaced\s+in\s+full\b|\bsubstitut\w*\s+(?:a\s+)?new\b[^.;]{0,60}?\bfor\s+the\s+whole\s+of\b'
    r'|\bin\s+(?:its|their)\s+entirety\b|\bsupersed\w*', re.I)
_HEADING_TARGET = re.compile(
    r'^[ \t]*(?:to|zu[mr]?)\s+(?:the\s+|de[mn]\s+)?(?:[\w-]+\s+){0,5}?'
    r'(?:agreement|contract|msa|order\s+form|vertrag\w*|vereinbarung)\s+(?:(?:no\.?|nr\.?|number)\s*:?\s*)?'
    r'(?P<id>[A-Z0-9][A-Za-z0-9/._-]*\d[A-Za-z0-9/._-]*)[ \t]*$', re.I | re.M)
_WHOLE_DOCUMENT = re.compile(
    r'^\W*(?:(?:scope\s*:\s*)?(?:in\s+)?(?:its|their)\s+entirety'
    r'|(?:scope\s*:\s*)?(?:the\s+)?(?:entire|whole)\s+(?:document|agreement|contract|order\s+form))\W*$', re.I)
_TOKEN = re.compile(r'[A-Za-z0-9][A-Za-z0-9/._-]*\d[A-Za-z0-9/._-]*')


def _canonical(value: str) -> str:
    return ' '.join(value.casefold().split()).strip(' .,;:')


def scope_kind(scope: str | None) -> str | None:
    """`document` for a whole-document scope, `part` for any other explicit scope, else None."""
    if not scope or not scope.strip():
        return None
    return 'document' if _WHOLE_DOCUMENT.match(scope) else 'part'


def heading_target(text: str) -> tuple[str, int, int] | None:
    """The document named by `to the <...> Agreement <ID>` in the header, with its span."""
    head = text[:HEADER_CHARS]
    matches = list(_HEADING_TARGET.finditer(head))
    if len(matches) != 1:
        return None
    m = matches[0]
    return m.group('id'), m.start('id'), m.end('id')


def _identifier_doc(value: str, identifiers: dict[str, set[str]], own: str) -> str | None:
    docs = set()
    for token in _TOKEN.findall(value):
        docs |= identifiers.get(_canonical(token), set())
    docs.discard(own)
    return next(iter(docs)) if len(docs) == 1 else None


def repair(text: str, doc_id: str, candidate: dict, issues: list[str], target_doc: str | None,
           identifiers: dict[str, set[str]]) -> tuple[list[str], dict | None]:
    """Repair one candidate in place. Returns the remaining issues and the repair record (or None).

    `target_doc` is the document the standard endpoint resolution found (or None); `identifiers`
    maps canonical confirmed document identifiers to their documents.
    """
    if candidate.get('type') not in ('AMENDS', 'SUPERSEDES') or not candidate['source'].get('current_document'):
        return issues, None
    if not issues or any(issue not in REPAIRABLE for issue in issues):
        return issues, None
    first_lines = '\n'.join(text.strip().splitlines()[:2])
    sentence = candidate['evidence']['text']
    if _DRAFT_HEADING.search(first_lines) or _MODAL.search(sentence):
        return issues, None
    record = {'rule': RULE, 'original_type': candidate['type'], 'original_target': dict(candidate['target']),
              'original_scope': candidate.get('scope', ''), 'lifted': sorted(set(issues))}
    target_text = candidate['target'].get('text', '')
    provision = bool(_PROVISION.match(target_text))
    # A target that is not quoted in the evidence came from the model, not from the statement:
    # then only the document heading may name the affected document.
    unsupported = 'target mention is not supported by the relation evidence' in issues
    new_target, heading = None, None
    if not provision and not unsupported:
        if target_doc and target_doc != doc_id:
            new_target, record['target_from'] = target_doc, 'resolved_target'
        else:
            new_target = _identifier_doc(target_text, identifiers, doc_id)
            record['target_from'] = 'identifier_in_target'
    if new_target is None and (provision or unsupported):
        found = heading_target(text)
        if found:
            new_target = _identifier_doc(found[0], identifiers, doc_id)
            if new_target:
                heading = {'text': found[0], 'start': found[1], 'end': found[2]}
                record['target_from'] = 'heading'
    if new_target is None:
        return issues, None
    if ({'Implicit source is not explicitly the current document', 'Missing explicit relationship cue before target'}
            & set(issues)) and not _EXECUTED.search(sentence):
        return issues, None
    scope = candidate.get('scope', '')
    if provision and not scope.strip():
        scope = target_text
    if not scope.strip():
        return issues, None
    if candidate['type'] == 'AMENDS' and _REPLACES.search(sentence):
        candidate['type'] = 'SUPERSEDES'
    candidate['scope'] = scope
    record.update(target_doc_id=new_target, type=candidate['type'], scope=scope)
    if heading:
        record['heading_evidence'] = heading
    return [], record
