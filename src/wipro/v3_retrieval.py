"""V3 retrieval (docs/v3-retrieval.md).

Question -> SLM interpretation with rule checks (E17) -> entity resolution -> graph search in AGE
(Ansatz B, E21) -> exclusions from confirmed attributes, validity and version edges (E16, E19,
E22) -> exact cosine search like V1 on the admissible candidates (top-k 5). Without a graph
reader (ablation A2) AGE is not used at all. Every decision is recorded per question.
"""
from __future__ import annotations

import time

from .config import digest
from .entity_resolution import Catalog, Entry, resolve_mentions
from .graph_search import document_node, edge_exclusions, search as graph_search
from .query_interpretation import SlmInterpreter

V3_VERSION = 'v3-retrieval-v2'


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
        return {'version': V3_VERSION, 'interpretation': self.interpreter.config(), 'top_k': 5,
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
            log['entities'], log['customer'] = entities, customer
            if not any(e['matches'] for e in entities):
                log['fallback'].append('no_entity_resolved')
            elif self.graph:
                started = time.perf_counter()
                candidates = self._graph_candidates(entities, log)
                timings['graph_seconds'] = time.perf_counter() - started

            started = time.perf_counter()
            period = interpretation.validity
            interval = period if self.interval_filter else None
            exclusions = self.store.v3_exclusions(
                validity=(interval.start, interval.end) if interval else None,
                customers=customer['matches'] if customer and customer['matches'] else None,
                document_type=interpretation.document_type)
            if candidates and period and interpretation.intent != 'contradiction':
                edges = self.graph.version_edges(sorted(candidates))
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
        admissible = sorted(set(candidates) - set(exclusions)) if candidates else None
        if candidates is not None and not admissible:
            # Graph gave no admissible candidate: vector search on everything minus proven exclusions.
            log['fallback'].append('no_admissible_graph_candidates' if candidates else 'graph_found_no_documents')
            admissible = None
        log['candidates'] = len(admissible) if admissible is not None else 'all'
        hits = self.store.search_scoped(vector, manifest, include=admissible, exclude=sorted(exclusions))
        timings['vector_seconds'] = time.perf_counter() - started
        if not hits:
            # Proven exclusions stay in force even if nothing is left (E16).
            log['fallback'].append('no_admissible_chunks')
        return hits, {'retrieval_config_id': self.config_id(), 'v3': log, 'timings': timings}


    def _graph_candidates(self, entities: list[dict], log: dict) -> set[str]:
        """Documents of the most specific resolved mention, narrowed by every further mention."""
        groups = []
        for entity in entities:
            if not entity['matches']:
                continue
            docs = [m['key'] for m in entity['matches'] if m['kind'] == 'Document']
            nodes = [m['key'] for m in entity['matches'] if m['kind'] != 'Document']
            result = graph_search(self.graph, nodes + [document_node(d) for d in docs], docs)
            groups.append({'text': entity['text'], 'kind': entity['kind'], 'rounds': result['rounds'],
                           'limit_reached': result['limit_reached'], 'nodes_visited': result['nodes_visited'],
                           'documents': result['documents']})
        candidates = set(groups[0]['documents']) if groups else set()
        for group in groups[1:]:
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


def _count_reasons(exclusions: dict[str, list[str]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for reasons in exclusions.values():
        for reason in reasons:
            counts[reason] = counts.get(reason, 0) + 1
    return dict(sorted(counts.items()))
