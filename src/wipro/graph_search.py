"""V3 graph search (Ansatz B, E21) and edge-based exclusions (E16, E22).

Up to three rounds; each round asks AGE for the edges around the current frontier, and Python
decides which nodes continue. Only typed edges (DESCRIBES, HAS_PARTY, REFERENCES, AMENDS,
SUPERSEDES, ...) make a document a candidate (variant A', docs/v3-entwicklung.md): MENTIONS neither
adds nor expands anything, because a mention asserts no role, family or validity and the first
development run showed that mention candidates are incomplete or from another family.
Organizations and persons are start points only: a shared organization never pulls in further
contracts. Paths are recorded per candidate document.
"""
from __future__ import annotations

from datetime import date
from .config import digest
from .relation_resolution import canonical

MAX_HOPS = 3
MAX_PATHS_PER_DOCUMENT = 3
NOT_EXPANDED_KINDS = frozenset({'Organization', 'Person'})
UNTYPED_EDGES = frozenset({'MENTIONS'})


def document_node(doc_id: str) -> str:
    """AGE entity id of a document node (relation_resolution.Resolver.endpoint)."""
    return 'doc_' + digest(doc_id)


def search(reader, start: list[tuple[str, str]], start_docs: list[str] = (),
           named: list[tuple[str, str]] = ()) -> dict:
    """Breadth-first expansion from (entity_id, kind) start nodes and from every node with a given
    (kind, name); returns documents with paths and limits."""
    documents: dict[str, list[list[dict]]] = {doc_id: [[]] for doc_id in start_docs}
    paths: dict[str, list[dict]] = {node: [] for node, _ in start}
    visited = {node for node, _ in start}
    frontier = sorted(set(start))
    rounds, limit_reached = 0, False
    while (frontier or (named and rounds == 0)) and rounds < MAX_HOPS:
        rounds += 1
        following = []
        edges = reader.neighbors(frontier) if frontier else []
        if rounds == 1 and named:
            edges += reader.neighbors_named(list(named))
        for edge in edges:
            if edge['type'] in UNTYPED_EDGES:
                continue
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
    """Whole-document change only by the structured `scope_kind` of the edge (E45); free text is
    never interpreted here. Edges without `scope_kind` count as partial and exclude nothing."""
    return edge.get('scope_kind') == 'document'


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
        whole = is_whole_document(edge)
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
                      'date_origin': edge.get('date_origin', 'edge' if edge.get('valid_from') else None),
                      'scope_kind': edge.get('scope_kind'), 'whole_document': whole, 'role': role})
    return reasons, roles
