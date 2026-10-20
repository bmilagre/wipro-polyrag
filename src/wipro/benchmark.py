"""EnterpriseRAG-Bench downloader adapted from public_arm's fetch_enterpriserag.

Preserves original text and IDs; no mail conversion or title injection.
"""
from collections import Counter
from hashlib import blake2b, sha256
from importlib.metadata import version
import json
from pathlib import Path
import shutil
import tempfile

from .corpus import Document

DATASET = "onyx-dot-app/EnterpriseRAG-Bench"
DOCUMENTS = "data/documents/test.parquet"
QUESTIONS = "data/questions/test.parquet"


def file_hash(path: Path) -> str:
    h = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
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


def export_snapshot(snapshot: Path, out: Path, *, revision: str, sample_size: int | None = None) -> dict:
    """Convert a verified Hub snapshot into an atomic, self-describing V1 dataset."""
    import pyarrow.parquet as pq
    if sample_size is not None and (type(sample_size) is not int or sample_size <= 0):
        raise ValueError("sample_size must be a positive integer, or omitted for the full corpus.")
    if out.exists():
        raise FileExistsError(f"Output already exists: {out}; choose a new experiment directory.")
    raw_questions = list(parquet_rows(snapshot / QUESTIONS))
    questions = [question_record(row) for row in raw_questions]
    if not questions or len({q["query_id"] for q in questions}) != len(questions):
        raise ValueError("Questions are empty or contain duplicate IDs.")
    gold = {doc_id for q in questions for doc_id in q["relevant_doc_ids"]}
    total = pq.ParquetFile(snapshot / DOCUMENTS).metadata.num_rows
    if total <= 0:
        raise ValueError("Document source is empty.")
    rate = min(1.0, sample_size / total) if sample_size is not None else 1.0
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=".enterpriserag-", dir=out.parent))
    try:
        seen, written = set(), set()
        counts = Counter()
        with (temp / "corpus.jsonl").open("w", encoding="utf-8", newline="\n") as corpus:
            for row in parquet_rows(snapshot / DOCUMENTS):
                doc_id = row.get("doc_id")
                if not isinstance(doc_id, str) or not doc_id:
                    raise ValueError("Document has no original string doc_id.")
                if doc_id in seen:
                    raise ValueError(f"Duplicate source document ID: {doc_id}")
                seen.add(doc_id)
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
                Document(**record)
                write_record(corpus, record)
                written.add(doc_id)
                counts[str(row.get("source_type", "unknown"))] += 1
        if len(seen) != total:
            raise ValueError("Read row count differs from the Parquet metadata.")
        missing = sorted(gold - written)
        if missing:
            raise ValueError(f"{len(missing)} expected documents are missing, e.g. {missing[:5]}. "
                             "No questions or relevance labels were silently removed.")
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
            "exporter": "wipro-enterpriserag-v1",
            "sampling": {"method": "blake2b-64-threshold-plus-all-gold",
                         "requested_sample_size": sample_size, "rate": rate,
                         "full_corpus": rate == 1},
            "source_documents": total, "exported_documents": len(written),
            "questions": len(questions), "gold_documents": len(gold),
            "unanswerable_questions": sum(q["unanswerable"] for q in questions),
            "questions_without_retrieval_labels": sum(not q["has_retrieval_labels"] for q in questions),
            "documents_by_source": dict(sorted(counts.items())),
            "source_files": {name: file_hash(snapshot / name) for name in (DOCUMENTS, QUESTIONS)},
            "output_files": {p.name: file_hash(p) for p in sorted(temp.iterdir())},
            "dependencies": {"pyarrow": version("pyarrow"), "huggingface-hub": version("huggingface-hub")},
        }
        (temp / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        if out.exists():
            raise FileExistsError(f"Output appeared while exporting: {out}")
        temp.rename(out)
        return manifest
    finally:
        if temp.exists():
            shutil.rmtree(temp)


def download_benchmark(out: Path, *, revision: str = "main", sample_size: int | None = None,
                       cache_dir: Path | None = None) -> dict:
    if out.exists():
        raise FileExistsError(f"Output already exists: {out}")
    if sample_size is not None and sample_size <= 0:
        raise ValueError("sample_size must be positive.")
    try:
        from huggingface_hub import HfApi, snapshot_download
        import pyarrow.parquet  # noqa: F401
    except ImportError as exc:
        raise ValueError("Install the downloader dependencies: uv sync --extra benchmark") from exc
    info = HfApi().dataset_info(DATASET, revision=revision)
    if not info.sha:
        raise ValueError("Hub did not resolve an immutable dataset revision.")
    path = snapshot_download(
        repo_id=DATASET, repo_type="dataset", revision=info.sha,
        allow_patterns=[DOCUMENTS, QUESTIONS, "README.md"],
        cache_dir=str(cache_dir) if cache_dir else None,
    )
    return export_snapshot(Path(path), out, revision=info.sha, sample_size=sample_size)
