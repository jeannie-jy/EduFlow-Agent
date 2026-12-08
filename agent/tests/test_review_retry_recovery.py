from unittest.mock import AsyncMock


async def test_self_contradictory_high_severity_review_is_independently_rechecked(monkeypatch):
    from services.module_quality import _review_text

    model = AsyncMock(side_effect=[{"issues": [{"path": '["description"]', "objective_index": 0,
        "severity": "high", "description": "示例本身无误，此项无实质错误"}]}, {"issues": []}])
    monkeypatch.setattr("agents.llm_client.call_llm_structured", model)
    result = await _review_text("mindmap", {"description": "correct"}, {"objectives": ["goal"]},
                                {'["description"]': ("description",)})
    assert result == []
    assert model.await_count == 2


async def test_field_repair_enables_one_structured_output_retry(monkeypatch):
    from types import SimpleNamespace

    from services.module_quality import _repair_fields

    model = AsyncMock(return_value={"patches": [{"path": '["description"]', "replacement": "fixed"}]})
    monkeypatch.setattr("agents.llm_client.call_llm_structured", model)
    gen = SimpleNamespace(output_schema={"properties": {"description": {"type": "string"}}})
    result = await _repair_fields("cards", gen, {"description": "old"},
                                  [{"path": '["description"]'}], {"teaching_plan": {}})
    assert result["description"] == "fixed"
    assert model.call_args.kwargs["max_attempts"] == 2


async def test_cleaned_visual_notice_is_not_used_as_algorithm_execution(monkeypatch):
    from agents.nodes import quality_node
    from services.visual_evidence import review_visuals_once
    from tests.test_visual_evidence import fixture, response

    artifact, pack, sources, plan = fixture()
    model = AsyncMock(side_effect=lambda **kwargs: response(kwargs, "unsupported"))
    rejected = await review_visuals_once(artifact, pack, sources, llm_call=model)
    assert rejected["frames"][0]["visual_objects"] == []
    algorithm_check = AsyncMock(return_value={"checked": True, "consistent": True, "issues": []})
    monkeypatch.setattr("tools.validate_dsl.check_algorithm_invariants", algorithm_check)
    await quality_node({"dsl": rejected, "user_input": "Explain append", "constraints": artifact["constraints"],
                        "teaching_plan": plan, "knowledge_graph": {"sources": sources}})
    assert algorithm_check.await_args.args[0][0]["visual_objects"] == artifact["frames"][0]["visual_objects"]
    payload = __import__('json').loads(model.await_args.kwargs["user_message"])
    assert "execution_checks" in payload
