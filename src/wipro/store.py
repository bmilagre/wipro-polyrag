from __future__ import annotations

import json
from pathlib import Path
import re

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .chunking import chunk_text
from .config import digest, text_hash
from .corpus import Document
from .embedding import DEFAULT_BATCH_SIZE, validate_batch_size, validate_vector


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

    def verify(self, manifest: dict):
        row = self.conn.execute("SELECT * FROM v1_manifest WHERE singleton").fetchone()
        if not row or row["config_id"] != digest(manifest):
            raise ValueError("Database configuration differs. Use a separate experiment database.")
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

    def ingest(self, doc: Document, manifest: dict, embedder, *,
               batch_size: int = DEFAULT_BATCH_SIZE, progress=None) -> str:
        validate_batch_size(batch_size)
        if progress:
            progress(f"Dokument {doc.doc_id}: Datenbank pruefen und Chunks vorbereiten")
        self.verify(manifest)
        config_id = digest(manifest)
        chunks = chunk_text(doc.doc_id, doc.text, digest(manifest["chunking"]))
        # Lock the experiment while checking/inserting a document, serializing imports.
        with self.conn.transaction():
            if progress:
                progress(f"Dokument {doc.doc_id}: Importsperre anfordern")
            self.conn.execute("SELECT singleton FROM v1_manifest FOR UPDATE")
            old = self.conn.execute("SELECT * FROM documents WHERE doc_id=%s", (doc.doc_id,)).fetchone()
            if old:
                if (old["original_text"] != doc.text or old["title"] != doc.title
                        or old["source_uri"] != doc.source_uri
                        or old["source_metadata"] != doc.source_metadata):
                    raise ValueError("Existing benchmark ID has different source content.")
                ids = self.conn.execute(
                    "SELECT chunk_id FROM chunks WHERE doc_id=%s ORDER BY chunk_index",
                    (doc.doc_id,),
                ).fetchall()
                if [r["chunk_id"] for r in ids] != [c.chunk_id for c in chunks]:
                    raise ValueError("Existing document has an incomplete/different chunk set.")
                return "unchanged"
            options = {"batch_size": batch_size}
            if progress:
                options["progress"] = progress
            embeddings = embedder.embed_batch([c.chunk_text for c in chunks], **options)
            if len(embeddings) != len(chunks):
                raise ValueError("Embedding count does not match the document's chunk count.")
            for embedding in embeddings:
                validate_vector(embedding.vector, manifest["dimension"])
            if progress:
                progress(f"Dokument {doc.doc_id}: {len(chunks)} Chunks in PostgreSQL speichern")
            self.conn.execute("""
                INSERT INTO documents(doc_id,logical_doc_id,title,source_uri,
                                      original_text,original_text_sha256,source_metadata)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
            """, (doc.doc_id, doc.doc_id, doc.title, doc.source_uri, doc.text, text_hash(doc.text),
                  Jsonb(doc.source_metadata)))
            for c, e in zip(chunks, embeddings, strict=True):
                self.conn.execute("""
                    INSERT INTO chunks(
                      chunk_id,doc_id,chunk_index,chunk_text,char_start,char_end,
                      token_start,token_end,chunk_token_count,chunking_config_id,
                      model_token_count,embedding_model,embedding_config_id,
                      embedding_input_sha256,embedding)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::vector)
                """, (c.chunk_id, doc.doc_id, c.chunk_index, c.chunk_text, c.char_start,
                      c.char_end, c.token_start, c.token_end, c.chunk_token_count,
                      digest(manifest["chunking"]), e.token_count,
                      manifest["model"] + "@" + manifest["model_digest"], config_id,
                      e.input_sha256, json.dumps(e.vector, allow_nan=False)))
        return "inserted"

    def search(self, vector: list[float], manifest: dict) -> list[dict]:
        row = self.verify(manifest)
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
