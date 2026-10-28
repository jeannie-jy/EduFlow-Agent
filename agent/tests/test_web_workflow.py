import uuid
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from schema.project import GenerateRequest, ProjectCreateRequest
from services.query_plan import build_query_plan
from services.web_retrieval import snapshot_sources


def test_new_project_and_legacy_run_permission_defaults_and_strict_override():
    assert ProjectCreateRequest(title="new").constraints["allow_web_search"] is True
    assert GenerateRequest(constraints={}).constraints["allow_web_search"] is False
    assert GenerateRequest().constraints is None
    strict = ProjectCreateRequest(title="strict", constraints={"knowledge_scope": "selected_materials", "allow_web_search": True})
    assert strict.constraints["allow_web_search"] is False
    with pytest.raises(ValidationError):
        GenerateRequest(constraints={"allow_web_search": "true"})


@pytest.mark.asyncio
async def test_empty_local_library_can_reach_web_repair_and_v3_pack(monkeypatch):
    from agents.nodes import knowledge_node
    from config import get_settings

    monkeypatch.setattr(get_settings(), "agentic_rag_enabled", True)
    monkeypatch.setattr(get_settings(), "agentic_open_rag_enabled", True)
    topic = "解释BFS队列"
    plan = {"query_plan": build_query_plan([{"description": "BFS队列机制", "kind": "material", "requirements": ["说明FIFO"],
        "premises": [], "queries": ["BFS FIFO"]}], topic)}
    text = "Breadth-first search uses a first-in first-out queue to process vertices in discovery order."
    sources = snapshot_sources({"url": "https://example.edu/bfs", "raw_content": text}, "2026-10-27T00:00:00+00:00")
    async def model(**kwargs):
        if "reviews" in kwargs["output_schema"]["properties"]:
            import json
            payload = json.loads(kwargs["user_message"].split("\n", 1)[1])
            return {"reviews": [{"fact_id": fact["fact_id"], "verdict": "supported",
                **{key: "supported" for key in ("scope_verdict", "conditions_verdict", "conflict_verdict")}, "supported_component_ids": fact["component_ids"], "reason": "synthetic test"} for fact in payload["facts"]]}
        return {"evidence_scope": kwargs["output_schema"]["properties"]["evidence_scope"]["enum"][0],
            "teaching_facts": [{"statement": "BFS使用先进先出队列。", "premises": [], "goal_ids": ["g1"],
                "component_ids": ["g1.c1"], "evidence_refs": [{"tag": "E1", "choice": 1}]}]}
    with (patch("services.agentic_retrieval.retrieve_agentic_context", new=AsyncMock(return_value={"status": "no_evidence", "sources": []})) as local,
          patch("services.web_retrieval.WebRetriever.retrieve", new=AsyncMock(return_value={"status": "ok", "sources": sources})) as web,
          patch("services.gap_retrieval.assess_evidence", new=AsyncMock(return_value={"missing_component_ids": ["g1.c1"], "conflicting_component_ids": []})),
          patch("agents.nodes.call_llm_structured", new=AsyncMock(side_effect=model)) as llm):
        result = await knowledge_node({"user_input": topic, "teaching_plan": plan,
            "constraints": {"knowledge_scope": "open", "allow_web_search": True},
            "actor_id": str(uuid.uuid4()), "project_id": str(uuid.uuid4())})
    assert local.await_count == 3 and web.await_count == 2, result
    assert all(call.kwargs["selected_materials_only"] is False for call in local.await_args_list)
    assert all(call.kwargs["include_project_materials"] is False for call in local.await_args_list)
    assert llm.await_count == 2  # No fact-generation request against an empty local catalog.
    pack = result["teaching_evidence_pack"]
    assert pack["schema_version"] == "teaching_evidence_v3" and not pack["missing_component_ids"]
    assert result["retrieval"]["fact_revision"]["repair_attempts"] == 1
    assert result["knowledge_graph"]["evidence_progress"]["web"]
