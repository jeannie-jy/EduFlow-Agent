"""Replay schema-invalid scope responses inside the existing retry ceiling."""

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from agents.llm_client import call_llm_structured
from services.model_budget import ModelBudgetExceeded
from services.task_scope_review import apply_scope_review, scope_review_schema


def fixture():
    p = Path(__file__).parents[1] / "evals/datasets/evidence_scope_contract_20261110/regression.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    valid = deepcopy(d["invalid_response"])
    for row in valid["components"]:
        row.pop("necessity_note")
    return d, valid


def reply(value):
    return SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(
        content=json.dumps(value), tool_calls=None))], usage=None)


@pytest.mark.asyncio
async def test_recorded_invalid_contract_recovers_once_without_ignoring_extra_fields(mock_llm_client):
    d, valid = fixture()
    def validate(value):
        return apply_scope_review(d["teacher_request"], d["plan"], value, require_relations=True)
    with pytest.raises(ValueError):
        validate(d["invalid_response"])
    mock_llm_client.chat.completions.create.side_effect = [reply(d["invalid_response"]), reply(valid)]
    with patch("agents.llm_client._log_usage") as usage, patch("services.telemetry.record_gateway_retry") as retry:
        actual = await call_llm_structured("scope", "recorded", output_schema=scope_review_schema(),
                                           validate_result=validate, max_tokens=4096)
    assert actual == valid and usage.call_count == 2
    retry.assert_called_once_with(operation="structured", reason="response_contract")
    assert [c.kwargs["max_tokens"] for c in mock_llm_client.chat.completions.create.call_args_list] == [4096, 4096]


@pytest.mark.asyncio
@pytest.mark.parametrize("attempts", [1, 2])
async def test_repeated_contract_failure_is_bounded_and_fail_closed(mock_llm_client, attempts):
    d, _ = fixture()
    mock_llm_client.chat.completions.create.return_value = reply(d["invalid_response"])
    def validate(value):
        apply_scope_review(d["teacher_request"], d["plan"], value, require_relations=True)
    with patch("agents.llm_client._log_usage"), pytest.raises(ValueError, match="failed contract"):
        await call_llm_structured("scope", "recorded", output_schema=scope_review_schema(),
                                  validate_result=validate, max_attempts=attempts)
    assert mock_llm_client.chat.completions.create.await_count == attempts


@pytest.mark.asyncio
async def test_semantic_veto_is_not_retried_until_a_favorable_verdict(mock_llm_client):
    d, valid = fixture()
    valid["plan_verdict"] = "unsupported"
    mock_llm_client.chat.completions.create.return_value = reply(valid)
    with patch("agents.llm_client._log_usage"):
        result = await call_llm_structured("scope", "recorded", output_schema=scope_review_schema(),
            validate_result=lambda v: apply_scope_review(d["teacher_request"], d["plan"], v, require_relations=True))
    assert result["plan_verdict"] == "unsupported"
    assert mock_llm_client.chat.completions.create.await_count == 1


@pytest.mark.asyncio
async def test_budget_failure_does_not_enter_contract_retry(mock_llm_client):
    _, valid = fixture()
    mock_llm_client.chat.completions.create.return_value = reply(valid)
    def exhausted(value):
        raise ModelBudgetExceeded("controlled budget stop")
    with patch("agents.llm_client._log_usage"), pytest.raises(ModelBudgetExceeded):
        await call_llm_structured("scope", "recorded", output_schema=scope_review_schema(), validate_result=exhausted)
    assert mock_llm_client.chat.completions.create.await_count == 1
