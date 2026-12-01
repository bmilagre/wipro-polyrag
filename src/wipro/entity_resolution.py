"""V3 entity resolution for names from the question (E17 point 3, E18, docs/v3-retrieval.md).

Matching is exact after `canonical()`. Two narrowly bounded fallbacks apply to organizations only,
each only when exactly one organization remains:
- `legal_form`: the legal form is removed on both sides ("Kaldera Cloud Oy" ~ "Kaldera Cloud");
- `name_prefix`: the question names the word-exact beginning of a full name
  ("Nimbusforge" -> "Nimbusforge Compute, Inc.", never "Nimbus").
No similarity matching. Several exact matches stay ambiguous and are all returned.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .relation_resolution import canonical

# Same legal forms as relation_resolution.Resolver.endpoint.
_LEGAL_FORM = re.compile(r'(?:,?\s+)(?:inc\.?|ltd\.?|llc|gmbh|ag|as|oy|corp\.?|corporation)\s*$', re.I)
# Order of concreteness for graph start points (E21).
SPECIFICITY = ('Contract', 'Document', 'Product', 'Pool', 'Location', 'Service', 'Project', 'Organization', 'Person')


def without_legal_form(name: str) -> str:
    return canonical(_LEGAL_FORM.sub('', canonical(name)))


@dataclass(frozen=True)
class Entry:
    key: str            # identifier of the matched object (doc_id, entity_id or a literal value)
    name: str           # name as stored
    kind: str           # Document, Contract, Organization, ... or 'customer'


class Catalog:
    """Names that a mention may resolve to, indexed by canonical form."""

    def __init__(self, entries: list[Entry]):
        self.exact: dict[str, set[Entry]] = {}
        for entry in entries:
            self.exact.setdefault(canonical(entry.name), set()).add(entry)
        self.organizations = sorted({e for e in entries if e.kind in ('Organization', 'customer')},
                                    key=lambda e: (e.kind, e.key))

    def resolve(self, text: str, kinds: tuple[str, ...]) -> dict:
        """Matches of one mention restricted to `kinds`, with the rule that produced them.

        The fallbacks count distinct names, not entries: organizations without legal form exist
        once per document in the graph, all with the same name.
        """
        key = canonical(text)
        hits = sorted((e for e in self.exact.get(key, ()) if e.kind in kinds), key=lambda e: (e.kind, e.key))
        if hits:
            full = self._full_name(text) if all(e.kind == 'Organization' for e in hits) else None
            if full:
                # "Nimbusforge" (per-document nodes) plus the one full name "Nimbusforge Compute, Inc.":
                # only the full name carries the contract parties (HAS_PARTY, E47).
                return {'rule': f"exact+{full['rule']}", 'matches': hits + full['matches']}
            return {'rule': 'exact', 'matches': hits}
        if not any(kind in ('Organization', 'customer') for kind in kinds):
            return {'rule': None, 'matches': []}
        found = self._fallback(text, kinds)
        if found['matches'] or found.get('ambiguous'):
            return found
        return {'rule': None, 'matches': []}

    def _fallback(self, text: str, kinds: tuple[str, ...]) -> dict:
        orgs = [e for e in self.organizations if e.kind in kinds]
        short = without_legal_form(text)
        for rule, test in (('legal_form', lambda name: without_legal_form(name) == short),
                           ('name_prefix', lambda name: (without_legal_form(name) + ' ').startswith(short + ' '))):
            if not short:
                break
            hits = [e for e in orgs if test(e.name)]
            names = {canonical(e.name) for e in hits}
            if len(names) == 1:
                return {'rule': rule, 'matches': hits}
            if len(names) > 1:
                return {'rule': None, 'matches': [], 'ambiguous': len(names)}
        return {'rule': None, 'matches': []}

    def _full_name(self, text: str) -> dict | None:
        """The one longer organization name for a short name: same name without legal form, else
        the name starts with it ("Nimbusforge" -> "Nimbusforge Compute, Inc.")."""
        key, short = canonical(text), without_legal_form(text)
        longer = [e for e in self.organizations if e.kind == 'Organization' and canonical(e.name) != key]
        for rule, test in (('legal_form', lambda name: without_legal_form(name) == short),
                           ('name_prefix', lambda name: (without_legal_form(name) + ' ').startswith(short + ' '))):
            hits = [e for e in longer if test(e.name)]
            if len({canonical(e.name) for e in hits}) == 1:
                return {'rule': rule, 'matches': sorted(hits, key=lambda e: (e.kind, e.key))}
            if hits:
                return None
        return None


def resolve_mentions(catalog: Catalog, entities: list[dict]) -> list[dict]:
    """Resolve each interpreted entity; documents and contracts may be named by an identifier."""
    out = []
    for entity in entities:
        kinds = (entity['kind'], 'Document') if entity['kind'] == 'Contract' else (entity['kind'],)
        found = catalog.resolve(entity['text'], kinds)
        if not found['matches'] and not found.get('ambiguous') and entity['kind'] != 'Organization':
            # The kind is the model's guess ("Kaldera" as Product); the name rules stay the same.
            retry = catalog.resolve(entity['text'], ('Organization',))
            if retry['matches']:
                found = {**retry, 'rule': f"kind_fallback+{retry['rule']}"}
                kinds = ('Organization',)
        out.append({'text': entity['text'], 'kind': kinds[0], 'model_kind': entity['kind'], 'rule': found['rule'],
                    'ambiguous': found.get('ambiguous', 0),
                    'matches': [{'key': e.key, 'name': e.name, 'kind': e.kind} for e in found['matches']]})
    return sorted(out, key=lambda m: SPECIFICITY.index(m['kind']) if m['kind'] in SPECIFICITY else len(SPECIFICITY))
