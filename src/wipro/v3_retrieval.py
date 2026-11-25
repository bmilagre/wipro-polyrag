"""V3 retrieval core (docs/v3-retrieval.md, step 1).

Question -> SLM interpretation with rule checks (E17) -> entity resolution -> exclusions from
confirmed attributes and validity (E16, E19) -> exact cosine search like V1 on the admissible
documents (top-k 5). Graph search (E21) follows in step 2; until then every admissible document is
a candidate, which equals ablation A2. Every decision is recorded per question.
"""
from __future__ import annotations

import time

from .config import digest
from .entity_resolution import Catalog, Entry, resolve_mentions
from .query_interpretation import SlmInterpreter

V3_VERSION = 'v3-retrieval-core-v1'


def build_catalog(rows: dict) -> Catalog:
    entries = []
    for doc in rows['documents']:
        for name in (doc['doc_id'], doc.get('title'), doc.get('document_identifier')):
            if name:
                entries.append(Entry(doc['doc_id'], name, 'Document'))
    entries += [Entry(name, name, 'customer') for name in rows['customers']]
    return Catalog(entries)


class V3Retriever:
    def __init__(self, store, interpreter: SlmInterpreter, *, interval_filter: bool = True):
        self.store, self.interpreter, self.interval_filter = store, interpreter, interval_filter
        self._catalog = None

    def config(self) -> dict:
        return {'version': V3_VERSION, 'interpretation': self.interpreter.config(), 'top_k': 5,
                'interval_filter': self.interval_filter, 'graph': False}

    def config_id(self) -> str:
        return digest(self.config())

    def catalog(self) -> Catalog:
        if self._catalog is None:
            self._catalog = build_catalog(self.store.v3_catalog_rows())
        return self._catalog

    def retrieve(self, query: str, as_of: str | None, embedder, manifest: dict) -> tuple[list[dict], dict]:
        timings, log = {}, {'switches': {'interval_filter': self.interval_filter, 'graph': False},
                            'fallback': []}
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

            started = time.perf_counter()
            validity = interpretation.validity if self.interval_filter else None
            exclusions = self.store.v3_exclusions(
                validity=(validity.start, validity.end) if validity else None,
                customers=customer['matches'] if customer and customer['matches'] else None,
                document_type=interpretation.document_type)
            timings['filter_seconds'] = time.perf_counter() - started
        log['exclusions'] = {'count': len(exclusions),
                             'by_reason': _count_reasons(exclusions),
                             'documents': dict(sorted(exclusions.items()))}

        started = time.perf_counter()
        vector = embedder.embed(query, query=True).vector
        timings['embedding_seconds'] = time.perf_counter() - started
        started = time.perf_counter()
        hits = self.store.search_scoped(vector, manifest, exclude=sorted(exclusions))
        timings['vector_seconds'] = time.perf_counter() - started
        if not hits:
            # Proven exclusions stay in force even if nothing is left (E16).
            log['fallback'].append('no_admissible_chunks')
        return hits, {'retrieval_config_id': self.config_id(), 'v3': log, 'timings': timings}


def _count_reasons(exclusions: dict[str, list[str]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for reasons in exclusions.values():
        for reason in reasons:
            counts[reason] = counts.get(reason, 0) + 1
    return dict(sorted(counts.items()))
