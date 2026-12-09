"""EnterpriseRAG-Bench downloader adapted from public_arm's fetch_enterpriserag.

Preserves original text and IDs; no mail conversion or title injection.
"""
from collections import Counter
from hashlib import blake2b, sha256
from importlib.metadata import version
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time

from .corpus import Document

DATASET = "onyx-dot-app/EnterpriseRAG-Bench"
DOCUMENTS = "data/documents/test.parquet"
QUESTIONS = "data/questions/test.parquet"


def report_progress(message: str):
    # Flush immediately, including in Windows terminals; stdout stays valid JSON.
    print(message, file=sys.stderr, flush=True)


def file_hash(path: Path, *, progress=None) -> str:
    h = sha256()
    size = path.stat().st_size
    processed = 0
    last_report = time.monotonic()
    if progress:
        progress(f"Prüfsumme: {path.name} (0 / {size:,} Bytes)")
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
            processed += len(block)
            if progress and time.monotonic() - last_report >= 5:
                progress(f"Prüfsumme: {path.name} ({processed:,} / {size:,} Bytes)")
                last_report = time.monotonic()
    if progress:
        progress(f"Prüfsumme fertig: {path.name} ({processed:,} Bytes)")
    return h.hexdigest()


def keep_document(doc_id: str, rate: float) -> bool:
    # Reused from public_arm: stable across source row ordering and source types.
    return rate >= 1 or int.from_bytes(blake2b(doc_id.encode(), digest_size=8).digest(), "big") / (1 << 64) < rate


def parquet_rows(path: Path):
    import pyarrow.parquet as pq
    for batch in pq.ParquetFile(path).iter_batches(batch_size=256):
        yield from batch.to_pylist()


def write_record(stream, value):
    stream.write(json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n")


def question_record(row: dict) -> dict:
    for key in ("question_id", "question"):
        if not isinstance(row.get(key), str) or not row[key].strip():
            raise ValueError(f"Question has invalid {key}.")
    expected = row.get("expected_doc_ids")
    if not isinstance(expected, list) or any(not isinstance(x, str) or not x for x in expected):
        raise ValueError("expected_doc_ids must be a list of original string IDs (possibly empty).")
    return {
        "query_id": row["question_id"],
        "query": row["question"],
        "relevant_doc_ids": expected,
        "expected_answer": row.get("gold_answer"),
        "answer_facts": row.get("answer_facts"),
        "question_type": row.get("question_type"),
        "unanswerable": row.get("question_type") == "info_not_found",
        "has_retrieval_labels": bool(expected),
    }


def export_snapshot(snapshot: Path, out: Path, *, revision: str, sample_size: int | None = None,
                    duplicate_policy: str = "error", nul_policy: str = "error",
                    progress=report_progress) -> dict:
    """Convert a verified Hub snapshot into an atomic, self-describing V1 dataset."""
    import pyarrow.parquet as pq
    if duplicate_policy not in ("error", "keep-first"):
        raise ValueError("duplicate_policy must be error or keep-first.")
    if nul_policy not in ("error", "quarantine"):
        raise ValueError("nul_policy must be error or quarantine.")
    if sample_size is not None and (type(sample_size) is not int or sample_size <= 0):
        raise ValueError("sample_size must be a positive integer, or omitted for the full corpus.")
    if out.exists():
        raise FileExistsError(f"Output already exists: {out}; choose a new experiment directory.")
    progress("Export: Benchmark-Fragen lesen und prüfen …")
    raw_questions = list(parquet_rows(snapshot / QUESTIONS))
    questions = [question_record(row) for row in raw_questions]
    if not questions or len({q["query_id"] for q in questions}) != len(questions):
        raise ValueError("Questions are empty or contain duplicate IDs.")
    gold = {doc_id for q in questions for doc_id in q["relevant_doc_ids"]}
    total = pq.ParquetFile(snapshot / DOCUMENTS).metadata.num_rows
    if total <= 0:
        raise ValueError("Document source is empty.")
    rate = min(1.0, sample_size / total) if sample_size is not None else 1.0
    progress(f"Export: {total:,} Dokumentzeilen lesen; {len(questions):,} Fragen. "
             "Noch keine Embeddings oder DB-Schreibzugriffe.")
    started = time.monotonic()
    last_report = started
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=".enterpriserag-", dir=out.parent))
    try:
        seen, written = {}, set()
        source_rows = 0
        duplicate_rows = 0
        conflicting_rows = 0
        conflicting_ids = set()
        quarantined = set()
        counts = Counter()
        with (temp / "corpus.jsonl").open("w", encoding="utf-8", newline="\n") as corpus, \
             (temp / "duplicate-conflicts.jsonl").open("w", encoding="utf-8", newline="\n") as conflicts, \
             (temp / "quarantined-documents.jsonl").open("w", encoding="utf-8", newline="\n") as quarantine:
            for row in parquet_rows(snapshot / DOCUMENTS):
                source_rows += 1
                if source_rows == 1 or source_rows % 10_000 == 0 or time.monotonic() - last_report >= 5:
                    progress(f"Export: {source_rows:,} / {total:,} Zeilen "
                             f"({100 * source_rows / total:.1f} %), "
                             f"{len(written):,} Dokumente geschrieben, "
                             f"{conflicting_rows:,} ID-Konflikte, "
                             f"{len(quarantined):,} in Quarantäne.")
                    last_report = time.monotonic()
                doc_id = row.get("doc_id")
                if not isinstance(doc_id, str) or not doc_id:
                    raise ValueError("Document has no original string doc_id.")
                fingerprint = sha256(json.dumps(row, ensure_ascii=False, sort_keys=True,
                                               separators=(",", ":"), allow_nan=False).encode()).digest()
                if doc_id in seen:
                    if seen[doc_id][0] != fingerprint:
                        if duplicate_policy == "error":
                            raise ValueError(f"Conflicting source document ID: {doc_id}; "
                                             "the same ID has different text, title or metadata. "
                                             "Inspect the source or explicitly use "
                                             "--duplicate-policy keep-first to keep the first row "
                                             "and record other variants in duplicate-conflicts.jsonl.")
                        conflicting_rows += 1
                        conflicting_ids.add(doc_id)
                        write_record(conflicts, {
                            "doc_id": doc_id, "kept_source_row": seen[doc_id][1],
                            "kept_record_sha256": seen[doc_id][0].hex(),
                            "excluded_source_row": source_rows,
                            "excluded_record_sha256": fingerprint.hex(),
                            "selected_for_export": doc_id in written,
                            "is_gold_document": doc_id in gold,
                            "excluded_record": row,
                        })
                        continue
                    duplicate_rows += 1
                    continue
                seen[doc_id] = (fingerprint, source_rows)
                if doc_id not in gold and not keep_document(doc_id, rate):
                    continue
                content = row.get("content")
                title = row.get("title")
                # Validate rather than coerce, strip or silently drop empty source text.
                metadata = {k: v for k, v in row.items() if k not in ("doc_id", "content", "title")}
                metadata["wipro_provenance"] = {"dataset": DATASET, "revision": revision}
                record = {
                    "doc_id": doc_id, "text": content, "title": title,
                    "source_uri": f"hf://datasets/{DATASET}@{revision}/{DOCUMENTS}",
                    "source_metadata": metadata,
                }
                if isinstance(content, str) and "\0" in content:
                    if nul_policy == "error":
                        raise ValueError(f"Source document {doc_id} contains NUL characters. "
                                         "PostgreSQL text cannot store them. Explicitly use "
                                         "--nul-policy quarantine to preserve the original "
                                         "in quarantined-documents.jsonl and exclude it from retrieval.")
                    quarantined.add(doc_id)
                    write_record(quarantine, {"doc_id": doc_id, "source_row": source_rows,
                                              "reason": "NUL in original content",
                                              "source_record": row})
                    continue
                Document(**record)
                write_record(corpus, record)
                written.add(doc_id)
                counts[str(row.get("source_type", "unknown"))] += 1
        if source_rows != total:
            raise ValueError("Read row count differs from the Parquet metadata.")
        missing = sorted(gold - written)
        if missing:
            raise ValueError(f"{len(missing)} expected documents are missing, e.g. {missing[:5]}. "
                             "No questions or relevance labels were silently removed.")
        progress(f"Export: {source_rows:,} / {total:,} Zeilen gelesen; "
                 f"{len(written):,} Dokumente geschrieben. Fragen speichern …")
        with (temp / "questions.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
            for q in questions:
                write_record(stream, q)
        with (temp / "questions.raw.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
            for q in raw_questions:
                write_record(stream, q)
        if (snapshot / "README.md").exists():
            shutil.copy2(snapshot / "README.md", temp / "dataset-card.md")
        manifest = {
            "dataset": DATASET, "revision": revision, "split": "test",
            "exporter": "wipro-enterpriserag-v2",
            "sampling": {"method": "blake2b-64-threshold-plus-all-gold",
                         "requested_sample_size": sample_size, "rate": rate,
                         "full_corpus": rate == 1 and conflicting_rows == 0 and not quarantined,
                         "full_unique_id_selection": rate == 1},
            "source_documents": total, "exported_documents": len(written),
            "source_unique_documents": len(seen),
            "identical_duplicate_rows": duplicate_rows,
            "duplicate_policy": duplicate_policy,
            "identical_duplicate_policy": "collapse",
            "conflicting_duplicate_rows": conflicting_rows,
            "conflicting_document_ids": len(conflicting_ids),
            "conflicting_gold_document_ids": len(conflicting_ids & gold),
            "nul_policy": nul_policy,
            "quarantined_documents": len(quarantined),
            "questions": len(questions), "gold_documents": len(gold),
            "unanswerable_questions": sum(q["unanswerable"] for q in questions),
            "questions_without_retrieval_labels": sum(not q["has_retrieval_labels"] for q in questions),
            "documents_by_source": dict(sorted(counts.items())),
            "source_files": {name: file_hash(snapshot / name, progress=progress) for name in (DOCUMENTS, QUESTIONS)},
            "output_files": {p.name: file_hash(p, progress=progress) for p in sorted(temp.iterdir())},
            "dependencies": {"pyarrow": version("pyarrow"), "huggingface-hub": version("huggingface-hub")},
        }
        (temp / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8", newline="")
        if out.exists():
            raise FileExistsError(f"Output appeared while exporting: {out}")
        temp.rename(out)
        progress(f"Export fertig: {len(written):,} Dokumente, {len(questions):,} Fragen "
                 f"in {time.monotonic() - started:.1f} s. Ausgabe: {out}")
        return manifest
    finally:
        if temp.exists():
            shutil.rmtree(temp)


def download_benchmark(out: Path, *, revision: str = "main", sample_size: int | None = None,
                       cache_dir: Path | None = None, duplicate_policy: str = "error",
                       nul_policy: str = "error", progress=report_progress) -> dict:
    if out.exists():
        raise FileExistsError(f"Output already exists: {out}")
    if sample_size is not None and sample_size <= 0:
        raise ValueError("sample_size must be positive.")
    try:
        from huggingface_hub import HfApi, snapshot_download
        import pyarrow.parquet  # noqa: F401
    except ImportError as exc:
        raise ValueError("Install the downloader dependencies: uv sync --extra benchmark") from exc
    progress(f"Download: Dataset-Revision {revision} ermitteln …")
    info = HfApi().dataset_info(DATASET, revision=revision)
    if not info.sha:
        raise ValueError("Hub did not resolve an immutable dataset revision.")
    progress(f"Download: {info.sha}; Quelldateien laden oder aus dem Cache lesen …")
    path = snapshot_download(
        repo_id=DATASET, repo_type="dataset", revision=info.sha,
        allow_patterns=[DOCUMENTS, QUESTIONS, "README.md"],
        cache_dir=str(cache_dir) if cache_dir else None,
    )
    progress("Download abgeschlossen. Lokalen Export starten …")
    return export_snapshot(Path(path), out, revision=info.sha, sample_size=sample_size,
                           duplicate_policy=duplicate_policy, nul_policy=nul_policy, progress=progress)
