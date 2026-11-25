"""V3 graph search (Ansatz B, E21) and edge-based exclusions (E16, E22).

Up to three rounds; each round asks AGE for the edges around the current frontier, and Python
decides which nodes continue. Documents reached via MENTIONS are candidates but are not expanded
(a mention asserts no role or validity). Organizations and persons are start points only: a shared
organization never pulls in further contracts. Paths are recorded per candidate document.
"""
from __future__ import annotations

from datetime import date
import re

from .config import digest
from .relation_resolution import canonical

MAX_HOPS = 3
MAX_PATHS_PER_DOCUMENT = 3
NOT_EXPANDED_KINDS = frozenset({'Organization', 'Person'})
# Same words with which relation_schema.check_relation accepts a complete replacement.
_WHOLE = re.compile(r'\b(?:entire|whole|full|vollständig|gesamt\w*)\b', re.I)


def document_node(doc_id: str) -> str:
    """AGE entity id of a document node (relation_resolution.Resolver.endpoint)."""
    return 'doc_' + digest(doc_id)


def search(reader, start_ids: list[str], start_docs: list[str] = ()) -> dict:
    """Breadth-first expansion from the start nodes; returns documents with paths and limits."""
    documents: dict[str, list[list[dict]]] = {doc_id: [[]] for doc_id in start_docs}
    paths: dict[str, list[dict]] = {node: [] for node in start_ids}
    visited = set(start_ids)
    frontier = sorted(set(start_ids))
    rounds, limit_reached = 0, False
    while frontier and rounds < MAX_HOPS:
        rounds += 1
        following = []
        for edge in reader.neighbors(frontier):
            step = {'type': edge['type'], 'edge_id': edge['edge_id'],
                    'direction': 'out' if edge['outgoing'] else 'in', 'to': edge['other_kind']}
            path = paths.get(edge['node'], []) + [step]
            if edge['other_kind'] == 'Document' and edge.get('other_doc_id'):
                found = documents.setdefault(edge['other_doc_id'], [])
                if len(found) < MAX_PATHS_PER_DOCUMENT:
                    found.append(path)
            other = edge['other']
            if (other in visited or edge['type'] == 'MENTIONS'
                    or edge['other_kind'] in NOT_EXPANDED_KINDS):
                continue
            visited.add(other)
            paths[other] = path
            following.append(other)
        frontier = sorted(following)
    if frontier:
        limit_reached = True        # nodes left unexpanded at the hop limit
    return {'documents': documents, 'rounds': rounds, 'limit_reached': limit_reached,
            'nodes_visited': len(visited)}


def is_whole_document(scope: str | None) -> bool:
    return bool(scope) and bool(_WHOLE.search(scope))


def _day(value) -> date | None:
    try:
        return date.fromisoformat(value) if isinstance(value, str) and value else None
    except ValueError:
        return None


def edge_exclusions(edges: list[dict], validity, sought_fact: str | None) -> tuple[dict, list[dict]]:
    """Exclusions from confirmed version edges for the validity period [start, end).

    Returns (doc_id -> reasons, edge roles for the record). Partial changes never exclude the
    base document; an edge without date never confirms anything in time.
    """
    reasons: dict[str, list[str]] = {}
    roles = []
    fact = canonical(sought_fact) if sought_fact else None
    for edge in sorted(edges, key=lambda e: e['edge_id']):
        valid_from = _day(edge.get('valid_from'))
        whole = is_whole_document(edge.get('scope'))
        role = 'not_applicable'
        if valid_from is None:
            role = 'date_unconfirmed'
        elif valid_from >= validity.end:
            if fact and fact in canonical(edge.get('scope') or ''):
                reasons.setdefault(edge['source_doc_id'], []).append('not_yet_effective')
                role = 'not_yet_effective'
            else:
                role = 'skipped_future'
        elif edge['type'] == 'SUPERSEDES' and whole and valid_from <= validity.start:
            reasons.setdefault(edge['target_doc_id'], []).append('superseded')
            role = 'superseded'
        elif not whole:
            role = 'partial_change'
        roles.append({'edge_id': edge['edge_id'], 'type': edge['type'], 'source': edge['source_doc_id'],
                      'target': edge['target_doc_id'], 'valid_from': edge.get('valid_from'),
                      'whole_document': whole, 'role': role})
    return reasons, roles
