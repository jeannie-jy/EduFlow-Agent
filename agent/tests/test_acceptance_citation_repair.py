"""Replay preflight never grants consent or becomes full acceptance."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from scripts.acceptance_citation_repair import (
    bind_replay,
    replay_state,
    require_replay_authorization,
    response_evidence,
    run,
)


@pytest.mark.parametrize("execute,budget", [(False, .1), (True, 0), (True, 1.01),
                                            (True, float('nan')), (True, float('inf'))])
def test_replay_rejects_missing_consent_or_invalid_budget(execute, budget):
    with pytest.raises(ValueError, match="Explicit"):
        require_replay_authorization(SimpleNamespace(
            execute=execute, budget_cny=budget,
            pricing_checked=datetime.now(UTC).date().isoformat()))


def test_replay_rejects_stale_prices():
    with pytest.raises(ValueError, match="pricing"):
        require_replay_authorization(SimpleNamespace(
            execute=True, budget_cny=.25,
            pricing_checked=(datetime.now(UTC).date() - timedelta(days=1)).isoformat()))
    require_replay_authorization(SimpleNamespace(
        execute=True, budget_cny=.25, pricing_checked=datetime.now(UTC).date().isoformat()))


@pytest.mark.asyncio
async def test_imported_run_checks_authorization_before_any_other_arguments():
    # No paths, material ID, or provider settings supplied: preflight must
    # reject before touching them, not merely be a CLI-only guard.
    with pytest.raises(ValueError, match="Explicit"):
        await run(SimpleNamespace(execute=False, budget_cny=.25))


def test_replay_preserves_ten_source_order_and_original_question():
    chunks = [{"locator": f"page:{n};char:0-20", "content": f"Exact evidence {n}"}
              for n in range(1, 14)]
    sources = [{**chunk, "chunk_id": f"c{n}", "scope": "teacher", "source_key": "teacher-m",
                "version": "candidate-" + "a" * 32} for n, chunk in enumerate(chunks)]
    row = {"name": "case", "question": "Which fixed component grows?", "retrieved": sources[:10]}
    gold = [{"name": "case", "question": row["question"]}]
    bound = bind_replay({"cases": [row]}, "case", gold, chunks, "teacher-m", "a" * 64)
    state = replay_state(bound)
    assert state["user_input"] == row["question"]
    assert state["retrieval"]["sources"] == sources[:10]
    assert state["constraints"]["knowledge_scope"] == "selected_materials"
    with pytest.raises(ValueError, match="evidence"):
        bind_replay({"cases": [{**row, "retrieved": sources}]}, "case", gold, chunks,
                    "teacher-m", "a" * 64)


def test_response_capture_binds_selector_catalog_without_dumping_credentials():
    import hashlib
    import json

    prompt = '{"evidence_scope":"nonce","frames":[]}'
    content = '{"evidence_scope":"nonce","frames":[]}'
    response = SimpleNamespace(api_key="SECRET", headers={"token": "SECRET"}, choices=[
        SimpleNamespace(message=SimpleNamespace(content=content, reasoning_content="HIDDEN"))])
    record = response_evidence({"api_key": "SECRET", "messages": [
        {"role": "system", "content": "not retained"}, {"role": "user", "content": prompt}]}, response)
    assert record["user_messages"][0]["text"] == prompt
    assert record["visible_response"]["sha256"] == hashlib.sha256(content.encode()).hexdigest()
    assert not record["visible_response"]["truncated"]
    assert all(word not in json.dumps(record) for word in ["SECRET", "HIDDEN", "not retained"])


def test_response_capture_marks_truncation_and_missing_content():
    response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="中" * 20001))])
    record = response_evidence({"messages": [{"role": "user", "content": "x" * 100001}]}, response)
    assert record["user_messages"][0]["truncated"]
    assert len(record["user_messages"][0]["text"]) == 100000
    assert record["visible_response"]["truncated"]
    assert record["visible_response"]["chars"] == 20001
    assert len(record["visible_response"]["text"]) == 20000
    assert response_evidence({}, SimpleNamespace(choices=[]))["visible_response"] == {"available": False}
