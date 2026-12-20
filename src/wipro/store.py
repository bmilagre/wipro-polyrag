from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from itertools import islice
import math
from pathlib import Path
import re
import time

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .chunking import chunk_text
from .config import digest, text_hash
from .corpus import Document
from .embedding import DEFAULT_BATCH_SIZE, validate_batch_size, validate_vector
from .fusion import RRF_CONFIG, rrf_fuse
from .extraction_import import import_action


DEFAULT_DOCUMENT_BATCH_SIZE = 64

# Vector search access path. "exact" is the frozen reference of all measurements (V1/V2/V3);
# "hnsw"/"ivfflat" are approximate and require the index from database/vector-<mode>.sql.
VECTOR_INDEX_MODES = ("exact", "hnsw", "ivfflat")
DEFAULT_HNSW_EF_SEARCH = 400    # docs/performance.md: 99.7 % of the exact top 5 at ca. 16 ms
DEFAULT_IVFFLAT_PROBES = 80     # docs/performance.md: 97 % of the exact top 5 at ca. 33 ms


@dataclass(frozen=True)
class VectorSearch:
    mode: str = "exact"
    ef_search: int = DEFAULT_HNSW_EF_SEARCH    # hnsw only
    probes: int = DEFAULT_IVFFLAT_PROBES       # ivfflat only

    def __post_init__(self):
        if self.mode not in VECTOR_INDEX_MODES:
            raise ValueError(f"vector index mode must be one of {', '.join(VECTOR_INDEX_MODES)}.")
        for name, value, upper in (("ef_search", self.ef_search, 1000), ("probes", self.probes, 32768)):
            if type(value) is not int or not 1 <= value <= upper:
                raise ValueError(f"{name} must be an integer between 1 and {upper}.")


@dataclass
class IngestStats:
    started_at: float = field(default_factory=time.perf_counter)
    preparation_seconds: float = 0.0
    lookup_seconds: float = 0.0
    embedding_seconds: float = 0.0
    write_seconds: float = 0.0
    embedded_chunks: int = 0
    embedding_groups: int = 0
    embedding_requests: int = 0
    extraction_updates: int = 0
    extraction_unchanged: int = 0

    def summary(self, *, new_documents: int) -> dict:
        elapsed = max(time.perf_counter() - self.started_at, 1e-9)
        return {
            "elapsed_seconds": round(elapsed, 6),
            "preparation_seconds": round(self.preparation_seconds, 6),
            "lookup_seconds": round(self.lookup_seconds, 6),
            "embedding_seconds": round(self.embedding_seconds, 6),
            "write_seconds": round(self.write_seconds, 6),
            "embedded_chunks": self.embedded_chunks,
            "embedding_groups": self.embedding_groups,
            "embedding_requests": self.embedding_requests,
            "extraction_updates": self.extraction_updates,
            "extraction_unchanged": self.extraction_unchanged,
            "new_documents_per_second": round(new_documents / elapsed, 6),
            "embedded_chunks_per_second": round(self.embedded_chunks / elapsed, 6),
        }


def schema_sql(path: Path, dimension: int) -> str:
    """Render the existing psql schema for psycopg without maintaining a second DDL."""
    if type(dimension) is not int or not 1 <= dimension <= 16000:
        raise ValueError("Unsupported embedding dimension.")
    source = path.read_text(encoding="utf-8")
    source = source[source.index("BEGIN;"):source.index("\nCOMMIT;")]
    source = source.replace("BEGIN;", "", 1)
    start = source.index("-- psql setzt")
    end = source.index("CREATE TABLE documents")
    source = source[:start] + source[end:]
    source, changes = re.subn(
        r"SELECT format\(\s*'ALTER TABLE chunks ADD COLUMN embedding vector\(%s\) NOT NULL',"
        r"\s*:'embedding_dim'::integer\s*\) \\gexec",
        f"ALTER TABLE chunks ADD COLUMN embedding vector({dimension}) NOT NULL;",
        source,
    )
    if changes != 1 or "\\gexec" in source or "\\if" in source:
        raise ValueError("Schema template changed; review the renderer before applying.")
    return source


def corpus_state(row: dict) -> str:
    """Identity of the imported corpus: the base file hash, plus completed extensions if any.

    Without extensions this equals the base hash, so existing BM25 manifests stay valid.
    """
    extensions = [e["sha256"] for e in (row.get("corpus_extensions") or []) if e.get("status") == "complete"]
    if not extensions:
        return row["corpus_sha256"]
    return digest({"base": row["corpus_sha256"], "extensions": extensions})


class Store:
    vector_search: VectorSearch = VectorSearch()    # immutable; replace per instance to change the mode
    _vector_index_definition: str | None = None     # cached ANN index of the configured mode

    def __init__(self, dsn: str, vector_search: VectorSearch | None = None):
        self.conn = psycopg.connect(dsn, autocommit=True, row_factory=dict_row)
        if vector_search is not None:
            self.vector_search = vector_search

    def close(self):
        self.conn.close()

    def maintain(self, trigger: str = "import") -> dict | None:
        """Run the in-database maintenance (database/maintenance.sql) if it is installed.

        Called after imports so statistics, GIN pending lists, ANN rebuilds and graph label indexes
        follow the new data at once instead of at the next scheduled run (docs/pflege.md).
        Returns None without the procedure; a maintenance error is reported, not raised.
        """
        installed = self.conn.execute(
            "SELECT to_regprocedure('wipro_maintain(text,numeric,numeric)') IS NOT NULL AS ok").fetchone()["ok"]
        if not installed:
            return None
        started = time.perf_counter()
        try:
            self.conn.execute("CALL wipro_maintain(%s)", (trigger,))
        except psycopg.Error as exc:
            return {"error": str(exc).strip(), "seconds": round(time.perf_counter() - started, 3)}
        rows = self.conn.execute("""
            SELECT action, count(*) AS n FROM wipro_maintenance_log
            WHERE run_id = (SELECT run_id FROM wipro_maintenance_log ORDER BY id DESC LIMIT 1)
              AND action <> 'metrics'
            GROUP BY action ORDER BY action
        """).fetchall()
        return {"seconds": round(time.perf_counter() - started, 3),
                "actions": {row["action"]: row["n"] for row in rows}}

    def initialize(self, schema: Path, manifest: dict):
        with self.conn.transaction():
            self.conn.execute(schema_sql(schema, manifest["dimension"]))
            self.conn.execute("""
                CREATE TABLE v1_manifest (
                  singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
                  config_id text NOT NULL,
                  manifest jsonb NOT NULL,
                  corpus_sha256 text,
                  corpus_ready boolean NOT NULL DEFAULT false
                )
            """)
            self.conn.execute("INSERT INTO v1_manifest(config_id,manifest) VALUES (%s,%s)",
                              (digest(manifest), Jsonb(manifest)))

    def verify(self, manifest: dict, *, retrieval: bool = False):
        row = self.conn.execute("SELECT * FROM v1_manifest WHERE singleton").fetchone()
        if not row or row["config_id"] != digest(manifest):
            stored = row["manifest"] if row else {}
            # Substitute only an existing runtime version in a copy. Comparing hashes
            # keeps every other field (including unknown fields and types) strict.
            if (not retrieval or "ollama_version" not in stored
                    or "ollama_version" not in manifest
                    or row["config_id"] != digest(stored)
                    or row["config_id"] != digest({**manifest, "ollama_version": stored["ollama_version"]})):
                raise ValueError("Database configuration differs. Use a separate experiment database.")
            logging.getLogger(__name__).warning(
                "V1 retrieval: ollama_version differs (database=%r, current=%r); "
                "continuing with unchanged database manifest.",
                stored["ollama_version"], manifest["ollama_version"],
            )
        return row

    def begin_corpus(self, manifest: dict, corpus_hash: str, *, extend: bool = False):
        """Pin the base corpus, or with ``extend`` register an additional corpus file.

        An extension adds documents to a finished import; stored documents stay unchanged.
        Its file hash is recorded in ``corpus_extensions`` and becomes part of the corpus state.
        An interrupted extension can only be resumed with the same file; until then no other
        import may start, so ``finish_corpus`` never marks a partial extension as complete.
        """
        with self.conn.transaction():
            row = self.conn.execute("SELECT * FROM v1_manifest FOR UPDATE").fetchone()
            if row["config_id"] != digest(manifest):
                raise ValueError("Configuration mismatch.")
            pending = [e["sha256"] for e in (row.get("corpus_extensions") or []) if e.get("status") != "complete"]
            if not extend:
                if row["corpus_sha256"] not in (None, corpus_hash):
                    raise ValueError("This database is pinned to a different corpus snapshot.")
                if pending:
                    raise ValueError(f"Corpus extension {pending[0]} is unfinished; resume it with --extend.")
                self.conn.execute(
                    "UPDATE v1_manifest SET corpus_sha256=%s, corpus_ready=false", (corpus_hash,))
                return
            if pending and corpus_hash not in pending:
                raise ValueError(f"Corpus extension {pending[0]} is unfinished; resume it first.")
            if row["corpus_sha256"] is None or not (row["corpus_ready"] or pending):
                raise ValueError("A corpus extension requires a finished base import.")
            if corpus_hash == row["corpus_sha256"]:
                raise ValueError("This file is the base corpus; import it without --extend.")
            self.conn.execute("ALTER TABLE v1_manifest ADD COLUMN IF NOT EXISTS "
                              "corpus_extensions jsonb NOT NULL DEFAULT '[]'::jsonb")
            extensions = self.conn.execute(
                "SELECT corpus_extensions FROM v1_manifest").fetchone()["corpus_extensions"]
            if not any(e["sha256"] == corpus_hash for e in extensions):
                extensions.append({"sha256": corpus_hash, "status": "importing"})
            else:
                extensions = [{**e, "status": "importing"} if e["sha256"] == corpus_hash else e
                              for e in extensions]
            self.conn.execute("UPDATE v1_manifest SET corpus_extensions=%s, corpus_ready=false",
                              (Jsonb(extensions),))

    def finish_corpus(self):
        with self.conn.transaction():
            row = self.conn.execute("SELECT * FROM v1_manifest FOR UPDATE").fetchone()
            if row.get("corpus_extensions") is not None:
                done = [{**e, "status": "complete"} for e in row["corpus_extensions"]]
                self.conn.execute("UPDATE v1_manifest SET corpus_extensions=%s", (Jsonb(done),))
            self.conn.execute("UPDATE v1_manifest SET corpus_ready=true")

    @staticmethod
    def _check_existing(doc, chunks, old, chunk_ids):
        if (old["original_text"] != doc.text or old["title"] != doc.title
                or old["source_uri"] != doc.source_uri
                or old["source_metadata"] != doc.source_metadata):
            raise ValueError("Existing benchmark ID has different source content.")
        if chunk_ids != [chunk.chunk_id for chunk in chunks]:
            raise ValueError("Existing document has an incomplete/different chunk set.")

    def _existing_group(self, prepared):
        ids = [doc.doc_id for doc, _ in prepared]
        rows = self.conn.execute("SELECT * FROM documents WHERE doc_id = ANY(%s)", (ids,)).fetchall()
        existing = {row["doc_id"]: row for row in rows}
        chunk_ids = {doc_id: [] for doc_id in existing}
        if existing:
            for row in self.conn.execute(
                "SELECT doc_id,chunk_id FROM chunks WHERE doc_id = ANY(%s) ORDER BY doc_id,chunk_index",
                (list(existing),),
            ).fetchall():
                chunk_ids[row["doc_id"]].append(row["chunk_id"])
        for doc, chunks in prepared:
            if doc.doc_id in existing:
                self._check_existing(doc, chunks, existing[doc.doc_id], chunk_ids[doc.doc_id])
        return existing

    def _apply_extraction(self, doc_id, payload, *, replace=False, dry_run=False):
        old = self.conn.execute('SELECT * FROM documents WHERE doc_id=%s FOR UPDATE', (doc_id,)).fetchone()
        if old is None:
            raise ValueError(f'{doc_id}: document has not been imported.')
        if text_hash(old['original_text']) != payload['attributes']['text_sha256'] or old['original_text_sha256'] != payload['attributes']['text_sha256']:
            raise ValueError(f'{doc_id}: extraction and stored source hashes differ.')
        action = import_action(old, payload, replace=replace)
        if action == 'updated' and not dry_run:
            self.conn.execute('UPDATE documents SET attributes=%s, extraction_candidates=%s WHERE doc_id=%s',
                              (Jsonb(payload['attributes']), Jsonb(payload['extraction_candidates']), doc_id))
        return action

    def import_extractions(self, run, *, replace=False, dry_run=False):
        """Atomically import JSONB for existing sources, without embeddings or AGE writes."""
        counts = {'updated': 0, 'unchanged': 0}
        with self.conn.transaction():
            for doc_id in sorted(run.rows):
                old = self.conn.execute('SELECT * FROM documents WHERE doc_id=%s FOR UPDATE', (doc_id,)).fetchone()
                if old is None:
                    raise ValueError(f'{doc_id}: document has not been imported.')
                chunks = self.conn.execute('SELECT chunk_id,char_start,char_end FROM chunks WHERE doc_id=%s ORDER BY chunk_index', (doc_id,)).fetchall()
                payload = run.payload(doc_id, old['original_text'], chunks)
                counts[self._apply_extraction(doc_id, payload, replace=replace, dry_run=dry_run)] += 1
        return {**counts, 'dry_run': dry_run, 'run_id': run.provenance['run_id']}

    def project_attributes(self, *, dry_run=False):
        """Atomically fill the typed filter columns from confirmed JSONB attributes (E41, E42).

        Recomputes every document; rows whose columns already match stay untouched.
        """
        from .attribute_projection import COLUMNS, PROJECTION_VERSION, project
        counts = {'updated': 0, 'unchanged': 0}
        filled = {column: 0 for column in COLUMNS if column != 'validity_status'}
        status = {}
        documents = 0
        missing = self.conn.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
            "AND table_name = 'documents' AND column_name = 'document_form'").fetchone() is None
        if missing:
            raise ValueError('Column documents.document_form is missing; apply database/document-form.sql first (E42).')
        with self.conn.transaction():
            # Readers continue; concurrent writers wait until the projection commits.
            self.conn.execute('LOCK TABLE documents IN SHARE ROW EXCLUSIVE MODE')
            cursor = self.conn.cursor(name='attribute_projection')
            cursor.itersize = 500
            cursor.execute("SELECT doc_id, extraction_candidates, source_metadata->>'source_type' AS source_type, " +
                           ', '.join(COLUMNS) + ' FROM documents ORDER BY doc_id')
            for row in cursor:
                documents += 1
                new = project(row['extraction_candidates'], row['source_type'])
                for column in filled:
                    filled[column] += new[column] is not None
                status[new['validity_status']] = status.get(new['validity_status'], 0) + 1
                if all(row[column] == new[column] for column in COLUMNS):
                    counts['unchanged'] += 1
                    continue
                counts['updated'] += 1
                if not dry_run:
                    self.conn.execute(
                        'UPDATE documents SET ' + ', '.join(f'{c}=%s' for c in COLUMNS) +
                        ', updated_at=CURRENT_TIMESTAMP WHERE doc_id=%s',
                        [new[c] for c in COLUMNS] + [row['doc_id']])
            cursor.close()
        return {**counts, 'filled': filled, 'validity_status': status, 'documents': documents,
                'projection_version': PROJECTION_VERSION, 'dry_run': dry_run}

    def _save_document(self, doc, chunks, embeddings, manifest, *, progress=None,
                       extraction_payload=None, replace_extractions=False, stats=None):
        if len(embeddings) != len(chunks):
            raise ValueError("Embedding count does not match the document's chunk count.")
        for embedding in embeddings:
            validate_vector(embedding.vector, manifest["dimension"])
        config_id = digest(manifest)
        with self.conn.transaction():
            if progress:
                progress(f"Dokument {doc.doc_id}: Importsperre anfordern")
            state = self.conn.execute("SELECT config_id FROM v1_manifest FOR UPDATE").fetchone()
            if state is None or state["config_id"] != config_id:
                raise ValueError("Configuration mismatch.")
            old = self.conn.execute("SELECT * FROM documents WHERE doc_id=%s", (doc.doc_id,)).fetchone()
            if old:
                chunk_ids = [row["chunk_id"] for row in self.conn.execute(
                    "SELECT chunk_id FROM chunks WHERE doc_id=%s ORDER BY chunk_index", (doc.doc_id,),
                ).fetchall()]
                self._check_existing(doc, chunks, old, chunk_ids)
                if extraction_payload is not None:
                    action = self._apply_extraction(doc.doc_id, extraction_payload, replace=replace_extractions)
                    if stats is not None:
                        if action == 'updated':
                            stats.extraction_updates += 1
                        else:
                            stats.extraction_unchanged += 1
                return "unchanged"
            if progress:
                progress(f"Dokument {doc.doc_id}: {len(chunks)} Chunks in PostgreSQL speichern")
            self.conn.execute("""
                INSERT INTO documents(doc_id,logical_doc_id,title,source_uri,
                                      original_text,original_text_sha256,source_metadata)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
            """, (doc.doc_id, doc.doc_id, doc.title, doc.source_uri, doc.text, text_hash(doc.text),
                  Jsonb(doc.source_metadata)))
            parameters = [
                (c.chunk_id, doc.doc_id, c.chunk_index, c.chunk_text, c.char_start,
                 c.char_end, c.token_start, c.token_end, c.chunk_token_count,
                 digest(manifest["chunking"]), e.token_count,
                 manifest["model"] + "@" + manifest["model_digest"], config_id,
                 e.input_sha256, json.dumps(e.vector, allow_nan=False))
                for c, e in zip(chunks, embeddings, strict=True)
            ]
            if parameters:
                with self.conn.cursor() as cursor:
                    cursor.executemany("""
                        INSERT INTO chunks(
                          chunk_id,doc_id,chunk_index,chunk_text,char_start,char_end,
                          token_start,token_end,chunk_token_count,chunking_config_id,
                          model_token_count,embedding_model,embedding_config_id,
                          embedding_input_sha256,embedding)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::vector)
                    """, parameters)
            if extraction_payload is not None:
                self._apply_extraction(doc.doc_id, extraction_payload, replace=replace_extractions)
                if stats is not None:
                    stats.extraction_updates += 1
        return "inserted"

    def ingest_many(self, documents, manifest: dict, embedder, *,
                    batch_size: int = DEFAULT_BATCH_SIZE,
                    document_batch_size: int = DEFAULT_DOCUMENT_BATCH_SIZE,
                    progress=None, stats: IngestStats | None = None,
                    extractions=None, replace_extractions=False):
        """Embed a bounded group of documents together, commit each document separately.

        Yields one result per document, only after commit or full verification of
        an existing document. A failed embedding group is never partly inserted.
        """
        validate_batch_size(batch_size)
        validate_batch_size(document_batch_size)
        stats = stats if stats is not None else IngestStats()
        started = time.perf_counter()
        self.verify(manifest)
        stats.lookup_seconds += time.perf_counter() - started
        iterator = iter(documents)
        chunking_id = digest(manifest["chunking"])
        while True:
            started = time.perf_counter()
            group = list(islice(iterator, document_batch_size))
            if not group:
                break
            if len({doc.doc_id for doc in group}) != len(group):
                raise ValueError("Duplicate doc_id in document group.")
            if progress:
                progress(f"Gruppe: {len(group)} Dokumente vorbereiten")
            prepared = [(doc, chunk_text(doc.doc_id, doc.text, chunking_id)) for doc in group]
            stats.preparation_seconds += time.perf_counter() - started
            started = time.perf_counter()
            if progress:
                progress(f"Gruppe: {len(group)} Dokumente in PostgreSQL pruefen")
            existing = self._existing_group(prepared)
            extraction_payloads = {}
            if extractions is not None:
                for doc, chunks in prepared:
                    if doc.doc_id in extractions.rows:
                        payload = extractions.payload(doc.doc_id, doc.text, chunks)
                        if doc.doc_id in existing:
                            import_action(existing[doc.doc_id], payload, replace=replace_extractions)
                        extraction_payloads[doc.doc_id] = payload
            stats.lookup_seconds += time.perf_counter() - started
            new = [(doc, chunks) for doc, chunks in prepared if doc.doc_id not in existing]
            texts = [chunk.chunk_text for _, chunks in new for chunk in chunks]
            started = time.perf_counter()
            if texts:
                options = {"batch_size": batch_size}
                if progress:
                    options["progress"] = progress
                requests_before = getattr(embedder, "request_count", None)
                embeddings = embedder.embed_batch(texts, **options)
                if len(embeddings) != len(texts):
                    raise ValueError("Embedding count does not match the document group's chunk count.")
                for embedding in embeddings:
                    validate_vector(embedding.vector, manifest["dimension"])
                stats.embedding_groups += 1
                stats.embedding_requests += (embedder.request_count - requests_before
                                             if requests_before is not None
                                             else math.ceil(len(texts) / batch_size))
                stats.embedded_chunks += len(texts)
            else:
                embeddings = []
            stats.embedding_seconds += time.perf_counter() - started
            # The flattened request order is preserved across both document and chunk boundaries.
            by_doc = {}
            offset = 0
            for doc, chunks in new:
                by_doc[doc.doc_id] = embeddings[offset:offset + len(chunks)]
                offset += len(chunks)
            for doc, chunks in prepared:
                if doc.doc_id in existing:
                    if doc.doc_id in extraction_payloads:
                        started = time.perf_counter()
                        with self.conn.transaction():
                            action = self._apply_extraction(doc.doc_id, extraction_payloads[doc.doc_id], replace=replace_extractions)
                        stats.write_seconds += time.perf_counter() - started
                        if action == 'updated':
                            stats.extraction_updates += 1
                        else:
                            stats.extraction_unchanged += 1
                    yield "unchanged"
                    continue
                started = time.perf_counter()
                result = self._save_document(doc, chunks, by_doc[doc.doc_id], manifest, progress=progress,
                    extraction_payload=extraction_payloads.get(doc.doc_id), replace_extractions=replace_extractions, stats=stats)
                stats.write_seconds += time.perf_counter() - started
                yield result

    def ingest(self, doc: Document, manifest: dict, embedder, *,
               batch_size: int = DEFAULT_BATCH_SIZE, progress=None,
               extractions=None, replace_extractions=False) -> str:
        return next(self.ingest_many([doc], manifest, embedder, batch_size=batch_size,
                                     document_batch_size=1, progress=progress,
                                     extractions=extractions, replace_extractions=replace_extractions))

    def _verify_ready(self, manifest: dict):
        row = self.verify(manifest, retrieval=True)
        if not row["corpus_ready"]:
            raise ValueError("Corpus import is incomplete; retrieval is disabled.")
        return row

    def _vector_index(self) -> str:
        """Definition of the one ANN index for the configured mode; refuses a missing or ambiguous index."""
        if self._vector_index_definition is None:
            rows = self.conn.execute("""
                SELECT am.amname, pg_get_indexdef(i.indexrelid) AS definition
                FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_am am ON am.oid = c.relam
                WHERE i.indrelid = to_regclass('chunks') AND am.amname IN ('hnsw', 'ivfflat') AND i.indisvalid
                  -- REINDEX CONCURRENTLY (maintenance.sql) briefly keeps a valid copy *_ccnew / *_ccold
                  AND c.relname !~ '_cc(new|old)[0-9]*$'
            """).fetchall()
            mode = self.vector_search.mode
            matching = [row["definition"] for row in rows if row["amname"] == mode]
            if len(matching) != 1 or len(rows) != 1:
                raise ValueError(f"Vector index mode {mode!r} needs exactly one valid {mode} index on chunks "
                                 f"and no other ANN index (found: {sorted(r['amname'] for r in rows)}). "
                                 f"Build it with database/vector-{mode}.sql.")
            if "vector_cosine_ops" not in matching[0]:
                raise ValueError("The ANN index must use vector_cosine_ops (retrieval ranks by cosine distance).")
            self._vector_index_definition = matching[0]
        return self._vector_index_definition

    def vector_search_config(self) -> dict | None:
        """None for the exact reference, so every frozen configuration ID stays unchanged."""
        mode = self.vector_search.mode
        if mode == "exact":
            return None
        setting = ({"ef_search": self.vector_search.ef_search} if mode == "hnsw"
                   else {"probes": self.vector_search.probes})
        return {"mode": mode, "index": self._vector_index(), "iterative_scan": "relaxed_order", **setting}

    def _vector_query(self, vector: list[float], limit: int, where: str = "", params: tuple = ()) -> list[dict]:
        """Top `limit` chunks by cosine distance with ties on chunk_id, exact or through the ANN index."""
        vec = json.dumps(vector, allow_nan=False)
        mode = self.vector_search.mode
        with self.conn.transaction():
            if mode == "exact":
                # No ANN index may serve the ordering. Bitmap scans stay allowed: HNSW/IVFFlat cannot
                # produce them, while the B-tree on doc_id can narrow a scoped search.
                self.conn.execute("SET LOCAL enable_indexscan = off")
                return self.conn.execute(f"""
                    SELECT chunk_id,doc_id,chunk_index,chunk_text,char_start,char_end,
                           1 - (embedding <=> %s::vector) AS cosine_similarity
                    FROM chunks {where}
                    ORDER BY embedding <=> %s::vector, chunk_id LIMIT %s
                """, (vec, *params, vec, limit)).fetchall()
            self._vector_index()
            if mode == "hnsw":
                self.conn.execute(f"SET LOCAL hnsw.ef_search = {int(self.vector_search.ef_search)}")
                self.conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
            else:
                self.conn.execute(f"SET LOCAL ivfflat.probes = {int(self.vector_search.probes)}")
                self.conn.execute("SET LOCAL ivfflat.iterative_scan = relaxed_order")
            # The index can only order by distance alone; relaxed_order (filters) may return rows
            # slightly out of order, so the outer query restores distance order and the chunk_id tiebreak.
            return self.conn.execute(f"""
                WITH ranked AS MATERIALIZED (
                    SELECT chunk_id,doc_id,chunk_index,chunk_text,char_start,char_end,
                           embedding <=> %s::vector AS distance
                    FROM chunks {where}
                    ORDER BY embedding <=> %s::vector LIMIT %s)
                SELECT chunk_id,doc_id,chunk_index,chunk_text,char_start,char_end,
                       1 - distance AS cosine_similarity
                FROM ranked ORDER BY distance, chunk_id
            """, (vec, *params, vec, limit)).fetchall()

    def _vector_ranking(self, vector: list[float], manifest: dict, limit: int) -> list[dict]:
        validate_vector(vector, manifest["dimension"])
        return self._vector_query(vector, limit)

    def search(self, vector: list[float], manifest: dict) -> list[dict]:
        self._verify_ready(manifest)
        return self._vector_ranking(vector, manifest, 5)

    # --- V3 (docs/v3-retrieval.md) ---------------------------------------------------------------

    def search_scoped(self, vector: list[float], manifest: dict, *, include: list[str] | None = None,
                      exclude: list[str] = (), limit: int = 5) -> list[dict]:
        """Exact cosine ranking like V1, restricted to `include` (None = all) minus `exclude`."""
        self._verify_ready(manifest)
        validate_vector(vector, manifest["dimension"])
        # Separate statements per case so the planner sees a plain doc_id = ANY(...) for the B-tree.
        if include is None:
            return self._vector_query(vector, limit, "WHERE NOT (doc_id = ANY(%s::text[]))", (list(exclude),))
        return self._vector_query(vector, limit, "WHERE doc_id = ANY(%s::text[]) AND NOT (doc_id = ANY(%s::text[]))",
                                  (include, list(exclude)))

    def v3_data_stamp(self, graph: str | None = None) -> int:
        """Cheap change counter (rows written to documents and the graph tables) for long-running serve."""
        return self.conn.execute(
            "SELECT coalesce(sum(n_tup_ins + n_tup_upd + n_tup_del), 0)::bigint AS n FROM pg_stat_user_tables "
            "WHERE relid = to_regclass('documents') OR schemaname = %s", (graph,)).fetchone()["n"]

    def v3_catalog_rows(self) -> dict:
        """Names the question may refer to: document identities and confirmed customers."""
        documents = self.conn.execute(
            "SELECT doc_id, title, document_identifier FROM documents").fetchall()
        customers = self.conn.execute("""
            SELECT DISTINCT c->>'normalized_value' AS name
            FROM documents, jsonb_array_elements(extraction_candidates) AS c
            WHERE extraction_candidates @> '[{"field": "customer_name", "status": "confirmed"}]'
              AND c->>'field' = 'customer_name' AND c->>'status' = 'confirmed'
              AND coalesce(c->>'normalized_value', '') <> ''
        """).fetchall()
        return {'documents': documents, 'customers': [row['name'] for row in customers]}

    def v3_exclusions(self, *, validity: tuple | None, customers: list[str] | None,
                      document_type: str | None, later_changes: bool = False,
                      drafts: bool = True, service: tuple | None = None,
                      admitted_types: tuple[str, ...] = ()) -> dict[str, list[str]]:
        """Hard exclusions from confirmed values only (E16): doc_id -> reasons.

        validity: half-open [start, end) the value must hold in; a confirmed document is excluded
        when its [valid_from, valid_to) does not overlap (`interval`), a confirmed invoice when its
        service period (E46) does not overlap `service` (the billing month named in the question,
        else `validity`; reason `service_period`). Unknown or conflicting values
        never exclude. later_changes (questions about the end of a term): a document that only
        starts later is already agreed and stays; only documents that ended before are excluded.
        customers: confirmed customer names asked for; documents whose confirmed customer differs
        are excluded. document_type: confirmed type asked for; admitted_types: further types that
        stay (ablation V3-T, E52; empty in the frozen V3). drafts: a confirmed draft
        (`draft_amendment`, E42) agrees nothing and is excluded.
        """
        reasons: dict[str, list[str]] = {}
        if validity is not None:
            start, end = validity
            for row in self.conn.execute("""
                SELECT doc_id FROM documents WHERE validity_status = 'confirmed'
                  AND ((NOT %s AND valid_from IS NOT NULL AND valid_from >= %s)
                       OR (valid_to IS NOT NULL AND valid_to <= %s))
            """, (later_changes, end, start)):
                reasons.setdefault(row['doc_id'], []).append('interval')
        service = service or validity
        if service is not None:
            start, end = service
            for row in self.conn.execute("""
                SELECT doc_id FROM (
                  SELECT d.doc_id, array_agg(DISTINCT c->>'normalized_value') AS periods
                  FROM documents d, jsonb_array_elements(d.extraction_candidates) c
                  WHERE d.extraction_candidates @> '[{"field": "service_period", "status": "confirmed"}]'
                    AND c->>'field' = 'service_period' AND c->>'status' = 'confirmed'
                    AND c->>'normalized_value' ~ '^\\d{4}-\\d{2}-\\d{2}/\\d{4}-\\d{2}-\\d{2}$'
                  GROUP BY d.doc_id) p
                WHERE cardinality(periods) = 1
                  AND NOT (split_part(periods[1], '/', 1)::date < %s AND split_part(periods[1], '/', 2)::date > %s)
            """, (end, start)):
                reasons.setdefault(row['doc_id'], []).append('service_period')
        if customers:
            for row in self.conn.execute("""
                SELECT doc_id FROM documents d
                WHERE d.extraction_candidates @> '[{"field": "customer_name", "status": "confirmed"}]'
                  AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(d.extraction_candidates) c
                                  WHERE c->>'field' = 'customer_name' AND c->>'status' = 'confirmed'
                                    AND c->>'normalized_value' = ANY(%s))
            """, (customers,)):
                reasons.setdefault(row['doc_id'], []).append('customer')
        if document_type is not None:
            for row in self.conn.execute(
                    "SELECT doc_id FROM documents WHERE document_type IS NOT NULL AND document_type <> ALL(%s)",
                    ([document_type, *admitted_types],)):
                reasons.setdefault(row['doc_id'], []).append('document_type')
        if drafts and document_type != 'draft_amendment':
            for row in self.conn.execute("SELECT doc_id FROM documents WHERE document_type = 'draft_amendment'"):
                reasons.setdefault(row['doc_id'], []).append('draft')
        return reasons

    def v3_parties(self) -> dict[str, list[str]]:
        """Confirmed parties per document from the JSONB attributes: customer (E41, E43) and
        invoice issuer (`supplier_name`, E46). doc_id -> names."""
        rows = self.conn.execute("""
            SELECT d.doc_id, c->>'normalized_value' AS name
            FROM documents d, jsonb_array_elements(d.extraction_candidates) c
            WHERE (d.extraction_candidates @> '[{"field": "customer_name", "status": "confirmed"}]'
                   OR d.extraction_candidates @> '[{"field": "supplier_name", "status": "confirmed"}]')
              AND c->>'field' IN ('customer_name', 'supplier_name') AND c->>'status' = 'confirmed'
              AND coalesce(c->>'normalized_value', '') <> ''
        """).fetchall()
        parties: dict[str, list[str]] = {}
        for row in rows:
            parties.setdefault(row['doc_id'], []).append(row['name'])
        return parties

    def v3_valid_from(self, doc_ids: list[str]) -> dict[str, object]:
        """Confirmed `valid_from` of the given documents (date of a version edge without own date)."""
        if not doc_ids:
            return {}
        return {row['doc_id']: row['valid_from'] for row in self.conn.execute(
            "SELECT doc_id, valid_from FROM documents WHERE doc_id = ANY(%s) AND validity_status = 'confirmed' "
            "AND valid_from IS NOT NULL", (sorted(set(doc_ids)),))}

    def _bm25_state(self) -> dict:
        index = self.conn.execute("""
            SELECT (SELECT extversion FROM pg_extension WHERE extname='pg_search') AS extension_version,
                   pg_get_indexdef(i.indexrelid) AS index_definition, i.indisvalid AS valid
            FROM pg_index i WHERE i.indexrelid = to_regclass('chunks_bm25_idx')
        """).fetchone()
        if index is None:
            raise ValueError("BM25 index is missing. Run `wipro init-bm25` first.")
        return index

    def initialize_bm25(self, ddl: Path, manifest: dict) -> dict:
        """Build the V2 BM25 index over the finished corpus and pin its configuration."""
        row = self._verify_ready(manifest)
        source = ddl.read_text(encoding="utf-8")
        started = time.perf_counter()
        with self.conn.transaction():
            # Blocks concurrent imports for the duration of the index build.
            self.conn.execute("SELECT 1 FROM v1_manifest FOR UPDATE")
            if self.conn.execute("SELECT to_regclass('v2_bm25_manifest') AS t").fetchone()["t"]:
                raise ValueError("BM25 index already initialized for this database.")
            self.conn.execute(source)
            state = self._bm25_state()
            if not state["valid"]:
                raise ValueError("BM25 index build did not produce a valid index.")
            bm25 = {"engine": "pg_search", "extension_version": state["extension_version"],
                    "index_definition": state["index_definition"], "ddl_sha256": text_hash(source)}
            self.conn.execute("""
                CREATE TABLE v2_bm25_manifest (
                  singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
                  config_id text NOT NULL,
                  config jsonb NOT NULL,
                  corpus_sha256 text NOT NULL,
                  build_seconds double precision NOT NULL,
                  created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            build_seconds = time.perf_counter() - started
            self.conn.execute(
                "INSERT INTO v2_bm25_manifest(config_id,config,corpus_sha256,build_seconds) "
                "VALUES (%s,%s,%s,%s)",
                (digest(bm25), Jsonb(bm25), corpus_state(row), build_seconds))
        return {**bm25, "config_id": digest(bm25), "corpus_sha256": corpus_state(row),
                "build_seconds": build_seconds}

    def repin_bm25(self, manifest: dict) -> dict:
        """Re-pin the BM25 manifest after a corpus extension.

        pg_search maintains the index on INSERT, so the extension's chunks are already
        indexed. Only the pinned corpus state is updated; index definition and extension
        version must be unchanged.
        """
        row = self._verify_ready(manifest)
        with self.conn.transaction():
            self.conn.execute("SELECT 1 FROM v1_manifest FOR UPDATE")
            if not self.conn.execute("SELECT to_regclass('v2_bm25_manifest') AS t").fetchone()["t"]:
                raise ValueError("BM25 index is not initialized. Run `wipro init-bm25` first.")
            pinned = self.conn.execute("SELECT * FROM v2_bm25_manifest WHERE singleton FOR UPDATE").fetchone()
            state = self._bm25_state()
            config = pinned["config"]
            if (not state["valid"] or state["extension_version"] != config["extension_version"]
                    or state["index_definition"] != config["index_definition"]
                    or pinned["config_id"] != digest(config)):
                raise ValueError("BM25 index differs from its pinned configuration; rebuild it.")
            self.conn.execute("UPDATE v2_bm25_manifest SET corpus_sha256=%s", (corpus_state(row),))
        return {**config, "config_id": pinned["config_id"], "previous_corpus_sha256": pinned["corpus_sha256"],
                "corpus_sha256": corpus_state(row)}

    def verify_bm25(self, manifest: dict) -> dict:
        row = self._verify_ready(manifest)
        if not self.conn.execute("SELECT to_regclass('v2_bm25_manifest') AS t").fetchone()["t"]:
            raise ValueError("BM25 index is not initialized. Run `wipro init-bm25` first.")
        pinned = self.conn.execute("SELECT * FROM v2_bm25_manifest WHERE singleton").fetchone()
        state = self._bm25_state()
        config = pinned["config"]
        if pinned["corpus_sha256"] != corpus_state(row) and state["valid"]:
            raise ValueError("BM25 manifest predates a corpus extension. Run `wipro init-bm25 --repin`.")
        if (pinned["corpus_sha256"] != corpus_state(row) or not state["valid"]
                or state["extension_version"] != config["extension_version"]
                or state["index_definition"] != config["index_definition"]
                or pinned["config_id"] != digest(config)):
            raise ValueError("BM25 index differs from its pinned configuration or corpus.")
        return config

    def _bm25_ranking(self, query: str, limit: int) -> list[dict]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("BM25 query must be non-empty text.")
        # ||| analyzes the raw query with the index tokenizer; no query-language parsing.
        return self.conn.execute("""
            SELECT chunk_id,doc_id,chunk_index,chunk_text,char_start,char_end,
                   pdb.score(chunk_id)::double precision AS bm25_score
            FROM chunks WHERE chunk_text ||| %s::text
            ORDER BY pdb.score(chunk_id) DESC, chunk_id COLLATE "C" LIMIT %s
        """, (query, limit)).fetchall()

    def search_bm25(self, query: str, manifest: dict) -> tuple[list[dict], dict]:
        """Optional lexical control B: BM25 only, five chunks, with the pinned index config."""
        config = self.verify_bm25(manifest)
        return self._bm25_ranking(query, 5), config

    def search_hybrid(self, vector: list[float], query: str, manifest: dict) -> tuple[list[dict], dict]:
        """V2: exact cosine and BM25 candidate lists, fused by RRF over chunk_id."""
        bm25_config = self.verify_bm25(manifest)
        timings = {}
        started = time.perf_counter()
        vector_hits = self._vector_ranking(vector, manifest, RRF_CONFIG["candidates"]["vector"])
        timings["vector_seconds"] = time.perf_counter() - started
        started = time.perf_counter()
        bm25_hits = self._bm25_ranking(query, RRF_CONFIG["candidates"]["bm25"])
        timings["bm25_seconds"] = time.perf_counter() - started
        started = time.perf_counter()
        fused = rrf_fuse({"vector": [h["chunk_id"] for h in vector_hits],
                          "bm25": [h["chunk_id"] for h in bm25_hits]},
                         constant=RRF_CONFIG["constant"], weights=RRF_CONFIG["weights"],
                         top_k=RRF_CONFIG["top_k"])
        by_id = {h["chunk_id"]: h for h in bm25_hits}
        by_id.update({h["chunk_id"]: h for h in vector_hits})
        scores = {"vector": {h["chunk_id"]: h["cosine_similarity"] for h in vector_hits},
                  "bm25": {h["chunk_id"]: h["bm25_score"] for h in bm25_hits}}
        hits = []
        for entry in fused:
            source = by_id[entry["chunk_id"]]
            hits.append({key: source[key] for key in
                         ("chunk_id", "doc_id", "chunk_index", "chunk_text", "char_start", "char_end")}
                        | {"rrf_score": entry["rrf_score"],
                           "vector_rank": entry["ranks"]["vector"], "bm25_rank": entry["ranks"]["bm25"],
                           "cosine_similarity": scores["vector"].get(entry["chunk_id"]),
                           "bm25_score": scores["bm25"].get(entry["chunk_id"])})
        timings["fusion_seconds"] = time.perf_counter() - started
        details = {
            "retrieval_config": {"bm25": bm25_config, "fusion": RRF_CONFIG,
                                 # only with an ANN index, so the exact V2 keeps its configuration ID
                                 **({"vector_index": vector_index}
                                    if (vector_index := self.vector_search_config()) else {})},
            "candidates": {
                "vector": [{"chunk_id": h["chunk_id"], "doc_id": h["doc_id"],
                            "score": h["cosine_similarity"]} for h in vector_hits],
                "bm25": [{"chunk_id": h["chunk_id"], "doc_id": h["doc_id"],
                          "score": h["bm25_score"]} for h in bm25_hits],
            },
            "timings": timings,
        }
        return hits, details

    # --- Search-Agent API (read-only document queries) -------------------------------------------

    def get_document(self, doc_id: str, *, include_text: bool = True) -> dict | None:
        """Read one document's structured metadata, confirmed attributes, and optionally original text."""
        text_col = ", original_text" if include_text else ", char_length(original_text) AS text_length"
        return self.conn.execute(f"""
            SELECT doc_id, logical_doc_id, title, document_form, document_type,
                   document_identifier, document_version, valid_from, valid_to, validity_status,
                   source_uri, source_metadata, attributes, extraction_candidates{text_col}
            FROM documents
            WHERE doc_id = %s
        """, (doc_id,)).fetchone()

    def list_documents(self, *, document_type: str | None = None, document_form: str | None = None,
                       document_identifier: str | None = None, customer: str | None = None,
                       valid_on: object | None = None, validity_status: str | None = None,
                       limit: int = 20, offset: int = 0) -> dict:
        """Filter documents by structured attributes and validity window [valid_from, valid_to)."""
        clauses, params = [], []
        for col, value in (("document_type", document_type), ("document_form", document_form),
                           ("document_identifier", document_identifier), ("validity_status", validity_status)):
            if value is not None:
                clauses.append(f"{col} = %s")
                params.append(value)
        if customer is not None:
            # Containment of one confirmed customer element; served by the GIN index (performance.sql).
            clauses.append("extraction_candidates @> %s")
            params.append(Jsonb([{"field": "customer_name", "status": "confirmed",
                                  "normalized_value": customer}]))
        if valid_on is not None:
            clauses.append("""
                validity_status = 'confirmed'
                AND (valid_from IS NULL OR valid_from <= %s)
                AND (valid_to IS NULL OR valid_to > %s)
            """)
            params.extend((valid_on, valid_on))
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        total = self.conn.execute(f"SELECT count(*) AS total FROM documents {where}", params).fetchone()["total"]
        rows = self.conn.execute(f"""
            SELECT doc_id, logical_doc_id, title, document_form, document_type,
                   document_identifier, document_version, valid_from, valid_to, validity_status,
                   source_uri, attributes
            FROM documents {where}
            ORDER BY doc_id ASC
            LIMIT %s OFFSET %s
        """, [*params, limit, offset]).fetchall()
        return {"documents": rows, "total": total, "limit": limit, "offset": offset}
