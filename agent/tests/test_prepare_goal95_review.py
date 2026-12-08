import hashlib
import json

import pytest
from pypdf import PdfWriter

from evals.runners.prepare_goal95_review import prepare_review


def _inputs(tmp_path):
    sources = tmp_path / "sources"
    run = tmp_path / "run"
    sources.mkdir()
    run.mkdir()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with (sources / "slides.pdf").open("wb") as stream:
        writer.write(stream)
    source_hash = hashlib.sha256((sources / "slides.pdf").read_bytes()).hexdigest()
    manifest = {
        "_meta": {"source_sha256": {"slides.pdf": source_hash}},
        "slides.pdf": [{"name": "inside", "question": "Explain", "gold_pages": [1],
                        "required_facts": [{"id": "f1", "claim": "fact", "pages": [1]}]}],
    }
    artifact = {"frames": [{"narration": "甲；乙。"}], "knowledge_graph": {"sources": []}}
    (run / "inside-artifact.json").write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
    report = {"errors": [], "cases": [{"name": "inside"}],
              "verified_source_sha256": source_hash, "acceptance_project_deleted": True,
              "budget": {"reserved_upper_cny": 0.4, "limit_cny": 1.0,
                         "estimated_cny": 0.05, "provider_invoice_checked": False}}
    (run / "report.json").write_text(json.dumps(report), encoding="utf-8")
    return manifest, sources, {"slides.pdf": run}


def test_prepare_preserves_artifact_hash_and_leaves_verdicts_blank(tmp_path):
    manifest, sources, runs = _inputs(tmp_path)
    output = tmp_path / "review"
    receipt = prepare_review(manifest, sources, runs, output)
    review = json.loads((output / "review-template.json").read_text(encoding="utf-8"))
    row = review["cases"]["inside"]
    assert [item["text"] for item in row["ratings"][0]] == ["甲；", "乙。"]
    assert all(item["verdict"] is None for item in row["ratings"][0])
    assert row["artifact_sha256"] == receipt["artifacts"]["inside"]
    assert receipt["runs"]["slides.pdf"]["reserved_upper_cny"] == 0.4
    assert (output / "inside-artifact.json").read_bytes() == (
        runs["slides.pdf"] / "inside-artifact.json").read_bytes()
    with pytest.raises(FileExistsError, match="never overwrite"):
        prepare_review(manifest, sources, runs, output)


def test_prepare_rejects_source_mismatch_and_incomplete_run_without_output(tmp_path):
    manifest, sources, runs = _inputs(tmp_path)
    output = tmp_path / "review"
    report_path = runs["slides.pdf"] / "report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["verified_source_sha256"] = "0" * 64
    report_path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="Incomplete or unbound"):
        prepare_review(manifest, sources, runs, output)
    assert not output.exists()
    report["verified_source_sha256"] = manifest["_meta"]["source_sha256"]["slides.pdf"]
    report["cases"] = []
    report_path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="Incomplete or unbound"):
        prepare_review(manifest, sources, runs, output)
    assert not output.exists()
