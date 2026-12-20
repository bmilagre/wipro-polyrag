import json
from pathlib import Path
from types import SimpleNamespace
import tomllib

import pytest

from wipro import cli
from wipro.config import digest


@pytest.fixture
def offline(monkeypatch):
    """Config and Ollama replaced by fakes; returns the call log."""
    calls = []
    manifest = {"model": "embeddinggemma"}
    monkeypatch.setattr(cli.Config, "load", lambda path: SimpleNamespace(manifest=lambda: dict(manifest)))

    class Embedder:
        def __init__(self, cfg): pass
        def preflight(self): return {"dimension": 3}
        def close(self): calls.append("embedder closed")

    monkeypatch.setattr(cli, "OllamaEmbedder", Embedder)
    monkeypatch.setattr(cli, "Store", lambda dsn: pytest.fail("No database expected"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return calls


def test_preflight_emits_manifest_without_database(offline, capsys):
    cli.main(["preflight"])
    data = json.loads(capsys.readouterr().out)
    manifest = {"model": "embeddinggemma", "dimension": 3, "pipeline_version": "v1.0"}
    assert data == {"config_id": digest(manifest), "manifest": manifest}
    assert offline == ["embedder closed"]


def test_early_failure_is_not_masked_by_cleanup(offline):
    # Before the fix, the finally block raised UnboundLocalError for `service`.
    with pytest.raises(ValueError, match="Set DATABASE_URL"):
        cli.main(["init-db"])
    assert offline == ["embedder closed"]


def test_console_entry_reports_failure_and_exits_with_1(offline, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.run(["init-db"])
    assert exc.value.code == 1
    assert capsys.readouterr().err.startswith("WIPRO stopped: Set DATABASE_URL")


def test_console_script_uses_error_handling_entry_point():
    pyproject = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["scripts"]["wipro"] == "wipro.cli:run"


@pytest.mark.parametrize("argv,message", [
    (["evaluate", "q.jsonl", "--variant", "v1", "--type-family"], "only apply to --variant v3"),
    (["search", "Q?", "--variant", "v2", "--no-graph", "--fill-graph-only"], "only apply to --variant v3"),
    (["evaluate", "q.jsonl", "--variant", "v3", "--version-context"], "use it with --answer"),
    (["evaluate", "q.jsonl", "--variant", "v3", "--answer", "--version-context", "--no-graph"], "--no-graph"),
    (["search", "Q?", "--as-of", "2026-02-30"], "valid YYYY-MM-DD"),
    (["search", "Q?", "--as-of", "7 May 2026"], "valid YYYY-MM-DD"),
])
def test_ineffective_v3_flags_and_invalid_reference_dates_are_refused(offline, capsys, argv, message):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2 and message in capsys.readouterr().err
    assert offline == []                                     # refused before Ollama or the database


def test_reference_date_check_matches_the_api():
    assert cli.check_as_of(None) is None and cli.check_as_of("2026-05-07") == "2026-05-07"
    for bad in ("2026-13-01", "2026-5-7", 20260507, ""):
        with pytest.raises(ValueError, match="q1: as_of"):
            cli.check_as_of(bad, "q1: as_of")
