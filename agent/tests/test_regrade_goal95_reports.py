import hashlib
import json

from evals.runners.regrade_goal95_reports import regrade


def test_regrade_uses_frame_references_not_knowledge_graph_catalog(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    source = {"chunk_id": "gold", "locator": "page:2"}
    other = {"chunk_id": "other", "locator": "page:1"}
    artifact = {
        "frames": [{"narration": "事实（《slides.pdf》第1页）。", "citation_refs": [other],
                    "state_snapshot": {}}],
        "knowledge_graph": {"sources": [source, other]},
        "citation_audit": {"status": "locator_checked_not_semantically_verified"},
    }
    data = json.dumps(artifact, ensure_ascii=False).encode("utf-8")
    (artifacts / "inside-artifact.json").write_bytes(data)
    report = {"errors": [], "verified_source_sha256": "a" * 64,
              "cases": [{"name": "inside", "passed": True, "retrieved": [source, other],
                         "retrieval_status": "ok"}]}
    (run / "report.json").write_text(json.dumps(report), encoding="utf-8")
    manifest = {"_meta": {"source_sha256": {"slides.pdf": "a" * 64}},
                "slides.pdf": [{"name": "inside", "gold_pages": [2]}]}
    receipt = {"runs": {"slides.pdf": {"directory": str(run)}},
               "artifacts": {"inside": hashlib.sha256(data).hexdigest()}}
    result = regrade(manifest, receipt, artifacts)
    assert result["original_positive_passed"] == 1
    assert result["corrected_positive_passed"] == 0
    assert result["changes"][0]["name"] == "inside"
