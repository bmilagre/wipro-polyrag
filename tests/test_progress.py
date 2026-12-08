import io
import json
from types import SimpleNamespace

import pytest

from wipro.progress import IngestProgress


def test_progress_counts_committed_and_unchanged_documents_separately():
    stream=io.StringIO()
    progress=IngestProgress(stream=stream)
    progress.start(3)
    progress.status("Embedding Batch 1/2")
    assert progress.bar.n == 0
    progress.advance("inserted")
    progress.advance("unchanged")
    assert progress.bar.n == 2
    assert progress.counts == {"inserted":1,"unchanged":1}
    progress.close()
    assert "2/3" in stream.getvalue()
    assert "neu=1" in stream.getvalue()
    assert "vorhanden=1" in stream.getvalue()


def test_no_progress_suppresses_all_human_output():
    stream=io.StringIO()
    progress=IngestProgress(enabled=False,stream=stream)
    progress.message("Starting")
    assert progress.validation(iter([1,2])) == 2
    progress.start(2)
    progress.status("Embedding Batch 1/1")
    progress.advance("inserted")
    progress.advance("unchanged")
    progress.close()
    assert stream.getvalue() == ""


@pytest.mark.parametrize("fail,no_progress", [(False,False),(False,True),(True,False)])
def test_ingest_progress_keeps_stdout_json_and_never_claims_failed_import_ready(
    tmp_path,monkeypatch,capsys,fail,no_progress
):
    from wipro.cli import main
    corpus=tmp_path / "corpus.jsonl"
    corpus.write_text('{"doc_id":"first","text":"Original"}\n'
                      '{"doc_id":"second","text":"Other"}\n', encoding='utf-8', newline='')
    calls=[]
    config=SimpleNamespace(manifest=lambda: {})
    monkeypatch.setattr("wipro.cli.Config.load",lambda path: config)
    class Embedder:
        def __init__(self,cfg): pass
        def preflight(self): return {"dimension":3}
        def close(self): calls.append("embedder closed")
    class Store:
        def __init__(self,dsn): pass
        def begin_corpus(self,manifest,corpus_hash,extend=False): calls.append("begin")
        def ingest(self,doc,manifest,embedder,*,batch_size,progress):
            progress("Embedding Batch 1/1")
            if fail:
                raise ValueError("batch failed")
            return "inserted" if doc.doc_id=="first" else "unchanged"
        def ingest_many(self,docs,manifest,embedder,*,batch_size,document_batch_size,progress,stats):
            for doc in docs:
                yield self.ingest(doc,manifest,embedder,batch_size=batch_size,progress=progress)
        def finish_corpus(self): calls.append("ready")
        def close(self): calls.append("store closed")
    monkeypatch.setattr("wipro.cli.OllamaEmbedder",Embedder)
    monkeypatch.setattr("wipro.cli.Store",Store)
    monkeypatch.setenv("DATABASE_URL","unused-test-dsn")
    args=["wipro","ingest",str(corpus)]
    if no_progress: args.append("--no-progress")
    monkeypatch.setattr("sys.argv",args)
    if fail:
        with pytest.raises(ValueError,match="batch failed"):
            main()
    else:
        main()
    captured=capsys.readouterr()
    assert "embedder closed" in calls and "store closed" in calls
    if fail:
        assert "ready" not in calls
        assert captured.out == ""
        assert "Import abgeschlossen" not in captured.err
    else:
        data=json.loads(captured.out)
        assert data["ready"] is True
        assert data["inserted"] == data["unchanged"] == 1
        assert "ready" in calls
        if no_progress:
            assert captured.err == ""
        else:
            assert "Modell" in captured.err
            assert "Pruefsumme" in captured.err or "Prüfsumme" in captured.err
            assert "Import abgeschlossen" in captured.err
