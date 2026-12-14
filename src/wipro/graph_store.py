"""Transactional AGE projection. Only source-owned edges created by this importer are managed."""
import json
from pathlib import Path
import re
import uuid

from psycopg import sql
from psycopg.types.json import Jsonb

from .config import digest
from .relation_resolution import Resolver
from .relation_schema import ENTITY_KINDS, RELATION_TYPES
from .extraction_scoring import norm_date

MANAGER = 'wipro-relations-v1'
DEFAULT_GRAPH = 'wipro_knowledge'


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


class GraphStore:
    def __init__(self, conn, graph=DEFAULT_GRAPH):
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,47}', graph):
            raise ValueError('Graph name must be a simple identifier of at most 48 characters.')
        self.conn, self.graph = conn, graph
        self.prefix = 'wipro_' + uuid.uuid4().hex[:12]
        self.prepared = {}

    def _setup(self):
        if not self.conn.execute("SELECT 1 FROM pg_extension WHERE extname='age'").fetchone():
            raise ValueError('AGE is not installed; run wipro init-graph first.')
        self.conn.execute("LOAD 'age'")
        self.conn.execute("SELECT set_config('search_path', 'ag_catalog,' || current_setting('search_path'), true)")
        self.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (MANAGER + ':' + self.graph,))

    def _exists(self):
        return bool(self.conn.execute('SELECT 1 FROM ag_catalog.ag_graph WHERE name=%s', (self.graph,)).fetchone())

    def initialize(self, migration=Path('database/relations.sql')):
        with self.conn.transaction():
            self.conn.execute('CREATE EXTENSION IF NOT EXISTS age')
            self._setup()
            self.conn.execute(Path(migration).read_text(encoding='utf-8'))
            if not self._exists():
                self.conn.execute('SELECT ag_catalog.create_graph(%s)', (self.graph,))
        return {'initialized': True, 'graph': self.graph}

    def _cypher(self, query, parameters):
        # SQL values are escaped by psycopg; copied text is passed as an agtype map,
        # never concatenated into the Cypher query. Labels come only from allowlists.
        if query not in self.prepared:
            if '$wipro$' in query:
                raise ValueError('Unexpected dollar-quote delimiter in static Cypher template.')
            name = self.prefix + '_' + digest(query)[:12]
            self.conn.execute(sql.SQL('PREPARE {}(ag_catalog.agtype) AS SELECT * FROM ag_catalog.cypher({}, {}, $1) AS (value ag_catalog.agtype)').format(
                sql.Identifier(name), sql.Literal(self.graph), sql.SQL('$wipro$' + query + '$wipro$')), prepare=False)
            self.prepared[query] = name
        rows = self.conn.execute(sql.SQL('EXECUTE {} ({})').format(
            sql.Identifier(self.prepared[query]), sql.Literal(json_text(parameters))), prepare=False).fetchall()
        return [json.loads(row['value']) for row in rows if row['value'] is not None]

    def _cleanup(self):
        for name in self.prepared.values():
            self.conn.execute(sql.SQL('DEALLOCATE {}').format(sql.Identifier(name)), prepare=False)
        self.prepared.clear()

    def _existing_edges(self, doc_id):
        rows = self._cypher('MATCH ()-[r]->() WHERE r.managed_by = $manager AND r.owner_doc_id = $owner '
                            'RETURN {edge_id: r.edge_id, payload_json: r.payload_json}',
                            {'manager': MANAGER, 'owner': doc_id})
        if len({row['edge_id'] for row in rows}) != len(rows):
            raise ValueError('Duplicate managed AGE edge identities; review the graph before synchronizing.')
        return {row['edge_id']: row['payload_json'] for row in rows}

    def _node(self, node):
        if node['kind'] not in ENTITY_KINDS:
            raise ValueError('Unsupported node kind')
        self._cypher(f'MERGE (n:{node["kind"]} {{entity_id: $id}}) '
                     'SET n.name = $name, n.doc_id = $doc_id, n.kind = $kind, n.namespace = $namespace, '
                     'n.managed_by = $manager RETURN n.entity_id',
                     {'id': node['entity_id'], 'name': node['name'], 'doc_id': node.get('doc_id'),
                      'kind': node['kind'], 'namespace': node.get('namespace'), 'manager': MANAGER})

    def _edge(self, edge):
        if edge['type'] not in RELATION_TYPES:
            raise ValueError('Unsupported relationship type')
        source, target = edge['source_node'], edge['target_node']
        self._node(source)
        self._node(target)
        self._cypher(f'MATCH (s:{source["kind"]} {{entity_id: $source}}), (t:{target["kind"]} {{entity_id: $target}}) '
                     f'MERGE (s)-[r:{edge["type"]} {{edge_id: $id}}]->(t) '
                     'SET r.managed_by = $manager, r.owner_doc_id = $owner, r.payload_json = $payload, '
                     'r.role = $role, r.scope = $scope, r.conditions = $conditions, '
                     'r.valid_from = $valid_from, r.valid_to = $valid_to, r.scope_kind = $scope_kind, r.changed_terms = $changed_terms, r.run_id = $run_id, '
                     'r.evidence_chunk_ids = $chunks RETURN r.edge_id',
                     {'source': source['entity_id'], 'target': target['entity_id'], 'id': edge['edge_id'],
                      'manager': MANAGER, 'owner': edge['owner_doc_id'], 'payload': json_text(edge),
                      'role': edge['role'], 'scope': edge['scope'], 'conditions': edge['conditions'],
                      'valid_from': norm_date(edge['valid_from']) if edge['valid_from'] else None,
                      'valid_to': norm_date(edge['valid_to']) if edge['valid_to'] else None,
                      'scope_kind': edge.get('scope_kind'), 'changed_terms': edge.get('changed_terms'), 'run_id': edge['provenance']['run_id'],
                      'chunks': sorted({chunk for evidence in edge['evidence'] for chunk in evidence['chunk_ids']})})

    def sync(self, run, *, dry_run=False, namespace=None, rules=()):
        if namespace is not None and (not isinstance(namespace, str) or not namespace.strip() or '\0' in namespace):
            raise ValueError('Entity namespace must be a nonempty string without NUL.')
        if run.provenance.get('manifest', {}).get('complete') is not True:
            raise ValueError('Incomplete relation run cannot synchronize graph data.')
        counts = {'documents': len(run.rows), 'edges_inserted': 0, 'edges_updated': 0,
                  'edges_unchanged': 0, 'edges_deleted': 0, 'edges_retained_due_to_pending': 0,
                  'unresolved_candidates': 0, 'jsonb_updated': 0, 'dry_run': dry_run, 'graph': self.graph,
                  'rules': list(rules)}
        try:
            with self.conn.transaction():
                self._setup()
                if not self._exists():
                    raise ValueError('Graph does not exist; run wipro init-graph first.')
                column = self.conn.execute("SELECT 1 FROM pg_attribute WHERE attrelid='documents'::regclass AND attname='relation_candidates' AND NOT attisdropped").fetchone()
                if not column:
                    raise ValueError('Relation JSONB column is missing; run wipro init-graph first.')
                documents = self.conn.execute('SELECT doc_id,title,original_text_sha256,attributes FROM documents').fetchall()
                resolver = Resolver(documents, namespace or self.graph, rules)
                plans = []
                for doc_id, row in sorted(run.rows.items()):
                    document = self.conn.execute('SELECT * FROM documents WHERE doc_id=%s FOR UPDATE', (doc_id,)).fetchone()
                    if document is None:
                        raise ValueError(f'{doc_id}: source document has not been imported.')
                    if not isinstance(document['relation_candidates'], dict):
                        raise ValueError('Unexpected existing relation JSONB format; review before importing.')
                    chunks = self.conn.execute('SELECT chunk_id,char_start,char_end FROM chunks WHERE doc_id=%s ORDER BY chunk_index', (doc_id,)).fetchall()
                    payload, edges = resolver.resolve(row, document, chunks, run.provenance)
                    plans.append((document, payload, edges))
                for document, payload, edges in plans:
                    doc_id = document['doc_id']
                    existing = self._existing_edges(doc_id)
                    desired = {edge['edge_id']: edge for edge in edges}
                    obsolete = set(existing) - set(desired)
                    counts['unresolved_candidates'] += sum(candidate['status'] != 'confirmed' for candidate in payload['candidates'])
                    if not payload['can_replace']:
                        counts['edges_retained_due_to_pending'] += len(obsolete)
                        obsolete = set()
                    counts['edges_deleted'] += len(obsolete)
                    for edge_id in sorted(obsolete):
                        if not dry_run:
                            self._cypher('MATCH ()-[r]->() WHERE r.managed_by=$manager AND r.owner_doc_id=$owner '
                                         'AND r.edge_id=$id DELETE r', {'manager': MANAGER, 'owner': doc_id, 'id': edge_id})
                    for edge_id, edge in desired.items():
                        if existing.get(edge_id) == json_text(edge):
                            counts['edges_unchanged'] += 1
                            continue
                        counts['edges_updated' if edge_id in existing else 'edges_inserted'] += 1
                        if not dry_run:
                            self._edge(edge)
                    if document['relation_candidates'] != payload:
                        counts['jsonb_updated'] += 1
                        if not dry_run:
                            self.conn.execute('UPDATE documents SET relation_candidates=%s WHERE doc_id=%s', (Jsonb(payload), doc_id))
            return counts
        finally:
            self._cleanup()


class GraphReader:
    """Read-only AGE access for V3 (docs/v3-retrieval.md, Ansatz B). Takes no locks.

    Every query is a parameterized Cypher template with node and edge labels from the allowlist
    and a property map on the anchor node; AGE then uses the per-label GIN and start/end indexes
    (an unlabeled, undirected pattern scans every label table: about 30 s instead of a few ms on
    wipro_v3).
    """
    _EDGE = ('{type: label(r), edge_id: r.edge_id, other: m.entity_id, other_kind: label(m), '
             'other_doc_id: m.doc_id, scope: r.scope, role: r.role, conditions: r.conditions, '
             'valid_from: r.valid_from, valid_to: r.valid_to}')

    def __init__(self, conn, graph=DEFAULT_GRAPH):
        self.store = GraphStore(conn, graph)
        self.conn = conn
        self.graph = graph

    def _read(self, queries):
        """Run [(query, parameters)] in one read transaction; returns one result list per query."""
        # Cleanup after the transaction, as in GraphStore.sync: prepared statements survive a rollback,
        # and a DEALLOCATE inside an aborted transaction would replace the actual AGE error.
        try:
            with self.conn.transaction():
                if not self.conn.execute("SELECT 1 FROM pg_extension WHERE extname='age'").fetchone():
                    raise ValueError('AGE is not installed; run wipro init-graph first.')
                self.conn.execute("LOAD 'age'")
                self.conn.execute("SELECT set_config('search_path', 'ag_catalog,' || current_setting('search_path'), true)")
                if not self.store._exists():
                    raise ValueError(f'Graph {self.store.graph} does not exist; run wipro init-graph first.')
                return [self.store._cypher(query, parameters) for query, parameters in queries]
        finally:
            self.store._cleanup()

    @staticmethod
    def _labels(kind: str, types) -> list[str]:
        if kind not in ENTITY_KINDS:
            raise ValueError(f'Unsupported node kind {kind!r}')
        unknown = set(types) - set(RELATION_TYPES)
        if unknown:
            raise ValueError(f'Unsupported edge types {sorted(unknown)}')
        return sorted(set(types))

    def nodes(self) -> list[dict]:
        """All non-document entity nodes with name and label (for entity resolution)."""
        return self._read([('MATCH (n) WHERE label(n) <> $document AND n.name IS NOT NULL '
                            'RETURN {entity_id: n.entity_id, name: n.name, kind: label(n)}',
                            {'document': 'Document'})])[0]

    def neighbors(self, nodes: list[tuple[str, str]], types) -> list[dict]:
        """Edges of the given types in both directions around (entity_id, kind) nodes."""
        queries, keys = [], []
        for entity_id, kind in sorted(set(nodes)):
            for relation in self._labels(kind, types):
                for outgoing, pattern in ((True, f'-[r:{relation}]->'), (False, f'<-[r:{relation}]-')):
                    queries.append((f'MATCH (n:{kind} {{entity_id: $id}}){pattern}(m) RETURN ' + self._EDGE,
                                    {'id': entity_id}))
                    keys.append((entity_id, outgoing))
        if not queries:
            return []
        return [{**edge, 'node': entity_id, 'outgoing': outgoing}
                for (entity_id, outgoing), rows in zip(keys, self._read(queries)) for edge in rows]

    def neighbors_named(self, names: list[tuple[str, str]], types) -> list[dict]:
        """Edges of the given types around every node of a kind with exactly this stored name.

        Organizations without legal form exist once per document (namespace), e.g. 2'190 nodes
        named "Redwood"; one query per (kind, name, type, direction) instead of one per node.
        """
        queries, keys = [], []
        for kind, name in sorted(set(names)):
            for relation in self._labels(kind, types):
                for outgoing, pattern in ((True, f'-[r:{relation}]->'), (False, f'<-[r:{relation}]-')):
                    queries.append((f'MATCH (n:{kind} {{name: $name}}){pattern}(m) RETURN '
                                    + self._EDGE[:-1] + ', node: n.entity_id}', {'name': name}))
                    keys.append(outgoing)
        if not queries:
            return []
        return [{**edge, 'outgoing': outgoing} for outgoing, rows in zip(keys, self._read(queries)) for edge in rows]

    def parties(self) -> list[dict]:
        """Contract parties per contract document: Document -DESCRIBES-> Contract -HAS_PARTY-> Organization (E47)."""
        return self._read([('MATCH (d:Document)-[:DESCRIBES]->(c:Contract)-[r:HAS_PARTY]->(o:Organization) '
                            'RETURN {doc_id: d.doc_id, party: o.name, role: r.role}', {})])[0]

    def version_edges(self, doc_ids: list[str]) -> list[dict]:
        """AMENDS/SUPERSEDES edges that touch one of the documents (source or target)."""
        queries = []
        for doc_id in sorted(set(doc_ids)):
            for relation in ('AMENDS', 'SUPERSEDES'):
                for pattern in (f'(d:Document {{doc_id: $id}})-[r:{relation}]->(o:Document)',
                                f'(d:Document {{doc_id: $id}})<-[r:{relation}]-(o:Document)'):
                    queries.append((f'MATCH {pattern} RETURN {{type: label(r), edge_id: r.edge_id, '
                                    'start: startNode(r).doc_id, end: endNode(r).doc_id, scope: r.scope, '
                                    'scope_kind: r.scope_kind, changed_terms: r.changed_terms, conditions: r.conditions, '
                                    'valid_from: r.valid_from, valid_to: r.valid_to}',
                                    {'id': doc_id}))
        edges = {}
        for rows in (self._read(queries) if queries else []):
            for row in rows:
                start, end = row.pop('start'), row.pop('end')
                edges[row['edge_id']] = {**row, 'source_doc_id': start, 'target_doc_id': end}
        return list(edges.values())
