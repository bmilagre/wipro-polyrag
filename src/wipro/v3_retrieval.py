"""V3 retrieval (docs/v3-retrieval.md).

Question -> SLM interpretation with rule checks (E17) -> entity resolution -> graph search in AGE
over the contract family (Ansatz B, E21, E47) -> exclusions from confirmed attributes, validity,
service period, parties and version edges (E16, E19, E22, E45, E46) -> exact cosine search like
V1: admissible graph candidates first, the remaining places from all admissible documents (A').
Without a graph reader (ablation A2) AGE is not used at all. Every decision is recorded per
question.
"""
from __future__ import annotations

import re
import time

from .config import digest
from .document_category import admitted_types
from .entity_resolution import Catalog, Entry, resolve_mentions, without_legal_form
from .graph_search import FOLLOWED, document_node, edge_exclusions, search as graph_search, version_facts
from .query_interpretation import _MONTH, Period, SlmInterpreter, asks_past, parse_period

V3_VERSION = 'v3-retrieval-v7'
TOP_K = 5
# The organization whose knowledge base the corpus is (as customer_confirmation, E43). It is a
# party of every contract, so it neither starts a graph search nor tells documents apart.
OWN_ORGANISATION = 'redwood inference'
# Questions about the end or renewal of a term: a later change is already agreed (E46 finding).
_TERM_END = re.compile(r'\b(?:end\w*|expir\w*|terminat\w*|renew\w*|term|laufzeit\w*|ablauf\w*|kündig\w*)\b', re.I)
# Questions that compare a document with another one ("does the invoice match the contract?"): the
# named document type is one side of the comparison and excludes nothing.
# Billing month named in the question ("invoiced for November 2025"): the service period an invoice
# must cover (E46, from PR #23). Without it the validity period is used.
_BILLED = re.compile(r'\b(?:invoiced|billed|charged|invoices?|billing)\s+(?:for|in)\s+(?:the\s+month\s+of\s+)?'
                     r'(?P<month>' + _MONTH + r'\s+\d{4})', re.I)
_COMPARISON = re.compile(r'\b(?:match\w*|compar\w*|consistent|differ\w*|discrepan\w*|deviat\w*|abweich\w*|übereinstimm\w*|vergleich\w*|entsprich\w*)\b', re.I)


def _same_organization(a: str, b: str) -> bool:
    """Equal without legal form, or one name is the word-exact beginning of the other."""
    a, b = without_legal_form(a), without_legal_form(b)
    return bool(a) and bool(b) and ((a + ' ').startswith(b + ' ') or (b + ' ').startswith(a + ' '))


def is_own(name: str) -> bool:
    return _same_organization(name, OWN_ORGANISATION)


def asks_term_end(sought_fact: str | None, question: str) -> bool:
    """A question about the current or coming end of a term; a past-tense question ("which end
    applied on ...") asks what held then, and a later agreement did not hold yet."""
    return bool(_TERM_END.search(sought_fact or question)) and not asks_past(question)


def billing_period(query: str) -> Period | None:
    match = _BILLED.search(query)
    period = parse_period(match.group('month')) if match else None
    return period if period and period.precision == 'month' else None


def asks_comparison(question: str) -> bool:
    return bool(_COMPARISON.search(question))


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
    def __init__(self, store, interpreter: SlmInterpreter, *, interval_filter: bool = True, graph=None,
                 type_family: bool = False, fill_graph_only: bool = False, version_context: bool = False,
                 refresh_on_change: bool = False):
        self.store, self.interpreter, self.interval_filter = store, interpreter, interval_filter
        # serve: reload catalog and parties after imports/graph syncs; evaluate keeps one load per run
        self.refresh_on_change = refresh_on_change
        self._stamp = None
        self.graph = graph          # GraphReader; None = ablation A2
        self.type_family = type_family   # ablation V3-T (E52); False = frozen V3 (E51)
        self.fill_graph_only = fill_graph_only    # ablation V3-G (E53): no filling from outside the graph candidates
        self.version_context = version_context    # ablation V3-G (E53): version links go to the answer prompt
        self._catalog = None
        self._parties = None

    def config(self) -> dict:
        from .document_category import CONTRACT_FAMILY, SAME_TERM
        from .graph_search import MAX_HOPS
        config = {'version': V3_VERSION, 'interpretation': self.interpreter.config(), 'top_k': TOP_K,
                  'ranking': 'graph_first_then_all_admissible', 'own_organisation': OWN_ORGANISATION,
                  'interval_filter': self.interval_filter,
                  'graph': {'max_hops': MAX_HOPS, 'followed': list(FOLLOWED), 'graph': self.graph.graph}
                  if self.graph else False}
        if self.type_family:    # only then, so the frozen V3 keeps its configuration ID (E51)
            config['type_rule'] = {'name': 'V3-T', 'contract_family': list(CONTRACT_FAMILY),
                                   'same_term': [list(group) for group in SAME_TERM]}
        if self.fill_graph_only or self.version_context:    # only then, so V3 and V3-T keep their IDs
            config['graph_rule'] = {'name': 'V3-G', 'fill_graph_only': self.fill_graph_only,
                                    'version_context': self.version_context}
        vector_index = getattr(self.store, 'vector_search_config', lambda: None)()
        if vector_index:    # only with an ANN index, so the exact V3 variants keep their IDs
            config['vector_index'] = vector_index
        return config

    def config_id(self) -> str:
        return digest(self.config())

    def refresh_if_changed(self) -> bool:
        """Drop cached catalog and parties when documents or the graph were written since the last load."""
        stamp_of = getattr(self.store, 'v3_data_stamp', None)
        if not self.refresh_on_change or stamp_of is None:
            return False
        stamp = stamp_of(self.graph.graph if self.graph else None)
        changed = self._stamp is not None and stamp != self._stamp
        if changed:
            self._catalog = self._parties = None
        self._stamp = stamp
        return changed

    def catalog(self) -> Catalog:
        if self._catalog is None:
            nodes = self.graph.nodes() if self.graph else []
            self._catalog = build_catalog(self.store.v3_catalog_rows(), nodes)
        return self._catalog

    def parties(self) -> dict[str, set[str]]:
        """Confirmed parties per document (JSONB) plus contract parties from the graph (HAS_PARTY)."""
        if self._parties is None:
            parties = {doc: set(names) for doc, names in self.store.v3_parties().items()}
            for row in (self.graph.parties() if self.graph else []):
                parties.setdefault(row['doc_id'], set()).add(row['party'])
            self._parties = parties
        return self._parties

    def retrieve(self, query: str, as_of: str | None, embedder, manifest: dict) -> tuple[list[dict], dict]:
        timings, log = {}, {'switches': {'interval_filter': self.interval_filter, 'graph': bool(self.graph),
                                         'type_family': self.type_family,
                                         **({'fill_graph_only': self.fill_graph_only,
                                             'version_context': self.version_context}
                                            if self.fill_graph_only or self.version_context else {})},
                            'fallback': []}
        candidates = None
        self.refresh_if_changed()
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
            later = asks_term_end(interpretation.sought_fact, query)
            comparison = asks_comparison(query)
            billed = billing_period(query) if self.interval_filter else None   # A1: no time window
            asked_type = None if comparison else interpretation.document_type
            admitted = admitted_types(asked_type) if self.type_family and asked_type else ()
            log['term_end'], log['comparison'] = later, comparison
            log['billing_period'] = billed.as_dict() if billed else None
            if self.type_family:
                log['admitted_types'] = list(admitted)
            exclusions = self.store.v3_exclusions(
                validity=(interval.start, interval.end) if interval else None,
                customers=customer['matches'] if customer and customer['matches'] else None,
                document_type=asked_type, later_changes=later,
                drafts=interpretation.intent != 'contradiction',
                service=(billed.start, billed.end) if billed else None,
                **({'admitted_types': admitted} if admitted else {}))
            organizations = self._question_organizations(entities, customer)
            log['organizations'] = sorted(organizations)
            if organizations:
                for doc_id, names in self.parties().items():
                    others = {n for n in names if not is_own(n)}
                    if others and not any(_same_organization(n, o) for n in others for o in organizations):
                        exclusions.setdefault(doc_id, []).append('party')
            if candidates and period and interpretation.intent != 'contradiction':
                edges = self.graph.version_edges(sorted(candidates))
                dates = self.store.v3_valid_from([e['source_doc_id'] for e in edges])
                edge_reasons, log['version_edges'] = edge_exclusions(
                    edges, period, interpretation.sought_fact, source_valid_from=dates, later_changes=later)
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
        # V3-G: when the graph reached admissible documents, nothing from outside the family fills the context.
        if len(hits) < TOP_K and not (self.fill_graph_only and admissible):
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
        facts = []
        if self.version_context and self.graph and hit_docs:
            edges = self.graph.version_edges(sorted(hit_docs))
            facts = version_facts(edges, hit_docs, self.store.v3_valid_from([e['source_doc_id'] for e in edges]))
            log['version_facts'] = facts
        if not hits:
            # Proven exclusions stay in force even if nothing is left (E16).
            log['fallback'].append('no_admissible_chunks')
        return hits, {'retrieval_config_id': self.config_id(), 'v3': log, 'timings': timings,
                      **({'version_facts': facts} if self.version_context else {})}


    @staticmethod
    def _question_organizations(entities: list[dict], customer: dict | None) -> set[str]:
        """Names of the organizations the question names, without the own organization."""
        names = {m['name'] for e in entities for m in e['matches'] if m['kind'] == 'Organization'}
        names |= set(customer['matches']) if customer and customer['matches'] else set()
        return {n for n in names if not is_own(n)}

    def _graph_candidates(self, entities: list[dict], log: dict) -> set[str]:
        """Documents of the most specific mention that reaches documents, narrowed by every further
        mention that reaches documents. The own organization starts no search."""
        groups = []
        for entity in entities:
            if not entity['matches']:
                continue
            if entity['kind'] == 'Organization' and all(is_own(m['name']) for m in entity['matches']):
                groups.append({'text': entity['text'], 'kind': entity['kind'], 'skipped': 'own_organisation',
                               'documents': {}})
                continue
            docs = [m['key'] for m in entity['matches'] if m['kind'] == 'Document']
            # Graph nodes are reached by their stored name: all matches share it (exact rule) or
            # there is exactly one name (legal_form, name_prefix).
            named = sorted({(m['kind'], m['name']) for m in entity['matches']
                            if m['kind'] not in ('Document', 'customer')})
            result = graph_search(self.graph, [(document_node(d), 'Document') for d in docs], docs, named)
            groups.append({'text': entity['text'], 'kind': entity['kind'], 'rounds': result['rounds'],
                           'limit_reached': result['limit_reached'], 'nodes_visited': result['nodes_visited'],
                           'documents': result['documents']})
        reaching = [g for g in groups if g['documents']]
        candidates = set(reaching[0]['documents']) if reaching else set()
        for group in reaching[1:]:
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
