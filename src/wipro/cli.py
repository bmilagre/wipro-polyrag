import argparse
from datetime import date
import json
import os
from pathlib import Path
import sys
import time

import httpx

from .api import VARIANTS
from .config import Config, digest
from .corpus import read_jsonl
from .embedding import DEFAULT_BATCH_SIZE, OllamaEmbedder, validate_batch_size
from .evaluation import retrieval_metrics
from .progress import IngestProgress
from .store import (DEFAULT_DOCUMENT_BATCH_SIZE, DEFAULT_HNSW_EF_SEARCH, DEFAULT_IVFFLAT_PROBES,
                    VECTOR_INDEX_MODES, IngestStats, Store, VectorSearch)


def emit(value):
    print(json.dumps(value, ensure_ascii=False, allow_nan=False))


def check_as_of(value, where="--as-of"):
    """Reference date as in the API: None or YYYY-MM-DD; anything else is an error, not silently 'no date'."""
    if value is None:
        return None
    try:
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError
        date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{where}: reference date must be a valid YYYY-MM-DD, got {value!r}.") from None
    return value


V3_ONLY_FLAGS = ("no_interval_filter", "no_graph", "type_family", "fill_graph_only", "version_context")


def check_v3_flags(parser, args):
    """V3 ablation flags have no effect on other variants; refuse them instead of labelling a run wrongly."""
    used = [name for name in V3_ONLY_FLAGS if getattr(args, name, False)]
    if used and args.variant != "v3":
        parser.error(f"{', '.join('--' + n.replace('_', '-') for n in used)} only apply to --variant v3.")
    if getattr(args, "version_context", False):
        if not args.answer:
            parser.error("--version-context only changes the answer prompt; use it with --answer.")
        if args.no_graph:
            parser.error("--version-context needs the graph; it cannot be combined with --no-graph.")


def with_maintenance(store, result, *, dry_run=False):
    """After a completed import, run the in-database maintenance and report it (docs/pflege.md)."""
    maintain = getattr(store, "maintain", None)
    if dry_run or maintain is None or not isinstance(result, dict):
        return result
    maintenance = maintain("import")
    return {**result, "maintenance": maintenance} if maintenance else result


def report_ingest_stats(progress, timings, *, label="Importzeiten"):
    progress.message(f"{label}: Vorbereitung {timings['preparation_seconds']:.1f}s, "
                     f"DB-Pruefung {timings['lookup_seconds']:.1f}s, "
                     f"Embedding {timings['embedding_seconds']:.1f}s, "
                     f"Speichern {timings['write_seconds']:.1f}s; "
                     f"{timings['new_documents_per_second']:.1f} neue Dok/s, "
                     f"{timings['embedded_chunks_per_second']:.1f} neue Chunks/s.")


def retrieve(variant, query, store, embedder, manifest, *, as_of=None, v3=None):
    """Run one query; returns hits and variant-specific fields for the result record."""
    if variant == "v3":
        return v3.retrieve(query, as_of, embedder, manifest)
    started = time.perf_counter()
    if variant == "bm25":
        hits, config = store.search_bm25(query, manifest)
        return hits, {"retrieval_config_id": digest({"bm25": config, "top_k": 5}),
                      "timings": {"bm25_seconds": time.perf_counter() - started}}
    vector = embedder.embed(query, query=True).vector
    embedding_seconds = time.perf_counter() - started
    if variant == "v1":
        hits = store.search(vector, manifest)
        vector_index = getattr(store, "vector_search_config", lambda: None)()
        # The exact V1 keeps its record without retrieval_config_id; an ANN run is marked.
        return hits, ({"retrieval_config_id": digest({"v1": {"top_k": 5}, "vector_index": vector_index})}
                      if vector_index else {})
    hits, details = store.search_hybrid(vector, query, manifest)
    return hits, {"retrieval_config_id": digest(details.pop("retrieval_config")),
                  "timings": {"embedding_seconds": embedding_seconds, **details.pop("timings")},
                  **details}


def _make_v3(cfg, store, args, *, refresh_on_change=False):
    from .graph_store import GraphReader
    from .llm_backend import make_client
    from .query_interpretation import SlmInterpreter
    from .v3_retrieval import V3Retriever

    slm_client = make_client(cfg.ollama_url, timeout=args.slm_timeout)
    try:
        interpreter = SlmInterpreter(slm_client, args.slm_model)
        interpreter.check_model()
    except Exception:
        slm_client.close()
        raise
    graph = None if args.no_graph else GraphReader(store.conn, args.graph)
    return V3Retriever(store, interpreter, interval_filter=not args.no_interval_filter, graph=graph,
                       type_family=args.type_family, fill_graph_only=args.fill_graph_only,
                       version_context=args.version_context, refresh_on_change=refresh_on_change)


def _make_answerer(cfg, args):
    from hashlib import sha256 as _sha256
    from tokenizers import Tokenizer
    from .answer_generation import AnswerGenerator
    from .llm_backend import make_client

    tokenizer = Tokenizer.from_file(cfg.tokenizer_path)
    client = make_client(cfg.ollama_url, timeout=args.slm_timeout)
    try:
        answerer = AnswerGenerator(
            client, args.answer_model,
            lambda text: len(tokenizer.encode(text, add_special_tokens=False).ids),
            tokenizer_id="gemma:" + _sha256(Path(cfg.tokenizer_path).read_bytes()).hexdigest()[:16],
            facts_mode=getattr(args, "version_context", False),
        )
        answerer.check_model()
    except Exception:
        client.close()
        raise
    return answerer


def main(argv=None):
    parser = argparse.ArgumentParser(description="WIPRO: exact vector (V1) and hybrid BM25/RRF (V2) retrieval")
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
    ingest.add_argument("--extend", action="store_true",
                        help="Add a further corpus file to a finished import (e.g. a test-set extension)")
    ingest.add_argument("--no-progress", action="store_true",
                        help="Disable terminal progress on stderr (JSON summary is unchanged)")
    ingest.add_argument('--extractions', type=Path, help='Import extraction-candidates-v2 JSONL with each document')
    ingest.add_argument('--extraction-manifest', type=Path, help='Optional manifest path; default beside the extraction file')
    ingest.add_argument('--replace-extractions', action='store_true', help='Explicitly replace different existing JSONB extractions')
    imports = sub.add_parser('import-extractions', help='Import extraction JSONB for existing documents; no Ollama calls')
    imports.add_argument('extractions', type=Path)
    imports.add_argument('--manifest', type=Path, help='Default: extraction file with .manifest.json suffix')
    imports.add_argument('--replace', action='store_true', help='Explicitly replace different existing JSONB extractions')
    imports.add_argument('--dry-run', action='store_true', help='Check the complete import without writing')
    projection = sub.add_parser('project-attributes',
                                help='Fill typed filter columns from confirmed JSONB attributes (E41)')
    projection.add_argument('--dry-run', action='store_true', help='Report the changes without writing')
    relations = sub.add_parser('extract-relations', help='Extract the eight relation types with a local SLM')
    relations.add_argument('corpus', type=Path)
    relations.add_argument('--model', required=True)
    relations.add_argument('--output', type=Path, required=True)
    relations.add_argument('--ollama-url', default='http://localhost:11434')
    relations.add_argument('--doc-id', action='append', default=[])
    relations.add_argument('--num-ctx', type=int, default=8192)
    relations.add_argument('--num-predict', type=int, default=4096)
    thinking = relations.add_mutually_exclusive_group()
    thinking.add_argument('--no-think', dest='think', action='store_false', help='Disable thinking (default)')
    thinking.add_argument('--think', dest='think', action='store_true', help='Enable model thinking; may require a larger answer budget')
    relations.set_defaults(think=False)
    relations.add_argument('--timeout', type=float, default=3600)
    relations.add_argument('--shard', help='Process only shard i of N, e.g. 1/4 (same command on every machine)')
    relations.add_argument('--workers', type=int, default=1,
                           help='Documents sent to Ollama at once; needs OLLAMA_NUM_PARALLEL >= workers')
    relations.add_argument('--resume', action='store_true',
                           help='Continue an existing output with the same configuration; retries incomplete documents')
    relations.add_argument('--takeover', action='store_true',
                           help='Continue a shard folder another device locked (moved deliberately)')
    graph_init = sub.add_parser('init-graph', help='Add relation JSONB storage and initialize the AGE graph')
    graph_init.add_argument('--graph', default='wipro_knowledge')
    graph_init.add_argument('--migration', type=Path, default=Path('database/relations.sql'))
    graph_sync = sub.add_parser('sync-graph', help='Resolve a complete relation run and atomically synchronize JSONB and AGE')
    graph_sync.add_argument('relations', type=Path)
    graph_sync.add_argument('--manifest', type=Path)
    graph_sync.add_argument('--graph', default='wipro_knowledge')
    graph_sync.add_argument('--entity-namespace', help='Exact-name entity namespace; default is the graph name')
    graph_sync.add_argument('--dry-run', action='store_true')
    graph_sync.add_argument('--rule', action='append', default=[],
                            choices=['version-edges-v2', 'contract-family-v1', 'ticket-references-v1'],
                            help='opt-in resolver rules: version-edges-v2 (E44, E48, executed AMENDS/SUPERSEDES), '
                                 'contract-family-v1 (E47, DESCRIBES/HAS_PARTY/REFERENCES from the header), '
                                 'ticket-references-v1 (E49, REFERENCES from an issue ticket to the documents it names)')
    bm25 = sub.add_parser("init-bm25", help="V2: build the BM25 index after a finished import")
    bm25.add_argument("--ddl", type=Path, default=Path("database/bm25.sql"))
    bm25.add_argument("--repin", action="store_true",
                      help="After `ingest --extend`: pin the existing index to the extended corpus")
    variant_help = ("v1: exact vector (default); v2: vector + BM25 with RRF; bm25: lexical control only; "
                    "v3: confirmed attributes/validity + vector (docs/v3-retrieval.md)")
    search = sub.add_parser("search", help="Return five chunks")
    search.add_argument("query")
    search.add_argument("--variant", choices=VARIANTS, default="v1", help=variant_help)
    search.add_argument("--as-of", help="Reference date YYYY-MM-DD, same for all variants (V3 uses it)")
    evaluate = sub.add_parser("evaluate", help="Evaluate retrieval against document-level labels")
    evaluate.add_argument("questions", type=Path)
    evaluate.add_argument("--variant", choices=VARIANTS, default="v1", help=variant_help)
    serve = sub.add_parser("serve", help="Expose a local HTTP/JSON API for a search agent")
    serve.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    serve.add_argument("--port", type=int, default=8080, help="Bind port (default: 8080)")
    serve.add_argument("--no-answer", action="store_true", help="Disable answer generation on /search")
    for command in (search, evaluate):
        command.add_argument("--answer", action="store_true",
                             help="Also generate an answer with the shared prompt (same for all variants, E26)")
    for command in (search, evaluate, serve):
        command.add_argument("--slm-model", default="gemma4:e4b", help="V3: local SLM for query interpretation")
        command.add_argument("--slm-timeout", type=float, default=600)
        command.add_argument("--no-interval-filter", action="store_true",
                             help="V3 ablation A1: ignore confirmed valid_from/valid_to")
        command.add_argument("--no-graph", action="store_true",
                             help="V3 ablation A2: no graph search and no edge-based exclusions")
        command.add_argument("--type-family", action="store_true",
                             help="V3 ablation V3-T (E52): a contract type keeps its contract family "
                                  "and lease types do not exclude each other")
        command.add_argument("--fill-graph-only", action="store_true",
                             help="V3 ablation V3-G (E53): reaching admissible graph documents, nothing from "
                                  "outside them fills the top 5")
        command.add_argument("--version-context", action="store_true",
                             help="V3 ablation V3-G (E53): confirmed version links of the documents in the "
                                  "context go to the answer prompt (with --answer; own answer configuration)")
        command.add_argument("--graph", default="wipro_knowledge", help="V3: AGE graph name")
        command.add_argument("--answer-model", default="gemma4:e4b", help="Local answer model (Ollama)")
        command.add_argument("--vector-index", choices=VECTOR_INDEX_MODES, default="exact",
                             help="Vector search path: exact (default, reference of all measurements) or the "
                                  "approximate hnsw/ivfflat index from database/vector-<mode>.sql")
        command.add_argument("--ef-search", type=int, default=DEFAULT_HNSW_EF_SEARCH,
                             help="hnsw: candidate list size per query (recall vs. speed)")
        command.add_argument("--probes", type=int, default=DEFAULT_IVFFLAT_PROBES,
                             help="ivfflat: lists searched per query (recall vs. speed)")
    args = parser.parse_args(argv)
    if args.command in ("search", "evaluate"):
        check_v3_flags(parser, args)
    if args.command == "search":
        try:
            check_as_of(args.as_of)
        except ValueError as exc:
            parser.error(str(exc))
    if args.command == "ingest":
        try:
            validate_batch_size(args.batch_size)
            validate_batch_size(args.document_batch_size)
        except ValueError as exc:
            parser.error(str(exc))
        if not args.extractions and (args.extraction_manifest or args.replace_extractions):
            parser.error('--extraction-manifest and --replace-extractions require --extractions.')
    if args.command == 'import-extractions':
        from .extraction_import import ExtractionRun
        run = ExtractionRun.load(args.extractions, args.manifest)
        dsn = os.environ.get('DATABASE_URL')
        if not dsn:
            raise ValueError('Set DATABASE_URL to the target experiment database.')
        store = Store(dsn)
        try:
            emit(with_maintenance(store, store.import_extractions(run, replace=args.replace, dry_run=args.dry_run),
                                 dry_run=args.dry_run))
        finally:
            store.close()
        return
    if args.command == 'project-attributes':
        dsn = os.environ.get('DATABASE_URL')
        if not dsn:
            raise ValueError('Set DATABASE_URL to the target experiment database.')
        store = Store(dsn)
        try:
            emit(with_maintenance(store, store.project_attributes(dry_run=args.dry_run), dry_run=args.dry_run))
        finally:
            store.close()
        return
    if args.command == 'extract-relations':
        from .relation_extraction import extract_to_file
        from .sharding import parse_shard
        try:
            emit(extract_to_file(args.corpus, args.output, model=args.model, ollama_url=args.ollama_url,
                                 doc_ids=args.doc_id, num_ctx=args.num_ctx, num_predict=args.num_predict,
                                 think=args.think, timeout=args.timeout, shard=parse_shard(args.shard),
                                 workers=args.workers, resume=args.resume, takeover=args.takeover,
                                 progress=lambda line: print(line, file=sys.stderr, flush=True)))
        except KeyboardInterrupt:
            print('Interrupted; finished documents are kept. Run the same command with --resume to continue.',
                  file=sys.stderr, flush=True)
            sys.exit(130)
        return
    if args.command in ('init-graph', 'sync-graph'):
        from .graph_store import GraphStore
        from .relation_resolution import RelationRun
        run = RelationRun.load(args.relations, args.manifest) if args.command == 'sync-graph' else None
        dsn = os.environ.get('DATABASE_URL')
        if not dsn:
            raise ValueError('Set DATABASE_URL to the target experiment database.')
        store = Store(dsn)
        try:
            graph = GraphStore(store.conn, args.graph)
            if args.command == 'init-graph':
                emit(graph.initialize(args.migration))
            else:
                emit(with_maintenance(store, graph.sync(run, dry_run=args.dry_run, namespace=args.entity_namespace,
                                                        rules=tuple(args.rule)), dry_run=args.dry_run))
        finally:
            store.close()
        return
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
    v3 = None
    answerer = None
    service = None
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
        if args.command in ("search", "evaluate", "serve"):
            store.vector_search = VectorSearch(args.vector_index, ef_search=args.ef_search, probes=args.probes)
        if args.command in ("search", "evaluate") and args.variant == "v3":
            v3 = _make_v3(cfg, store, args)
        if args.command in ("search", "evaluate") and args.answer:
            answerer = _make_answerer(cfg, args)
        if args.command == "init-db":
            store.initialize(args.schema, manifest)
            emit({"initialized": True, "dimension": manifest["dimension"], "config_id": digest(manifest)})
        elif args.command == "ingest":
            from .benchmark import file_hash
            from .extraction_import import ExtractionRun
            extractions = ExtractionRun.load(args.extractions, args.extraction_manifest) if args.extractions else None
            corpus_hash = file_hash(args.corpus, progress=progress.message)
            documents = read_jsonl(args.corpus)
            document_count = progress.validation(extractions.validate_corpus(documents) if extractions else documents)
            if not document_count:
                raise ValueError("Corpus contains no documents.")
            if file_hash(args.corpus, progress=progress.message) != corpus_hash:
                raise ValueError("Corpus changed during validation.")
            store.begin_corpus(manifest, corpus_hash, extend=args.extend)
            counts = {"inserted": 0, "unchanged": 0}
            progress.start(document_count)
            stats = IngestStats()
            next_report = time.perf_counter() + 30
            extraction_options = ({'extractions': extractions, 'replace_extractions': args.replace_extractions}
                                  if extractions is not None else {})
            for result in store.ingest_many(
                read_jsonl(args.corpus), manifest, embedder, batch_size=args.batch_size,
                document_batch_size=args.document_batch_size, progress=progress.status, stats=stats,
                **extraction_options,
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
            emit(with_maintenance(store, {
                **counts, "corpus_sha256": corpus_hash, "extension": args.extend, "ready": True,
                "embedding_batch_size": args.batch_size,
                "document_batch_size": args.document_batch_size,
                "ingestion_stats": timings,
                "embedding_token_diagnostics": getattr(embedder, "token_diagnostics", {})}))
        elif args.command == "init-bm25":
            if args.repin:
                emit({"repinned": True, **store.repin_bm25(manifest)})
            else:
                print("V2: BM25-Index wird aufgebaut; beim Vollkorpus kann das laenger dauern ...",
                      file=sys.stderr)
                emit({"initialized": True, **store.initialize_bm25(args.ddl, manifest)})
        elif args.command == "search":
            started = time.perf_counter()
            hits, extra = retrieve(args.variant, args.query, store, embedder, manifest,
                                   as_of=args.as_of, v3=v3)
            elapsed = time.perf_counter() - started
            if answerer:
                extra["answer"] = answerer.answer(args.query, args.as_of, hits, extra.get("version_facts"))
            emit({"query": args.query, "variant": args.variant, "as_of": args.as_of, "hits": hits,
                  "elapsed_seconds": elapsed, "config_id": digest(manifest), **extra})
        elif args.command == "evaluate":
            rows = [json.loads(line) for line in args.questions.read_text(encoding="utf-8").splitlines()
                    if line.strip()]
            if not rows:
                raise ValueError("No evaluation questions.")
            ids = set()
            for row in rows:
                if (not isinstance(row.get("query_id"), str) or not row["query_id"]
                        or row["query_id"] in ids or not isinstance(row.get("query"), str)
                        or not row["query"].strip() or not isinstance(row.get("relevant_doc_ids"), list)
                        or any(not isinstance(x, str) for x in row["relevant_doc_ids"])):
                    raise ValueError("Invalid question or duplicate query_id.")
                check_as_of(row.get("as_of"), f"{row['query_id']}: as_of")
                ids.add(row["query_id"])
            scores = []
            for row in rows:
                started = time.perf_counter()
                hits, extra = retrieve(args.variant, row["query"], store, embedder, manifest,
                                       as_of=row.get("as_of"), v3=v3)
                elapsed = time.perf_counter() - started
                metrics = retrieval_metrics(hits, row["relevant_doc_ids"])
                scores.append(metrics)
                if answerer:
                    # Only question and reference date reach the prompt; no gold fields.
                    extra["answer"] = answerer.answer(row["query"], row.get("as_of"), hits, extra.get("version_facts"))
                emit({"query_id": row["query_id"], "variant": args.variant, "metrics": metrics,
                      "hits": hits, "elapsed_seconds": elapsed,
                      "config_id": digest(manifest), **extra})
            eligible = [s for s in scores if s["relevant_documents"]]
            emit({"summary": {
                "variant": args.variant,
                "questions": len(rows), "questions_without_relevance_labels": len(rows) - len(eligible),
                **{key: sum(s[key] for s in eligible) / len(eligible) if eligible else None
                   for key in ("recall_at_5", "mrr_at_5")},
            }})
        elif args.command == "serve":
            from .api import SearchService, make_server
            from .graph_store import GraphReader

            store._verify_ready(manifest)
            graph_reader = None if args.no_graph else GraphReader(store.conn, args.graph)
            service = SearchService(
                store, embedder, manifest,
                v3_factory=lambda: _make_v3(cfg, store, args, refresh_on_change=True),
                answerer_factory=None if args.no_answer else (lambda: _make_answerer(cfg, args)),
                graph_reader=graph_reader,
                slm_model=args.slm_model,
                answer_model=None if args.no_answer else args.answer_model,
            )
            server = make_server(service, host=args.host, port=args.port)
            actual_host, actual_port = server.server_address[:2]
            emit({"serving": True, "url": f"http://{actual_host}:{actual_port}",
                  "config_id": digest(manifest), "graph": None if args.no_graph else args.graph})
            sys.stdout.flush()
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
    finally:
        if progress:
            progress.close()
        embedder.close()
        if v3:
            v3.interpreter.client.close()
        if answerer:
            answerer.client.close()
        if service:
            if service._v3:
                service._v3.interpreter.client.close()
            if service._answerer:
                service._answerer.client.close()
        if store:
            store.close()


def run(argv=None):
    """Console entry point: expected failures end with a short message and exit code 1.

    main() keeps raising, so tests and scripts calling it directly still see the exception.
    """
    try:
        main(argv)
    except (ValueError, OSError, httpx.HTTPError) as exc:
        print(f"WIPRO stopped: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    run()
