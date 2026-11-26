"""V3 retrieval (docs/v3-retrieval.md).

Question -> SLM interpretation with rule checks (E17) -> entity resolution -> graph search in AGE
(Ansatz B, E21) -> exclusions from confirmed attributes, validity and version edges (E16, E19,
E22) -> exact cosine search like V1 on the admissible candidates (top-k 5). Without a graph
reader (ablation A2) AGE is not used at all. Every decision is recorded per question.
"""
from __future__ import annotations

import re
import time

from .config import digest
from .entity_resolution import Catalog, Entry, resolve_mentions
from .graph_search import document_node, edge_exclusions, search as graph_search
from .query_interpretation import _MONTH, Period, SlmInterpreter, parse_period

V3_VERSION = 'v3-retrieval-v5'
TOP_K = 5
# Billing month named in the question ("invoiced for November 2025"): the service period an invoice
# must cover (E46). Without it the validity period is used.
_BILLED = re.compile(r'\b(?:invoiced|billed|charged|invoices?|billing)\s+(?:for|in)\s+(?:the\s+month\s+of\s+)?'
                     r'(?P<month>' + _MONTH + r'\s+\d{4})', re.I)
# The question asks for the end of a term: a later-valid amendment that extends it is needed
# (E46 finding "Laufzeitende"), so documents valid only after the date are not excluded.
_TERM_END = re.compile(r'\b(?:end|ends|expiry|expiration|expires?)\b[^?]{0,60}\bterm\b'
                       r'|\bterm\b[^?]{0,40}\b(?:end|ends|expir\w*)\b', re.I)


def billing_period(query: str) -> Period | None:
    match = _BILLED.search(query)
    period = parse_period(match.group('month')) if match else None
    return period if period and period.precision == 'month' else None


def asks_term_end(query: str) -> bool:
    return bool(_TERM_END.search(query))


def build_catalog(rows: dict, nodes: list[dict] = ()) -> Catalog:
    entries = []
    for doc in rows['documents']:
        for name in (doc['doc_id'], doc.get('title'), doc.get('document_identifier')):
            if name:
                entries.append(Entry(doc['doc_id'], name, 'Document'))
    entries += [Entry(name, name, 'customer') for name in rows['customers']]
    entries += [Entry(node['entity_id'], node['name'], node['kind']) for node in nodes if node.get('name')]
    return Catalog(entries)


class V3Retriever:
    def __init__(self, store, interpreter: SlmInterpreter, *, interval_filter: bool = True, graph=None):
        self.store, self.interpreter, self.interval_filter = store, interpreter, interval_filter
        self.graph = graph          # GraphReader; None = ablation A2
        self._catalog = None

    def config(self) -> dict:
        from .graph_search import MAX_HOPS
        return {'version': V3_VERSION, 'interpretation': self.interpreter.config(), 'top_k': TOP_K,
                'ranking': 'typed_graph_first_then_all_admissible',
                'interval_filter': self.interval_filter,
                'graph': {'max_hops': MAX_HOPS, 'graph': self.graph.graph} if self.graph else False}

    def config_id(self) -> str:
        return digest(self.config())

    def catalog(self) -> Catalog:
        if self._catalog is None:
            nodes = self.graph.nodes() if self.graph else []
            self._catalog = build_catalog(self.store.v3_catalog_rows(), nodes)
        return self._catalog

    def retrieve(self, query: str, as_of: str | None, embedder, manifest: dict) -> tuple[list[dict], dict]:
        timings, log = {}, {'switches': {'interval_filter': self.interval_filter, 'graph': bool(self.graph)},
                            'fallback': []}
        candidates = None
        started = time.perf_counter()
        interpretation, raw = self.interpreter.interpret(query, as_of)
        timings['interpretation_seconds'] = time.perf_counter() - started
        log['interpretation'] = {**interpretation.as_dict(), **raw}

        exclusions: dict[str, list[str]] = {}
        if not interpretation.valid:
            log['fallback'].append('technical_failure' if 'technical_failure' in raw else 'interpretation_invalid')
        else:
            started = time.perf_counter()
            catalog = self.catalog()
            entities = resolve_mentions(catalog, interpretation.entities)
            customer = None
            if interpretation.customer:
                customer = {'text': interpretation.customer, **catalog.resolve(interpretation.customer, ('customer',))}
                customer['matches'] = [e.name for e in customer['matches']]
            timings['resolution_seconds'] = time.perf_counter() - started
            log['entities'], log['customer'] = [_compact(e) for e in entities], customer
            if not any(e['matches'] for e in entities):
                log['fallback'].append('no_entity_resolved')
            elif self.graph:
                started = time.perf_counter()
                candidates = self._graph_candidates(entities, log)
                timings['graph_seconds'] = time.perf_counter() - started

            started = time.perf_counter()
            period = interpretation.validity
            interval = period if self.interval_filter else None
            billed = billing_period(query)
            service = (billed or interval) if self.interval_filter else None   # A1: no time window
            keep_future = asks_term_end(query)
            contradiction = interpretation.intent == 'contradiction'
            log['time_rules'] = {'billing_period': billed.as_dict() if billed else None,
                                 'service_period_check': service.as_dict() if service else None,
                                 'term_end_keeps_future': keep_future, 'drafts_excluded': not contradiction}
            exclusions = self.store.v3_exclusions(
                validity=(interval.start, interval.end) if interval else None,
                customers=customer['matches'] if customer and customer['matches'] else None,
                document_type=interpretation.document_type,
                period=(service.start, service.end) if service else None,
                keep_future=keep_future, drafts=not contradiction)
            if candidates and period and not contradiction:
                edges = self.graph.version_edges(sorted(candidates))
                # An undated edge takes the confirmed start of the changing document (E45/E46).
                undated = sorted({e['source_doc_id'] for e in edges if not e.get('valid_from')})
                starts = self.store.v3_confirmed_starts(undated)
                for edge in edges:
                    if not edge.get('valid_from') and edge['source_doc_id'] in starts:
                        edge['valid_from'] = starts[edge['source_doc_id']]
                        edge['date_origin'] = 'source_document'
                edge_reasons, log['version_edges'] = edge_exclusions(edges, period, interpretation.sought_fact)
                for doc_id, reasons in edge_reasons.items():
                    exclusions.setdefault(doc_id, []).extend(reasons)
            timings['filter_seconds'] = time.perf_counter() - started
        log['exclusions'] = {'count': len(exclusions),
                             'by_reason': _count_reasons(exclusions),
                             'documents': dict(sorted(exclusions.items()))}

        started = time.perf_counter()
        vector = embedder.embed(query, query=True).vector
        timings['embedding_seconds'] = time.perf_counter() - started
        started = time.perf_counter()
        # Graph candidates take precedence; the remaining places come from every admissible document.
        # Documents the graph did not reach are not invalid (E21); proven exclusions always apply (E16).
        admissible = sorted(set(candidates) - set(exclusions)) if candidates else []
        if candidates is not None and not admissible:
            log['fallback'].append('no_admissible_graph_candidates' if candidates else 'graph_found_no_documents')
        log['candidates'] = len(admissible)
        hits = []
        if admissible:
            hits = [{**hit, 'source': 'graph'} for hit in
                    self.store.search_scoped(vector, manifest, include=admissible, exclude=sorted(exclusions))]
        if len(hits) < TOP_K:
            seen = {hit['chunk_id'] for hit in hits}
            fill = self.store.search_scoped(vector, manifest, exclude=sorted(exclusions), limit=2 * TOP_K)
            hits += [{**hit, 'source': 'all_admissible'} for hit in fill if hit['chunk_id'] not in seen][:TOP_K - len(hits)]
        log['hits_by_source'] = _count([hit['source'] for hit in hits])
        # Paths are logged for the documents that reached the context only (a name like "Redwood"
        # reaches thousands of documents).
        hit_docs = {hit['doc_id'] for hit in hits}
        for group in log.get('graph', []):
            group['paths'] = {d: p for d, p in group['paths'].items() if d in hit_docs}
        timings['vector_seconds'] = time.perf_counter() - started
        if not hits:
            # Proven exclusions stay in force even if nothing is left (E16).
            log['fallback'].append('no_admissible_chunks')
        return hits, {'retrieval_config_id': self.config_id(), 'v3': log, 'timings': timings}


    def _graph_candidates(self, entities: list[dict], log: dict) -> set[str]:
        """Documents of the most specific mention with a typed path, narrowed by every further one.

        A mention whose nodes have no typed edge (e.g. a location only mentioned in documents)
        neither starts nor narrows the candidates; it is logged as `no_typed_path`.
        """
        groups = []
        for entity in entities:
            if not entity['matches']:
                continue
            docs = [m['key'] for m in entity['matches'] if m['kind'] == 'Document']
            # Graph nodes are reached by their stored name: all matches share it (exact rule) or
            # there is exactly one match (legal_form, name_prefix).
            named = sorted({(m['kind'], m['name']) for m in entity['matches'] if m['kind'] != 'Document'})
            result = graph_search(self.graph, [(document_node(d), 'Document') for d in docs], docs, named)
            groups.append({'text': entity['text'], 'kind': entity['kind'], 'rounds': result['rounds'],
                           'limit_reached': result['limit_reached'], 'nodes_visited': result['nodes_visited'],
                           'documents': result['documents']})
        for group in groups:
            if not group['documents']:
                group['no_typed_path'] = True
        typed = [g for g in groups if g['documents']]
        candidates = set(typed[0]['documents']) if typed else set()
        for group in typed[1:]:
            narrowed = candidates & set(group['documents'])
            if narrowed:
                candidates = narrowed
            else:
                log['fallback'].append('constraint_ignored')
                group['ignored'] = True
        log['graph'] = [{**{k: v for k, v in g.items() if k != 'documents'},
                         'document_count': len(g['documents']),
                         'paths': {d: p for d, p in sorted(g['documents'].items()) if d in candidates}}
                        for g in groups]
        return candidates


MAX_LOGGED_MATCHES = 10


def _compact(entity: dict) -> dict:
    """Log the match count and distinct names; a name like "Redwood" can match 2'000+ nodes."""
    matches = entity['matches']
    return {**entity, 'match_count': len(matches),
            'match_names': sorted({m['name'] for m in matches})[:MAX_LOGGED_MATCHES],
            'matches': matches[:MAX_LOGGED_MATCHES]}


def _count(values: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items()))


def _count_reasons(exclusions: dict[str, list[str]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for reasons in exclusions.values():
        for reason in reasons:
            counts[reason] = counts.get(reason, 0) + 1
    return dict(sorted(counts.items()))
