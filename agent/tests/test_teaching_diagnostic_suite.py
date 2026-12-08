import hashlib
import json

import pytest

from scripts import run_teaching_diagnostic_suite as runner


def make_suite(tmp_path, monkeypatch):
    (tmp_path / "exposure-audit.json").write_text(json.dumps({"exact": {"matches": [], "errors": [], "scanned": 20}}))
    audit = hashlib.sha256((tmp_path / "exposure-audit.json").read_bytes()).hexdigest()
    sources, cases, documents = [], [], {}
    for i, (target, name) in enumerate([("java_queue", "Queue.java"), ("java_single_edge", "Edge.java"),
                                         ("go_entrypoints", "search.go")]):
        sid = f"source_{i}"
        sources.append({"source_id": sid, "filename": name, "sha256": str(i) * 64, "prior_development_use": False,
                        "model_processing_authorized": True, "usage_basis": "synthetic fixture"})
        documents[sid] = {"sections": {"section:1": "return nil"}}
        cases.append({"case_id": f"case_{i}", "question": f"Question {i}", "kind": "positive",
                      "source_ids": [sid], "diagnostic_target": target,
                      "required_facts": [{"gold_fact_id": f"f_{i}", "statement": "Returns nil",
                                          "evidence_groups": [[{"source_id": sid, "locator": "section:1",
                                                                "start": 0, "end": 10, "quote": "return nil"}]]}]})
    monkeypatch.setattr(runner, "load_bundle", lambda *_: (documents, {}))
    return {"schema_version": runner.SCHEMA, "recall_protocol": runner.PROTOCOL, "candidate_revision": "a" * 40,
            "model_config_sha256": "b" * 64, "local_reranker": runner.RERANKER, "use_in_formal_cohort": False,
            "evaluation_profile": {"modules": ["frames"], "generation": "production_defaults", "network": False},
            "sources": sources, "cases": cases, "development_source_sha256": [], "exposure_audit_sha256": audit}


def test_validates_three_distinct_independent_diagnostic_cases(tmp_path, monkeypatch):
    suite = make_suite(tmp_path, monkeypatch)
    assert runner.validate_suite(suite, tmp_path, "a" * 40)["required_facts"] == 3
    suite["development_source_sha256"] = [suite["sources"][0]["sha256"]]
    with pytest.raises(ValueError, match="diagnostic_sources_not_independent"):
        runner.validate_suite(suite, tmp_path, "a" * 40)


def test_rejects_changed_audit_and_out_of_scope_gold(tmp_path, monkeypatch):
    suite = make_suite(tmp_path, monkeypatch)
    suite["cases"][0]["required_facts"][0]["evidence_groups"][0][0]["source_id"] = "source_1"
    with pytest.raises(ValueError, match="gold_range_not_exact"):
        runner.validate_suite(suite, tmp_path, "a" * 40)
    (tmp_path / "exposure-audit.json").write_text("{}")
    with pytest.raises(ValueError, match="unfrozen_diagnostic_workflow"):
        runner.validate_suite(suite, tmp_path, "a" * 40)
