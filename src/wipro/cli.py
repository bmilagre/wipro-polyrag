import argparse
import json
import os
from pathlib import Path
import sys
import time

import httpx

from .config import Config, digest
from .corpus import read_jsonl
from .embedding import DEFAULT_BATCH_SIZE, OllamaEmbedder, validate_batch_size
from .evaluation import retrieval_metrics
from .progress import IngestProgress
from .store import DEFAULT_DOCUMENT_BATCH_SIZE, IngestStats, Store


def emit(value):
    print(json.dumps(value, ensure_ascii=False, allow_nan=False))


def report_ingest_stats(progress, timings, *, label="Importzeiten"):
    progress.message(f"{label}: Vorbereitung {timings['preparation_seconds']:.1f}s, "
                     f"DB-Pruefung {timings['lookup_seconds']:.1f}s, "
                     f"Embedding {timings['embedding_seconds']:.1f}s, "
                     f"Speichern {timings['write_seconds']:.1f}s; "
                     f"{timings['new_documents_per_second']:.1f} neue Dok/s, "
                     f"{timings['embedded_chunks_per_second']:.1f} neue Chunks/s.")


def main():
    parser = argparse.ArgumentParser(description="WIPRO V1: exact local vector retrieval")
    parser.add_argument("--config", type=Path, default=Path("wipro.toml"))
    sub = parser.add_subparsers(dest="command", required=True)
    fetch = sub.add_parser("download-benchmark", help="Download EnterpriseRAG-Bench and export V1 JSONL")
    fetch.add_argument("--out", type=Path, default=Path("data/enterpriserag"))
    fetch.add_argument("--revision", default="main", help="Hub revision, resolved to an immutable commit")
    fetch.add_argument("--sample-size", type=int, help="Approximate distractor sample plus all gold documents")
    fetch.add_argument("--cache-dir", type=Path)
    fetch.add_argument("--duplicate-policy", choices=["error", "keep-first"], default="error",
                       help="Conflicting IDs: fail (default) or retain the first row and report others")
    fetch.add_argument("--nul-policy", choices=["error", "quarantine"], default="error",
                       help="NUL text: fail (default) or preserve separately and exclude from retrieval")
    sub.add_parser("inspect-model", help="Read installed local Ollama model names/digests")
    sub.add_parser("preflight", help="Verify tokenizer, model digest, limits and vector dimension")
    init = sub.add_parser("init-db", help="Create schema in a fresh database")
    init.add_argument("--schema", type=Path, default=Path("database/schema.sql"))
    ingest = sub.add_parser("ingest", help="Import a frozen JSONL corpus, transaction per document")
    ingest.add_argument("corpus", type=Path)
    ingest.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE,
                        help="Maximum chunks per Ollama request across documents (default: 32)")
    ingest.add_argument("--document-batch-size", type=int, default=DEFAULT_DOCUMENT_BATCH_SIZE,
                        help="Maximum documents prepared together (default: 64; 1 uses per-document batching)")
    ingest.add_argument("--no-progress", action="store_true",
                        help="Disable terminal progress on stderr (JSON summary is unchanged)")
    search = sub.add_parser("search", help="Return five chunks, no filters or reranker")
    search.add_argument("query")
    evaluate = sub.add_parser("evaluate", help="Evaluate retrieval against document-level labels")
    evaluate.add_argument("questions", type=Path)
    args = parser.parse_args()
    if args.command == "ingest":
        try:
            validate_batch_size(args.batch_size)
            validate_batch_size(args.document_batch_size)
        except ValueError as exc:
            parser.error(str(exc))
    if args.command == "download-benchmark":
        from .benchmark import download_benchmark
        emit(download_benchmark(args.out, revision=args.revision,
                                sample_size=args.sample_size, cache_dir=args.cache_dir,
                                duplicate_policy=args.duplicate_policy, nul_policy=args.nul_policy))
        return
    if args.command == "inspect-model":
        with httpx.Client(timeout=10, trust_env=False) as client:
            response = client.get("http://localhost:11434/api/tags")
            response.raise_for_status()
            emit([{"name": m["name"], "digest": m["digest"]} for m in response.json()["models"]])
        return

    cfg = Config.load(args.config)
    embedder = OllamaEmbedder(cfg)
    store = None
    progress = IngestProgress(enabled=not args.no_progress) if args.command == "ingest" else None
    try:
        if progress:
            progress.message("Import: Modell, Tokenizer und Embedding-Dimension pruefen ...")
        manifest = {**cfg.manifest(), **embedder.preflight(), "pipeline_version": "v1.0"}
        if args.command == "preflight":
            emit({"config_id": digest(manifest), "manifest": manifest})
            return
        dsn = os.environ.get("DATABASE_URL")
        if not dsn:
            raise ValueError("Set DATABASE_URL to the local experiment database.")
        if progress:
            progress.message("Import: PostgreSQL-Verbindung herstellen ...")
        store = Store(dsn)
        if args.command == "init-db":
            store.initialize(args.schema, manifest)
            emit({"initialized": True, "dimension": manifest["dimension"], "config_id": digest(manifest)})
        elif args.command == "ingest":
            from .benchmark import file_hash
            corpus_hash = file_hash(args.corpus, progress=progress.message)
            document_count = progress.validation(read_jsonl(args.corpus))
            if not document_count:
                raise ValueError("Corpus contains no documents.")
            if file_hash(args.corpus, progress=progress.message) != corpus_hash:
                raise ValueError("Corpus changed during validation.")
            store.begin_corpus(manifest, corpus_hash)
            counts = {"inserted": 0, "unchanged": 0}
            progress.start(document_count)
            stats = IngestStats()
            next_report = time.perf_counter() + 30
            for result in store.ingest_many(
                read_jsonl(args.corpus), manifest, embedder, batch_size=args.batch_size,
                document_batch_size=args.document_batch_size, progress=progress.status, stats=stats,
            ):
                counts[result] += 1
                progress.advance(result)
                if time.perf_counter() >= next_report:
                    report_ingest_stats(progress, stats.summary(new_documents=counts["inserted"]),
                                        label="Zwischenstand")
                    next_report = time.perf_counter() + 30
            timings = stats.summary(new_documents=counts["inserted"])
            progress.close()
            report_ingest_stats(progress, timings)
            progress.message("Import: Abschliessende Dateipruefsumme berechnen ...")
            if file_hash(args.corpus, progress=progress.message) != corpus_hash:
                raise ValueError("Corpus changed during import; retrieval remains disabled.")
            store.finish_corpus()
            progress.message("Import abgeschlossen. Retrieval ist freigegeben.")
            emit({**counts, "corpus_sha256": corpus_hash, "ready": True,
                  "embedding_batch_size": args.batch_size,
                  "document_batch_size": args.document_batch_size,
                  "ingestion_stats": timings,
                  "embedding_token_diagnostics": getattr(embedder, "token_diagnostics", {})})
        elif args.command == "search":
            started = time.perf_counter()
            hits = store.search(embedder.embed(args.query, query=True).vector, manifest)
            emit({"query": args.query, "hits": hits, "elapsed_seconds": time.perf_counter() - started,
                  "config_id": digest(manifest)})
        elif args.command == "evaluate":
            rows = [json.loads(line) for line in args.questions.read_text().splitlines() if line.strip()]
            if not rows:
                raise ValueError("No evaluation questions.")
            ids = set()
            for row in rows:
                if (not isinstance(row.get("query_id"), str) or not row["query_id"]
                        or row["query_id"] in ids or not isinstance(row.get("query"), str)
                        or not row["query"].strip() or not isinstance(row.get("relevant_doc_ids"), list)
                        or any(not isinstance(x, str) for x in row["relevant_doc_ids"])):
                    raise ValueError("Invalid question or duplicate query_id.")
                ids.add(row["query_id"])
            scores = []
            for row in rows:
                started = time.perf_counter()
                hits = store.search(embedder.embed(row["query"], query=True).vector, manifest)
                metrics = retrieval_metrics(hits, row["relevant_doc_ids"])
                scores.append(metrics)
                emit({"query_id": row["query_id"], "metrics": metrics, "hits": hits,
                      "elapsed_seconds": time.perf_counter() - started, "config_id": digest(manifest)})
            eligible = [s for s in scores if s["relevant_documents"]]
            emit({"summary": {
                "questions": len(rows), "questions_without_relevance_labels": len(rows) - len(eligible),
                **{key: sum(s[key] for s in eligible) / len(eligible) if eligible else None
                   for key in ("recall_at_5", "mrr_at_5")},
            }})
    finally:
        if progress:
            progress.close()
        embedder.close()
        if store:
            store.close()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, httpx.HTTPError) as exc:
        print(f"V1 stopped: {exc}", file=sys.stderr)
        sys.exit(1)
