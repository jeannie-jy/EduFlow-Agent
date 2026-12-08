import hashlib
from copy import deepcopy

from evals.graders.evidence_spans import PROTOCOL
from evals.runners.teaching_rag import preflight, score
from services.teaching_evidence import digest


def fixture():
    # Synthetic protocol fixtures, not independent materials or quality results.
    docs = {f"s{i}": {"sections": {"page:1": f"source {i} canonical teaching evidence"}} for i in range(5)}
    sources = [{"source_id": sid, "sha256": digest({"raw": sid}), "document_sha256": digest(doc),
                "prior_development_use": False, "model_processing_authorized": True,
                "collection_id": f"collection{i % 2}", "usage_basis": "test fixture"}
               for i, (sid, doc) in enumerate(docs.items())]
    cases = []
    for i in range(40):
        sid = f"s{i % 5}"
        case = {"case_id": f"c{i}", "source_ids": [sid], "topic": ["bubble_sort", "bfs", "dijkstra"][i % 3],
                "question": f"protocol fixture question {i}", "kind": "positive" if i < 30 else "boundary"}
        if i < 30:
            case["required_facts"] = [{"gold_fact_id": f"g{i}-{j}", "statement": f"distinct fixture statement {i}-{j}",
                "evidence_groups": [[{"source_id": sid, "locator": "page:1", "start": 0,
                                      "end": len(docs[sid]["sections"]["page:1"]),
                                      "quote": docs[sid]["sections"]["page:1"]}]]} for j in range(4)]
        else:
            case.update({"refusal_requirement": "explain missing evidence", "missing_evidence_reason": "fixture absent"})
        cases.append(case)
    manifest = {"schema_version": "teaching-rag-bench-v2", "recall_protocol": PROTOCOL,
                "sources": sources, "cases": cases, "development_source_sha256": [], "frozen_at": "2026-10-13",
                "baseline_revision": "a" * 40, "candidate_revision": "b" * 40, "model_config_sha256": digest({"model": "fixture"}),
                "annotation_review": {"reviewer_type": "self_source_review", "premises_checked": True, "identity_dedup_checked": True}}
    runs, reviews = {}, {}
    for case in cases:
        cid, sid = case["case_id"], case["source_ids"][0]
        text = docs[sid]["sections"]["page:1"]
        chunk = {"source_key": sid, "source_id": sid, "chunk_id": "chunk", "version": "v1", "locator": f"page:1;char:0-{len(text)}", "content": text}
        positive = case["kind"] == "positive"
        citation = {"source_id": sid, "chunk_id": "chunk", "version": "v1", "locator": chunk["locator"],
                    "quote": text, "start": 0, "end": len(text), "content_sha256": hashlib.sha256(text.encode()).hexdigest()}
        refs = [{"sentence": j + 1, "claim": fact["statement"], "evidence_refs": [citation]}
                for j, fact in enumerate(case.get("required_facts", []))]
        artifact = {"frames": [{"frame_id": "f", "state_snapshot": {} if positive else {"evidence_status": "no_evidence"},
                                 "sentence_citation_refs": refs}], "citation_audit": {"status": "structure_checked"},
                    "knowledge_graph": {"sources": [chunk] if positive else []}}
        bindings = [{"source_id": sid, "source_key": sid, "version": "v1", "document_sha256": digest(docs[sid])}]
        retrieval = {"trace": {"case_ranking_protocol": PROTOCOL, "case_ranked_chunks": [chunk], "candidate_chunks": [chunk],
                               "expanded_context": [chunk]}}
        runs[cid] = {"artifact": artifact, "retrieval": retrieval, "source_bindings": bindings, "revision": "b" * 40,
                     "manifest_sha256": digest(manifest), "model_config_sha256": manifest["model_config_sha256"]}
        reviews[cid] = {"artifact_sha256": digest(artifact), "retrieval_sha256": digest(retrieval), "bindings_sha256": digest(bindings),
            "reviewer_type": "self_source_review", "all_material_claims_reviewed": True, "uncited_material_claims": [],
            "teaching_artifact_usable": True, "boundary_supported": True,
            "facts": [{"frame_id": "f", "sentence": j + 1, "claim": fact["statement"],
                       "distinct_fact_id": fact["gold_fact_id"], "distinct_fact_statement": fact["statement"],
                       "evidence_refs_sha256": digest(refs[j]["evidence_refs"]), "label": "supported",
                       "covers_gold_fact_ids": [fact["gold_fact_id"]]} for j, fact in enumerate(case.get("required_facts", []))]}
    return manifest, docs, runs, reviews


def test_v2_requires_bound_documents_and_100_distinct_facts():
    manifest, docs, _, _ = fixture()
    assert preflight(manifest, docs)["passed"]
    assert not preflight(manifest)["passed"]
    for case in manifest["cases"][:30]:
        case["required_facts"] = case["required_facts"][:1]
    assert "at_least_100_distinct_source_reviewed_gold_facts_required" in preflight(manifest, docs)["issues"]


def test_collections_development_and_same_content_cannot_fake_independence():
    manifest, docs, _, _ = fixture()
    for source in manifest["sources"]:
        source["collection_id"] = "same"
    assert "at_least_two_identified_collections_required" in preflight(manifest, docs)["issues"]
    manifest["development_source_sha256"] = [manifest["sources"][0]["sha256"]]
    assert "sources_not_independent" in preflight(manifest, docs)["issues"]
    docs["s1"] = deepcopy(docs["s0"])
    assert "at_least_five_distinct_canonical_documents_required" in preflight(manifest, docs)["issues"]


def test_protocol_fixture_passes_rag_gates_but_cannot_release():
    manifest, docs, runs, reviews = fixture()
    result = score(manifest, runs, reviews, docs)
    assert result["rag_quality_passed"], result["issues"]
    assert result["metrics"]["distinct_fact_count"] == 120
    assert result["metrics"]["evidence_recall_at_5"] == 1
    assert not result["release_passed"]


def test_review_must_bind_retrieval_and_every_citation():
    manifest, docs, runs, reviews = fixture()
    reviews["c0"]["retrieval_sha256"] = "changed"
    result = score(manifest, runs, reviews, docs)
    assert "unbound_run_or_review:c0" in result["issues"]
    assert result["metrics"]["citation_support_rate"] is None
    assert result["metrics"]["evidence_recall_at_5"] is None
    manifest, docs, runs, reviews = fixture()
    reviews["c0"]["facts"][0]["evidence_refs_sha256"] = "changed"
    assert not score(manifest, runs, reviews, docs)["rag_quality_passed"]


def test_mixed_revisions_missing_cases_and_extra_claims_fail():
    manifest, docs, runs, reviews = fixture()
    runs["c0"]["revision"] = "a" * 40
    result = score(manifest, runs, reviews, docs)
    assert "one_code_revision_per_scored_run_required" in result["issues"]
    assert result["metrics"]["evidence_recall_at_5"] is None
    del runs["c1"]
    assert not score(manifest, runs, reviews, docs)["rag_quality_passed"]
    manifest, docs, runs, reviews = fixture()
    reviews["c0"]["uncited_material_claims"] = ["unsupported uncited assertion"]
    assert score(manifest, runs, reviews, docs)["metrics"]["citation_support_rate"] is None


def test_repeated_gold_and_duplicate_boundary_questions_are_rejected():
    manifest, docs, _, _ = fixture()
    manifest["cases"][30]["question"] = manifest["cases"][31]["question"]
    assert "ten_distinct_boundary_questions_required" in preflight(manifest, docs)["issues"]
    manifest["cases"][0]["required_facts"][0]["statement"] = manifest["cases"][1]["required_facts"][0]["statement"]
    assert any("inconsistent_distinct_gold_identity" in s for s in preflight(manifest, docs)["issues"])


def test_forged_review_and_structure_checked_cannot_validate_wrong_quote():
    manifest, docs, runs, reviews = fixture()
    ref = runs["c0"]["artifact"]["frames"][0]["sentence_citation_refs"][0]
    ref["evidence_refs"][0] = {**ref["evidence_refs"][0], "quote": "invented"}
    reviews["c0"]["artifact_sha256"] = digest(runs["c0"]["artifact"])
    reviews["c0"]["facts"][0]["evidence_refs_sha256"] = digest(ref["evidence_refs"])
    result = score(manifest, runs, reviews, docs)
    assert "invalid_fact_review:c0" in result["issues"]
    assert result["metrics"]["citation_support_rate"] is None
    assert not result["rag_quality_passed"]


def test_boundary_source_binding_cannot_bypass_canonical_digest_check():
    manifest, docs, runs, reviews = fixture()
    runs["c30"]["source_bindings"][0]["document_sha256"] = "changed"
    reviews["c30"]["bindings_sha256"] = digest(runs["c30"]["source_bindings"])
    assert "unbound_source_documents:c30" in score(manifest, runs, reviews, docs)["issues"]
