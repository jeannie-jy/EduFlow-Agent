from copy import deepcopy

from evals.runners.teaching_rag import preflight, score
from services.teaching_evidence import digest


def manifest():
    sources = [{"source_id": f"s{i}", "sha256": f"{i:064x}", "prior_development_use": False,
                "model_processing_authorized": True} for i in range(5)]
    cases = [{"case_id": f"p{i}", "source_id": f"s{i % 5}", "topic": ["bubble_sort", "bfs", "dijkstra"][i % 3],
              "kind": "positive", "question": "解释算法", "required_facts": [
                  {"gold_fact_id": "definition", "statement": "定义", "evidence_groups": [["page:1", "page:2"]]}]}
             for i in range(30)]
    cases.extend({"case_id": f"n{i}", "source_id": f"s{i % 5}", "topic": "bfs", "kind": "boundary",
                  "question": "资料未收录内容"} for i in range(10))
    return {"schema_version": "teaching-rag-bench-v1", "sources": sources, "cases": cases,
            "frozen_at": "2026-10-12", "baseline_revision": "baseline", "development_source_sha256": []}


def test_development_source_cannot_become_independent():
    data = manifest()
    assert preflight(data)["passed"]
    data["development_source_sha256"] = [data["sources"][0]["sha256"]]
    assert "sources_not_independent" in preflight(data)["issues"]


def test_missing_outputs_never_pass_even_with_valid_manifest():
    result = score(manifest(), {}, {})
    assert not result["rag_quality_passed"]
    assert not result["release_passed"]
    assert result["metrics"]["distinct_fact_count"] == 0


def test_repeated_fact_in_thirty_tasks_is_one_fact_and_equivalent_pages_count():
    data = manifest()
    runs, reviews = {}, {}
    for case in data["cases"]:
        positive = case["kind"] == "positive"
        frame = {"frame_id": "f1", "state_snapshot": {} if positive else {"evidence_status": "no_evidence"}}
        if positive:
            frame["sentence_citation_refs"] = [{"sentence": 1, "claim": "固定定义"}]
        artifact = {"frames": [frame], "knowledge_graph": {"sources": []},
                    "citation_audit": {"status": "structure_checked"}}
        sha = data["sources"][int(case["source_id"][1:])]["sha256"]
        runs[case["case_id"]] = {"artifact": artifact, "source_sha256": sha,
                                 "manifest_sha256": digest(data),
                                 "retrieval": {"sources": [{"locator": "page:2;char:0-50"}]}}
        reviews[case["case_id"]] = {"artifact_sha256": digest(artifact), "source_sha256": sha,
            "reviewer_type": "self_source_review", "boundary_supported": True, "teaching_artifact_usable": True,
            "facts": [{"frame_id": "f1", "sentence": 1, "claim": "固定定义", "distinct_fact_id": "same-definition",
                       "label": "supported", "covers_gold_fact_ids": ["definition"]}] if positive else []}
    result = score(data, runs, reviews)
    assert result["metrics"]["locator_hit_proxy_at_5"] == 1
    assert result["metrics"]["evidence_recall_at_5"] is None
    assert result["metrics"]["distinct_fact_count"] == 1
    assert not result["gates"]["citation_support"]
    # Conflicting reviews of repetitions use the conservative result.
    changed = deepcopy(reviews)
    changed["p0"]["facts"][0]["label"] = "unsupported"
    assert score(data, runs, changed)["metrics"]["citation_support_rate"] == 0


def test_unknown_case_and_changed_output_are_rejected():
    data = manifest()
    artifact = {"frames": []}
    runs = {"p0": {"artifact": artifact, "source_sha256": data["sources"][0]["sha256"], "manifest_sha256": digest(data)}}
    reviews = {"p0": {"artifact_sha256": "wrong", "source_sha256": data["sources"][0]["sha256"]}}
    result = score(data, runs, reviews)
    assert "unbound_evidence:p0" in result["issues"]
    assert not result["rag_quality_passed"]


def test_recall_counts_facts_and_requires_all_cross_page_groups():
    data = manifest()
    data["cases"] = [data["cases"][0], deepcopy(data["cases"][1])]
    data["cases"][0]["required_facts"] = [{"gold_fact_id": "a", "statement": "a", "evidence_groups": [["page:1"]]}]
    data["cases"][1]["required_facts"] = [
        {"gold_fact_id": "b", "statement": "b", "evidence_groups": [["page:1"], ["page:2"]]},
        {"gold_fact_id": "c", "statement": "c", "evidence_groups": [["page:3"]]},
        {"gold_fact_id": "d", "statement": "d", "evidence_groups": [["page:4"]]}]
    artifact = {"frames": []}
    runs, reviews = {}, {}
    for case in data["cases"]:
        sha = next(source["sha256"] for source in data["sources"] if source["source_id"] == case["source_id"])
        runs[case["case_id"]] = {"artifact": artifact, "source_sha256": sha,
                                "manifest_sha256": digest(data), "retrieval": {"sources": [{"locator": "page:1"}]}}
        reviews[case["case_id"]] = {"artifact_sha256": digest(artifact), "source_sha256": sha,
                                  "reviewer_type": "self_source_review", "facts": [], "teaching_artifact_usable": None}
    result = score(data, runs, reviews)
    assert result["metrics"]["locator_hit_proxy_at_5"] == .25
    assert result["metrics"]["complete_delivery_rate"] is None
    assert not result["gates"]["evidence_recall"]


def test_per_goal_protocol_cannot_report_global_context_as_evidence_recall():
    data = manifest()
    data["cases"] = data["cases"][:1]
    case = data["cases"][0]
    artifact = {"frames": []}
    source_sha = data["sources"][0]["sha256"]
    runs = {case["case_id"]: {"artifact": artifact, "source_sha256": source_sha, "manifest_sha256": digest(data),
        "retrieval": {"sources": [{"locator": "page:1"}], "trace": {"ranking_unit": "per_goal_top5",
                      "ranked_chunks": [{"locator": "page:1"}]}}}}
    reviews = {case["case_id"]: {"artifact_sha256": digest(artifact), "source_sha256": source_sha,
        "reviewer_type": "self_source_review", "facts": [], "teaching_artifact_usable": False}}
    result = score(data, runs, reviews)
    assert result["metrics"]["evidence_recall_at_5"] is None
    assert result["metrics"]["locator_hit_proxy_at_5"] is None
    assert not result["gates"]["evidence_recall"]
