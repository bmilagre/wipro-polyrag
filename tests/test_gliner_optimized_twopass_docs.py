"""Docs-only checks for optimized-twopass Redwood/CUAD stage-A manifests."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
REDWOOD = DOCS / "manifeste" / "gliner-optimized-twopass-redwood-test-stage-a.json"
CUAD = DOCS / "manifeste" / "gliner-optimized-twopass-cuad-test-stage-a.json"
VM_DOC = DOCS / "extraktion-gliner-optimized-twopass-vm.md"
GLINER_DOC = DOCS / "extraktion-gliner.md"
EVAL_DOC = DOCS / "evaluation.md"


def test_cuad_manifest_exact_stage_a_arithmetic():
    data = json.loads(CUAD.read_text(encoding='utf-8'))
    assert data["completed_at"] == "2026-11-14T12:04:22Z"
    assert data["executed_commit_immutable"].startswith("ea6a4134c10c")
    assert data["status"] == {"phase": "done", "exit_code": 0, "score_exit_code": 0}
    assert data["runs"]["gliner_optimized_twopass"]["missing_predictions"] == 0
    assert data["runs"]["gliner_optimized_twopass"]["documents"] == 50
    assert data["runs"]["gliner_optimized_twopass"]["macro_f1"] is None

    orig = data["runs"]["gliner_original"]["fields"]
    opt = data["runs"]["gliner_optimized_twopass"]["fields"]
    slm = data["runs"]["slm_reference"]["fields"]

    assert orig["effective_date"]["f1"] == 0.10992907801418439
    assert opt["effective_date"]["f1"] == 0.1341991341991342
    assert slm["effective_date"]["f1"] == 0.2327272727272727
    assert orig["expiration_date"]["f1"] == 0.14184397163120566
    assert opt["expiration_date"]["f1"] == 0.1644398766700925
    assert slm["expiration_date"]["f1"] == 0.28947368421052627
    assert orig["organization_name"]["f1"] == 0.02565095547705804
    assert opt["organization_name"]["f1"] == 0.02508322825041453
    assert slm["organization_name"]["f1"] == 0.129069798766197
    assert orig["organization_name:names"]["f1"] == 0.26761453042246464
    assert opt["organization_name:names"]["f1"] == 0.2804532577903682
    assert slm["organization_name:names"]["f1"] == 0.5295369786965926

    assert (
        orig["effective_date"]["false_predictions"]
        - opt["effective_date"]["false_predictions"]
        == 102
    )
    assert (
        orig["expiration_date"]["false_predictions"]
        - opt["expiration_date"]["false_predictions"]
        == 31
    )
    assert orig["effective_date"]["pred_hits"] == opt["effective_date"]["pred_hits"] == 31
    assert orig["expiration_date"]["pred_hits"] == opt["expiration_date"]["pred_hits"] == 16

    unscored = data["runs"]["gliner_optimized_twopass"]["unscored_fields"]
    assert set(unscored) == {
        "customer_name",
        "document_identifier",
        "document_type",
        "document_version",
        "product_name",
        "supersedes_reference",
    }
    assert all(v["f1"] is None for v in unscored.values())


def test_redwood_manifest_macro_and_provenance_aligned():
    redwood = json.loads(REDWOOD.read_text(encoding='utf-8'))
    cuad = json.loads(CUAD.read_text(encoding='utf-8'))
    assert redwood["executed_commit_immutable"] == cuad["executed_commit_immutable"]
    assert redwood["vm_run_dir"] == cuad["vm_run_dir"]
    assert redwood["checkpoint_revision"] == cuad["checkpoint_revision"]
    assert redwood["runs"]["gliner_original"]["macro_f1"] == 0.422916
    assert redwood["runs"]["gliner_optimized_twopass"]["macro_f1"] == 0.514936
    assert redwood["runs"]["slm_reference"]["macro_f1"] == 0.630977


def test_docs_link_manifests_and_mark_cuad_complete():
    vm = VM_DOC.read_text(encoding='utf-8')
    assert "manifeste/gliner-optimized-twopass-cuad-test-stage-a.json" in vm
    assert "manifeste/gliner-optimized-twopass-redwood-test-stage-a.json" in vm
    assert "2026-11-14T12:04:22Z" in vm
    assert "Kein gemischtes Macro" in vm or "kein gemischtes Macro" in vm
    assert re.search(r"0\.422916.*0\.514936.*0\.630977", vm, re.S)

    gliner = GLINER_DOC.read_text(encoding='utf-8')
    assert "Redwood + CUAD abgeschlossen" in gliner
    assert "gliner-optimized-twopass-cuad-test-stage-a.json" in gliner

    evaluation = EVAL_DOC.read_text(encoding='utf-8')
    assert "gliner-optimized-twopass-cuad-test-stage-a.json" in evaluation
    assert "es wurde noch kein CUAD-Test ausgeführt" not in evaluation
