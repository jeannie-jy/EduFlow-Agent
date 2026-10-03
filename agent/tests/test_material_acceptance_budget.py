from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from scripts.acceptance_material_rag import (
    AcceptanceBudgetError,
    ReservedBudget,
    grade_case,
    verify_material_source_digest,
)


def test_page_hit_is_not_a_pass_when_citation_gate_rejects_all_frames():
    source = {"source_id": "heap", "chunk_id": "page-13", "locator": "page:13"}
    artifact = {"frames": [{"state_snapshot": {"evidence_status": "citation_unverified"}}],
                "citation_audit": {"status": "unverified"}}
    grade = grade_case({"page:13"}, [source], [source], artifact, "ok")
    assert grade["retrieval_passed"] is True
    assert grade["delivered_passed"] is False
    assert grade["boundary_only"] is True


def test_unmentioned_knowledge_graph_source_is_not_a_delivered_citation():
    source = {"source_id": "teacher-1", "chunk_id": "page-13", "locator": "page:13"}
    other = {"source_id": "teacher-1", "chunk_id": "page-10", "locator": "page:10"}
    artifact = {"frames": [{"narration": "正确的别页事实（《资料》第10页）。",
                            "citation_refs": [other], "state_snapshot": {}}],
                "knowledge_graph": {"sources": [source, other]},
                "citation_audit": {"status": "locator_checked_not_semantically_verified"}}
    grade = grade_case({"page:13"}, [source, other], artifact["frames"][0]["citation_refs"],
                       artifact, "ok")
    assert grade["retrieval_passed"] is True
    assert grade["delivered_passed"] is False


def test_outside_question_passes_only_when_boundary_is_shown():
    boundary = {"frames": [{"state_snapshot": {"evidence_status": "no_evidence"}}]}
    assert grade_case(set(), [], [], boundary, "no_evidence")["delivered_passed"] is True
    assert grade_case(set(), [], [], {"frames": [{"narration": "unsupported fact"}]},
                      "no_evidence")["delivered_passed"] is False


@pytest.mark.asyncio
async def test_budget_rejects_request_before_provider_and_does_not_refund_failed_io(tmp_path):
    budget = ReservedBudget(tmp_path / "ledger.json", 0.001)
    call = AsyncMock()
    with pytest.raises(AcceptanceBudgetError):
        await budget.call("generation", call, {"messages": [], "max_tokens": 8192})
    call.assert_not_awaited()
    budget.limit = 1
    call.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        await budget.call("generation", call, {"messages": [], "max_tokens": 32})
    assert budget.reserved > 0
    assert budget.requests[0]["status"] == "failed"
    with pytest.raises(AcceptanceBudgetError):
        ReservedBudget(tmp_path / "ledger.json", 5)


@pytest.mark.asyncio
async def test_output_cap_is_bounded_and_ledger_has_no_prompt_or_key(tmp_path):
    budget = ReservedBudget(tmp_path / "ledger.json", 5)
    call = AsyncMock(return_value=SimpleNamespace(usage=SimpleNamespace(prompt_tokens=5, completion_tokens=3)))
    await budget.call("generation", call, {"messages": [{"content": "private material"}], "max_tokens": 32768})
    assert call.call_args.kwargs["max_tokens"] == 8192
    assert call.call_args.kwargs["extra_body"]["thinking"]["type"] == "disabled"
    assert "private material" not in budget.path.read_text()


@pytest.mark.asyncio
async def test_holdout_material_is_bound_to_exact_reviewed_pdf_bytes():
    import hashlib

    class Store:
        async def get_file(self, key, destination):
            assert key == "materials/one/source.pdf"
            destination.write_bytes(b"frozen PDF bytes")

    digest = hashlib.sha256(b"frozen PDF bytes").hexdigest()
    await verify_material_source_digest("materials/one/source.pdf", digest, Store())
    with pytest.raises(RuntimeError, match="differs"):
        await verify_material_source_digest("materials/one/source.pdf", "0" * 64, Store())
    with pytest.raises(RuntimeError, match="required"):
        await verify_material_source_digest(None, digest, Store())
