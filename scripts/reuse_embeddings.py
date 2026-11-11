"""Copy documents and chunk embeddings of a subset corpus from a finished database.

    DATABASE_URL=<ziel, z. B. wipro_v3> uv run python scripts/reuse_embeddings.py \
        data/search-corpus-e24-v2/corpus.jsonl --source-dsn <quelle, z. B. wipro>

Use case (E24-v2): the shared corpus is a subset of the full corpus that is already embedded in
`wipro` with the same configuration. Instead of embedding 50'000 documents again on the CPU,
this script copies their chunks and embeddings. Afterwards the regular

    uv run wipro ingest data/search-corpus-e24-v2/corpus.jsonl

verifies every copied document against the corpus file (text, title, URI, metadata and the
recomputed chunk IDs; see `_check_existing` in store.py), embeds only the missing documents
(the Redwood documents) and marks the corpus as ready.

Rules:
- Both v1_manifests must be identical (same model digest, tokenizer, prefixes and chunking);
  otherwise nothing is copied. With --allow-ollama-version a difference in `ollama_version`
  alone is accepted. Copied chunks keep the source `embedding_config_id`. On 2026-11-11, 2'443
  chunks embedded on the server with Ollama 0.40.13 had cosine >= 0.999956 to the same chunks
  in `wipro` (Ollama 0.40.7).
- Document rows are written from the corpus file, not from the source database, because the
  E24 export keeps only `source_type` and technical provenance in `source_metadata`.
- A document is copied only if its text hash in the source equals the corpus text and all of
  its source chunks carry the target embedding configuration.
- Documents already present in the target are skipped. Each batch is one transaction.
- No corpus pinning and no manifest changes: `wipro ingest` remains the only place for that.
"""
import argparse
import json
import os
from pathlib import Path
import time

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from wipro.config import text_hash
from wipro.corpus import read_jsonl

CHUNK_COLUMNS = ('chunk_id, doc_id, chunk_index, chunk_text, char_start, char_end, token_start, token_end, '
                 'chunk_token_count, chunking_tokenizer, chunking_config_id, model_token_count, embedding_model, '
                 'embedding_config_id, embedding_input_sha256, embedding')


def batches(items, size):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('corpus', type=Path)
    parser.add_argument('--source-dsn', required=True, help='finished database with the same configuration')
    parser.add_argument('--batch', type=int, default=500, help='documents per transaction')
    parser.add_argument('--allow-ollama-version', action='store_true',
                        help='accept manifests that differ only in ollama_version (same model digest); '
                             'check the embeddings of an overlapping sample first')
    args = parser.parse_args()
    target_dsn = os.environ.get('DATABASE_URL')
    if not target_dsn:
        parser.error('DATABASE_URL (target database) is not set.')

    docs = list(read_jsonl(args.corpus))
    with psycopg.connect(args.source_dsn, row_factory=dict_row) as src, \
            psycopg.connect(target_dsn, row_factory=dict_row) as dst:
        src_conf = src.execute('SELECT config_id, manifest FROM v1_manifest').fetchone()
        dst_conf = dst.execute('SELECT config_id, manifest FROM v1_manifest').fetchone()
        if not src_conf or not dst_conf:
            raise SystemExit('v1_manifest missing in source or target')
        differing = sorted(k for k in set(src_conf['manifest']) | set(dst_conf['manifest'])
                           if src_conf['manifest'].get(k) != dst_conf['manifest'].get(k))
        if differing and not (args.allow_ollama_version and differing == ['ollama_version']):
            raise SystemExit(f'manifests differ in {differing}; source config_id {src_conf["config_id"]}, '
                             f'target {dst_conf["config_id"]}' +
                             (' (only ollama_version: see --allow-ollama-version)' if differing == ['ollama_version'] else ''))
        # Copied chunks keep the source embedding_config_id, so their provenance stays visible.
        config_id = src_conf['config_id']
        present = {r['doc_id'] for r in dst.execute('SELECT doc_id FROM documents').fetchall()}
        todo = [d for d in docs if d.doc_id not in present]
        print(json.dumps({'corpus_documents': len(docs), 'already_in_target': len(docs) - len(todo),
                          'source_config_id': config_id, 'target_config_id': dst_conf['config_id'],
                          'manifest_differences': {k: [src_conf['manifest'].get(k), dst_conf['manifest'].get(k)]
                                                   for k in differing}}))

        copied = copied_chunks = 0
        not_in_source, text_differs, other_config = [], [], []
        started = time.perf_counter()
        for group in batches(todo, args.batch):
            ids = [d.doc_id for d in group]
            source_hash = {r['doc_id']: r['original_text_sha256'] for r in src.execute(
                'SELECT doc_id, original_text_sha256 FROM documents WHERE doc_id = ANY(%s)', (ids,)).fetchall()}
            foreign = {r['doc_id'] for r in src.execute(
                'SELECT DISTINCT doc_id FROM chunks WHERE doc_id = ANY(%s) AND embedding_config_id <> %s',
                (ids, config_id)).fetchall()}
            take = []
            for d in group:
                if d.doc_id not in source_hash:
                    not_in_source.append(d.doc_id)
                elif source_hash[d.doc_id] != text_hash(d.text):
                    text_differs.append(d.doc_id)
                elif d.doc_id in foreign:
                    other_config.append(d.doc_id)
                else:
                    take.append(d)
            if not take:
                continue
            take_ids = [d.doc_id for d in take]
            with dst.transaction():
                with dst.cursor() as cur:
                    cur.executemany(
                        'INSERT INTO documents(doc_id, logical_doc_id, title, source_uri, original_text, '
                        'original_text_sha256, source_metadata) VALUES (%s,%s,%s,%s,%s,%s,%s)',
                        [(d.doc_id, d.doc_id, d.title, d.source_uri, d.text, text_hash(d.text),
                          Jsonb(d.source_metadata)) for d in take])
                with src.cursor().copy(
                        f'COPY (SELECT {CHUNK_COLUMNS} FROM chunks WHERE doc_id = ANY(%s) '
                        f'ORDER BY doc_id, chunk_index) TO STDOUT', (take_ids,)) as out, \
                        dst.cursor().copy(f'COPY chunks ({CHUNK_COLUMNS}) FROM STDIN') as inp:
                    for block in out:
                        inp.write(block)
            copied += len(take)
            copied_chunks += dst.execute('SELECT count(*) AS n FROM chunks WHERE doc_id = ANY(%s)',
                                         (take_ids,)).fetchone()['n']
            print(f'{copied} Dokumente, {copied_chunks} Chunks kopiert '
                  f'({time.perf_counter() - started:.0f}s)', flush=True)

        print(json.dumps({'copied_documents': copied, 'copied_chunks': copied_chunks,
                          'not_in_source': len(not_in_source), 'text_differs': len(text_differs),
                          'other_config': len(other_config),
                          'examples': (not_in_source + text_differs + other_config)[:10],
                          'seconds': round(time.perf_counter() - started, 1),
                          'next': 'uv run wipro ingest <corpus> (embeds only the remaining documents)'},
                         indent=2))


if __name__ == '__main__':
    main()
