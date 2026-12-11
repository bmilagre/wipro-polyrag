"""Retrieval's runtime exception must never weaken import or other fields."""
from contextlib import nullcontext
from copy import deepcopy
from unittest.mock import Mock

import pytest

from wipro.config import Config, digest
from wipro.corpus import Document
from wipro.store import Store


@pytest.fixture
def manifest(tmp_path):
    tokenizer = tmp_path / "tokenizer.json"
    tokenizer.write_text("{}", encoding='utf-8', newline='')
    config = Config("http://localhost", "embeddinggemma", "pinned", str(tokenizer),
                    2048, True, "document: ", "query: ")
    return {**config.manifest(), "ollama_version": "old", "dimension": 3,
            "document_probe_tokens": 12, "query_probe_tokens": 10,
            "pipeline_version": "v1.0"}


@pytest.fixture
def store(manifest):
    store = Store.__new__(Store)
    store.conn = Mock()
    store.conn.execute.return_value.fetchone.return_value = {
        "config_id": digest(manifest), "manifest": deepcopy(manifest),
        "corpus_ready": True, "corpus_sha256": "corpus",
    }
    store.conn.execute.return_value.fetchall.return_value = [{"chunk_id": "hit"}]
    store.conn.transaction.side_effect = nullcontext
    return store


def test_search_allows_only_runtime_change_without_mutation(store, manifest, caplog):
    current = {**manifest, "ollama_version": "new"}
    before = deepcopy(store.conn.execute.return_value.fetchone.return_value)
    assert store.search([1, 0, 0], current) == [{"chunk_id": "hit"}]
    assert "ollama_version" in caplog.text
    assert "database='old', current='new'" in caplog.text
    assert store.conn.execute.return_value.fetchone.return_value == before
    assert current == {**manifest, "ollama_version": "new"}
    assert all(call.args[0].lstrip().startswith(("SELECT", "SET LOCAL"))
               for call in store.conn.execute.call_args_list)


def test_identical_manifest_has_no_warning(store, manifest, caplog):
    store.search([1, 0, 0], manifest)
    assert not caplog.records


STRICT_FIELDS = [
    "model", "model_digest", "model_token_limit", "add_special_tokens",
    "document_prefix", "query_prefix", "tokenizer_sha256", "tokenizers_version",
    "dimension", "document_probe_tokens", "query_probe_tokens", "pipeline_version",
    "chunking.algorithm", "chunking.size", "chunking.overlap", "chunking.tokenizer",
    "chunking.tiktoken",
]


@pytest.mark.parametrize("field", STRICT_FIELDS)
@pytest.mark.parametrize("change", ["replace", "remove"])
@pytest.mark.parametrize("runtime_changed", [False, True])
def test_other_fields_remain_strict(store, manifest, field, change, runtime_changed, caplog):
    current = deepcopy(manifest)
    if runtime_changed:
        current["ollama_version"] = "new"
    target = current
    parts = field.split(".")
    if len(parts) == 2:
        target = current[parts[0]]
    if change == "remove":
        del target[parts[-1]]
    else:
        target[parts[-1]] = "different"
    with pytest.raises(ValueError, match="configuration differs"):
        store.search([1, 0, 0], current)
    assert not caplog.records


@pytest.mark.parametrize("case", ["missing_current", "missing_stored", "extra",
                                  "missing_row", "corrupt_config_id", "type_change"])
def test_incomplete_or_inconsistent_manifests_are_rejected(store, manifest, case):
    current = {**manifest, "ollama_version": "new"}
    row = store.conn.execute.return_value.fetchone.return_value
    if case == "missing_current":
        del current["ollama_version"]
    elif case == "missing_stored":
        del row["manifest"]["ollama_version"]
        row["config_id"] = digest(row["manifest"])
    elif case == "extra":
        current["unknown_field"] = "value"
    elif case == "missing_row":
        store.conn.execute.return_value.fetchone.return_value = None
    elif case == "corrupt_config_id":
        row["config_id"] = "invalid"
    else:
        current["add_special_tokens"] = 1  # Python equality would treat this as True.
    with pytest.raises(ValueError, match="configuration differs"):
        store.search([1, 0, 0], current)


@pytest.mark.parametrize("operation", ["verify", "begin_corpus", "ingest", "ingest_many"])
def test_import_and_default_verification_remain_strict(store, manifest, operation, caplog):
    current = {**manifest, "ollama_version": "new"}
    embedder = Mock()
    with pytest.raises(ValueError, match="[Cc]onfiguration"):
        if operation == "verify":
            store.verify(current)
        elif operation == "begin_corpus":
            store.begin_corpus(current, "corpus")
        elif operation == "ingest":
            store.ingest(Document("id", "text"), current, embedder)
        else:
            list(store.ingest_many([Document("id", "text")], current, embedder))
    assert not embedder.mock_calls
    assert not caplog.records
    assert all(call.args[0].startswith("SELECT") for call in store.conn.execute.call_args_list)


def test_runtime_exception_keeps_corpus_and_vector_guards(store, manifest):
    current = {**manifest, "ollama_version": "new"}
    with pytest.raises(ValueError, match="dimension"):
        store.search([1, 0], current)
    store.conn.execute.return_value.fetchone.return_value["corpus_ready"] = False
    with pytest.raises(ValueError, match="incomplete"):
        store.search([1, 0, 0], current)
