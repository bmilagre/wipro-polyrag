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


DEFAULT_DOCUMENT_BATCH_SIZE = 64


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
            "new_documents_per_second": round(new_documents / elapsed, 6),
            "embedded_chunks_per_second": round(self.embedded_chunks / elapsed, 6),
        }


def schema_sql(path: Path, dimension: int) -> str:
    """Render the existing psql schema for psycopg without maintaining a second DDL."""
    if type(dimension) is not int or not 1 <= dimension <= 16000:
        raise ValueError("Unsupported embedding dimension.")
    source = path.read_text()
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


class Store:
    def __init__(self, dsn: str):
        self.conn = psycopg.connect(dsn, autocommit=True, row_factory=dict_row)

    def close(self):
        self.conn.close()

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

    def begin_corpus(self, manifest: dict, corpus_hash: str):
        with self.conn.transaction():
            row = self.conn.execute("SELECT * FROM v1_manifest FOR UPDATE").fetchone()
            if row["config_id"] != digest(manifest):
                raise ValueError("Configuration mismatch.")
            if row["corpus_sha256"] not in (None, corpus_hash):
                raise ValueError("This database is pinned to a different corpus snapshot.")
            self.conn.execute(
                "UPDATE v1_manifest SET corpus_sha256=%s, corpus_ready=false", (corpus_hash,))

    def finish_corpus(self):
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

    def _save_document(self, doc, chunks, embeddings, manifest, *, progress=None):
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
        return "inserted"

    def ingest_many(self, documents, manifest: dict, embedder, *,
                    batch_size: int = DEFAULT_BATCH_SIZE,
                    document_batch_size: int = DEFAULT_DOCUMENT_BATCH_SIZE,
                    progress=None, stats: IngestStats | None = None):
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
                    yield "unchanged"
                    continue
                started = time.perf_counter()
                result = self._save_document(doc, chunks, by_doc[doc.doc_id], manifest, progress=progress)
                stats.write_seconds += time.perf_counter() - started
                yield result

    def ingest(self, doc: Document, manifest: dict, embedder, *,
               batch_size: int = DEFAULT_BATCH_SIZE, progress=None) -> str:
        return next(self.ingest_many([doc], manifest, embedder, batch_size=batch_size,
                                     document_batch_size=1, progress=progress))

    def search(self, vector: list[float], manifest: dict) -> list[dict]:
        row = self.verify(manifest, retrieval=True)
        if not row["corpus_ready"]:
            raise ValueError("Corpus import is incomplete; retrieval is disabled.")
        validate_vector(vector, manifest["dimension"])
        with self.conn.transaction():
            # Keep the V1 reference exact even if someone adds an ANN index later.
            self.conn.execute("SET LOCAL enable_indexscan = off")
            self.conn.execute("SET LOCAL enable_bitmapscan = off")
            return self.conn.execute("""
                SELECT chunk_id,doc_id,chunk_index,chunk_text,char_start,char_end,
                       1 - (embedding <=> %s::vector) AS cosine_similarity
                FROM chunks ORDER BY embedding <=> %s::vector, chunk_id LIMIT 5
            """, (json.dumps(vector, allow_nan=False), json.dumps(vector, allow_nan=False))).fetchall()
