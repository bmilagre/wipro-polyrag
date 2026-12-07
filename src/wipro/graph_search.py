"""V3 graph search (Ansatz B, E21, A') and edge-based exclusions (E16, E22, E45, E48).

Up to three rounds; each round asks AGE for the typed edges around the current frontier, and
Python decides which nodes continue. Only edges that state a role in a contract family are
followed (FOLLOWED: HAS_PARTY, DESCRIBES, REFERENCES from E47, AMENDS/SUPERSEDES from E44);
MENTIONS asserts no role or validity and is not read at all. Organizations and persons are start
points only: a shared organization (e.g. the own company as party) never pulls in further
contracts. Paths are recorded per candidate document.
"""
from __future__ import annotations

from datetime import date
import re

from .config import digest
from .relation_resolution import canonical

MAX_HOPS = 3
MAX_PATHS_PER_DOCUMENT = 3
FOLLOWED = ('AMENDS', 'DESCRIBES', 'HAS_PARTY', 'REFERENCES', 'SUPERSEDES')
NOT_EXPANDED_KINDS = frozenset({'Organization', 'Person'})
# Fallback for edges without `scope_kind` (synchronized before E45): same words with which
# relation_schema.check_relation accepts a complete replacement.
_WHOLE = re.compile(r'\b(?:entire|entirety|whole|full|vollständig|gesamt\w*)\b', re.I)


def document_node(doc_id: str) -> str:
    """AGE entity id of a document node (relation_resolution.Resolver.endpoint)."""
    return 'doc_' + digest(doc_id)


def search(reader, start: list[tuple[str, str]], start_docs: list[str] = (),
           named: list[tuple[str, str]] = ()) -> dict:
    """Breadth-first expansion over FOLLOWED edges from (entity_id, kind) start nodes and from every
    node with a given (kind, name); returns documents with paths and limits."""
    documents: dict[str, list[list[dict]]] = {doc_id: [[]] for doc_id in start_docs}
    paths: dict[str, list[dict]] = {node: [] for node, _ in start}
    visited = {node for node, _ in start}
    frontier = sorted(set(start))
    rounds, limit_reached = 0, False
    while (frontier or (named and rounds == 0)) and rounds < MAX_HOPS:
        rounds += 1
        following = []
        edges = reader.neighbors(frontier, FOLLOWED) if frontier else []
        if rounds == 1 and named:
            edges += reader.neighbors_named(list(named), FOLLOWED)
        for edge in edges:
            if rounds == 1 and edge['node'] not in paths:
                paths[edge['node']] = []
                visited.add(edge['node'])
            step = {'type': edge['type'], 'edge_id': edge['edge_id'],
                    'direction': 'out' if edge['outgoing'] else 'in', 'to': edge['other_kind']}
            path = paths.get(edge['node'], []) + [step]
            if edge['other_kind'] == 'Document' and edge.get('other_doc_id'):
                found = documents.setdefault(edge['other_doc_id'], [])
                if len(found) < MAX_PATHS_PER_DOCUMENT:
                    found.append(path)
            other = edge['other']
            if other in visited or edge['other_kind'] in NOT_EXPANDED_KINDS:
                continue
            visited.add(other)
            paths[other] = path
            following.append((other, edge['other_kind']))
        frontier = sorted(following)
    if frontier:
        limit_reached = True        # nodes left unexpanded at the hop limit
    return {'documents': documents, 'rounds': rounds, 'limit_reached': limit_reached,
            'nodes_visited': len(visited)}


def is_whole_document(edge: dict) -> bool:
    """`scope_kind` from the relation check (E45); free-text scope only for older edges."""
    if 'scope_kind' in edge and edge['scope_kind'] is not None:
        return edge['scope_kind'] == 'document'
    scope = edge.get('scope')
    return bool(scope) and bool(_WHOLE.search(scope))


def _day(value) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value) if isinstance(value, str) and value else None
    except ValueError:
        return None


def _changes_fact(edge: dict, fact: str | None) -> bool:
    """The changing document restates the sought fact with a new value (`changed_terms`, E48):
    one of its terms of at least two words occurs word-exactly in the sought fact."""
    if not fact:
        return False
    for term in edge.get('changed_terms') or []:
        term = canonical(term)
        if len(term.split()) >= 2 and re.search(r'(?<!\w)' + re.escape(term) + r'(?!\w)', fact):
            return True
    return False


def edge_exclusions(edges: list[dict], validity, sought_fact: str | None, *,
                    source_valid_from: dict | None = None, later_changes: bool = False) -> tuple[dict, list[dict]]:
    """Exclusions from confirmed version edges for the validity period [start, end).

    The date of an edge is its own `valid_from`, else the confirmed `valid_from` of the changing
    (source) document. Returns (doc_id -> reasons, edge roles for the record). Partial changes
    exclude the base document only for a question about a term the changing document restates with
    a new value (`superseded_term`, E48); of several changes that restate it, only the latest holds
    it. An edge without any date never confirms anything in time.
    `later_changes` (questions about the end of a term): a change that takes effect later is
    already agreed and is never excluded as not yet effective.
    """
    reasons: dict[str, list[str]] = {}
    roles = []
    restating: dict[str, list[tuple[date, str]]] = {}
    fact = canonical(sought_fact) if sought_fact else None
    source_valid_from = source_valid_from or {}
    for edge in sorted(edges, key=lambda e: e['edge_id']):
        valid_from, date_source = _day(edge.get('valid_from')), 'edge'
        if valid_from is None:
            valid_from, date_source = _day(source_valid_from.get(edge['source_doc_id'])), 'source_document'
        whole = is_whole_document(edge)
        role = 'not_applicable'
        if valid_from is None:
            role, date_source = 'date_unconfirmed', None
        elif valid_from >= validity.end:
            if fact and fact in canonical(edge.get('scope') or '') and not later_changes:
                reasons.setdefault(edge['source_doc_id'], []).append('not_yet_effective')
                role = 'not_yet_effective'
            else:
                role = 'skipped_future'
        elif edge['type'] == 'SUPERSEDES' and whole and valid_from <= validity.start:
            reasons.setdefault(edge['target_doc_id'], []).append('superseded')
            role = 'superseded'
        elif not whole and valid_from <= validity.start and _changes_fact(edge, fact):
            reasons.setdefault(edge['target_doc_id'], []).append('superseded_term')
            role = 'superseded_term'
        elif not whole:
            role = 'partial_change'
        roles.append({'edge_id': edge['edge_id'], 'type': edge['type'], 'source': edge['source_doc_id'],
                      'target': edge['target_doc_id'], 'valid_from': str(valid_from) if valid_from else None,
                      'date_source': date_source, 'whole_document': whole, 'role': role})
        if role == 'superseded_term':
            restating.setdefault(edge['target_doc_id'], []).append((valid_from, edge['source_doc_id']))
    # Several changes of the same base restate the sought term: only the latest one in force holds it
    # (an amendment's value ends where a renewal restates the term, E48). Equal dates decide nothing.
    for changes in restating.values():
        latest = max(day for day, _ in changes)
        if sum(day == latest for day, _ in changes) == 1:
            later = next(source for day, source in changes if day == latest)
            for day, source in sorted(changes):
                if day < latest and source != later:
                    reasons.setdefault(source, []).append('superseded_term')
                    roles.append({'edge_id': None, 'type': 'RESTATED', 'source': later, 'target': source,
                                  'valid_from': str(latest), 'date_source': None, 'whole_document': False,
                                  'role': 'superseded_term'})
    return reasons, roles


_VERB = {'AMENDS': 'amends', 'SUPERSEDES': 'supersedes'}


def version_facts(edges: list[dict], doc_ids, source_valid_from: dict | None = None) -> list[str]:
    """Version links that touch the documents in the context, as short sentences for the answer prompt
    (ablation V3-G, E53). Only confirmed AMENDS/SUPERSEDES edges; the date is the edge's own, else the
    confirmed `valid_from` of the changing document. Nothing is added that the edge does not state."""
    source_valid_from = source_valid_from or {}
    doc_ids, facts = set(doc_ids), set()
    for edge in edges:
        if edge['type'] not in _VERB or not {edge['source_doc_id'], edge['target_doc_id']} & doc_ids:
            continue
        day = _day(edge.get('valid_from')) or _day(source_valid_from.get(edge['source_doc_id']))
        text = f"document {edge['source_doc_id']} {_VERB[edge['type']]} document {edge['target_doc_id']}"
        if edge.get('scope'):
            text += f" (scope: {edge['scope']})"
        text += f", effective {day}" if day else ", effective date not confirmed"
        terms = edge.get('changed_terms') or []
        if terms:
            text += f"; terms set anew: {', '.join(terms)}"
        facts.add(text)
    return sorted(facts)
