from evals.graders.retrieval_stages import diagnose
from services.retrieval_diagnostics import SearchResults, trace_chunk


def _data():
    return {"cases": [{"case_id": "case", "kind": "positive", "topic": "bfs", "task_role": "algorithm",
                       "required_facts": [{"gold_fact_id": "fact", "evidence_groups": [["page:1"], ["page:2", "page:3"]]}]}]}


def test_old_context_cannot_be_called_candidate_recall_and_requires_both_ranges():
    result = diagnose(_data(), {"case": {"retrieval": {"sources": [{"locator": "page:1"}]}}})
    assert result["candidate_locator_recall"] is None
    assert result["context_locator_recall"] == 0
    assert result["failures"][0]["stage"] == "unknown_retrieval_or_packing"
    assert not result["formal_acceptance_passed"]


def test_context_expansion_does_not_raise_ranked_top5():
    evidence = [{"locator": "page:1"}, {"locator": "page:3"}]
    trace = {"candidate_chunks": evidence, "ranked_chunks": [{"locator": "page:7"}] * 5 + evidence,
             "expanded_context": evidence}
    result = diagnose(_data(), {"case": {"retrieval": {"trace": trace}}})
    assert result["candidate_locator_recall"] == result["context_locator_recall"] == 1
    assert result["top5_locator_recall"] == 0
    assert result["failures"][0]["stage"] == "outside_top5"


def test_packing_loss_is_distinguished_from_candidate_loss():
    evidence = [{"locator": "page:1"}, {"locator": "page:3"}]
    trace = {"candidate_chunks": evidence, "ranked_chunks": evidence, "expanded_context": []}
    result = diagnose(_data(), {"case": {"retrieval": {"trace": trace}}})
    assert result["failures"][0]["stage"] == "context_packing"
    trace["candidate_chunks"] = []
    trace["ranked_chunks"] = []
    assert diagnose(_data(), {"case": {"retrieval": {"trace": trace}}})["failures"][0]["stage"] == "candidate_retrieval"


def test_successful_empty_semantic_channel_is_not_a_contributing_channel():
    result = SearchResults([], channels=["keyword", "semantic"], candidate_counts={"keyword": 2, "semantic": 0})
    assert result.diagnostics["contributing_channels"] == ["keyword"]
    assert result.diagnostics["successful_channels"] == ["keyword", "semantic"]
    assert result.diagnostics["returned_count"] == 0
    record = trace_chunk({"id": "c", "content": "body", "embedding": [1, 2], "api_key": "secret"})
    assert "embedding" not in record and "api_key" not in record


def test_per_goal_rankings_cannot_be_scored_as_the_first_five_global_context_chunks():
    evidence = [{"locator": "page:1"}, {"locator": "page:3"}]
    trace = {"ranking_unit": "per_goal_top5", "ranked_chunks": evidence, "expanded_context": evidence,
             "candidate_chunks": evidence, "goal_traces": []}
    result = diagnose(_data(), {"case": {"retrieval": {"trace": trace}}})
    assert result["top5_locator_recall"] is None and result["context_locator_recall"] == 1
    assert result["cases"][0]["ranking_basis"] == "per_goal_protocol_unscored"
    assert result["failures"][0]["stage"] == "ranking_protocol_unknown"
