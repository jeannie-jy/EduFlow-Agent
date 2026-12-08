"""Synthetic regressions for bounded evidence reuse and graph checkpointing."""

from copy import deepcopy
from unittest.mock import AsyncMock, patch

import pytest

from agents.state import AgentState
from generators.frames_generator import FramesGenerator
from services.material_citations import citation_catalog_binding
from services.query_plan import build_query_plan
from services.teaching_evidence import build_pack


def empty_evidence_state():
    topic = "Explain the supplied queue contract"
    sources = [{"source_id": "synthetic", "chunk_id": "one", "version": "v1", "title": "Synthetic",
                "locator": "section:1;char:0-22", "content": "Unrelated source text."}]
    plan = {"objectives": [topic], "query_plan": build_query_plan([{
        "description": topic, "kind": "material", "requirements": ["Queue contract"],
        "premises": [], "queries": ["Queue contract"]}], topic)}
    pack = build_pack([], sources, plan)
    return {"project_id": "synthetic", "user_input": topic, "selected_modules": ["frames"],
            "teaching_plan": plan, "constraints": {"knowledge_scope": "selected_materials"},
            "retrieval": {"status": "ok", "sources": sources, "fact_revision": {
                "retrieval_attempts": 2, "repair_attempts": 1, "stop_reason": "missing_evidence"}},
            "knowledge_graph": {"concepts": [], "sources": sources, "teaching_evidence_pack": pack},
            "teaching_evidence_pack": pack, "key_terms": [], "tool_calls": []}


@pytest.mark.asyncio
@pytest.mark.parametrize("initialize_missing", [False, True])
async def test_graph_keeps_evidence_tuple_and_does_not_repeat_reviewed_empty_stage(initialize_missing):
    from langgraph.graph import END, START, StateGraph

    from agents.nodes import _apply_material_citation_gate, modules_node

    original = empty_evidence_state()
    state = deepcopy(original)
    update = {key: state[key] for key in ("knowledge_graph", "retrieval", "teaching_evidence_pack", "key_terms", "tool_calls")}
    if initialize_missing:
        for key in update:
            state.pop(key)
    graph = StateGraph(AgentState)
    graph.add_node("modules", modules_node)
    graph.add_edge(START, "modules")
    graph.add_edge("modules", END)
    generator = FramesGenerator()
    with (patch("generators.registry.get_generator", side_effect=lambda name: generator if name == "frames" else None),
          patch("agents.nodes.knowledge_node", new=AsyncMock(return_value=update)) as knowledge,
          patch("agents.llm_client.call_llm_structured", new=AsyncMock(side_effect=AssertionError("extra model call"))) as model,
          patch("services.module_dispatcher.persist_module_checkpoint", new=AsyncMock()),
          patch("agents.nodes._emit_module_graph_event", new=AsyncMock())):
        result = await graph.compile().ainvoke(state)
    assert knowledge.await_count == int(initialize_missing)
    model.assert_not_awaited()
    assert result["retrieval"] == original["retrieval"]
    assert result["teaching_evidence_pack"] == original["teaching_evidence_pack"]
    assert not result["knowledge_graph"]["teaching_evidence_pack"]["facts"]
    assert "frames" not in result["module_outputs"]
    artifact = result["module_diagnostics"]["frames"]
    assert artifact["citation_audit"]["catalog_binding"] == citation_catalog_binding(result["retrieval"]["sources"])
    assert artifact["knowledge_graph"]["sources"] == []
    assert artifact["citation_audit"]["status"] == "unverified"
    assert len(artifact["frames"]) == 1
    assert "不能据此支持或保证" in artifact["frames"][0]["narration"]
    assert artifact["teaching_plan"]["facts"] == []
    checked = _apply_material_citation_gate(artifact, result, render=True)
    assert checked["teaching_plan"]["status"] == "incomplete"
    assert checked["evidence_gaps"] == artifact["evidence_gaps"]


@pytest.mark.parametrize("reason", ["no_accepted_facts", "budget_exceeded", "review_error"])
def test_zero_fact_refusal_retains_every_gap_blocks_export_and_is_rechecked(reason):
    from agents.nodes import _apply_material_citation_gate
    from services.teaching_evidence import ensure_exportable, partial_pack_dsl

    state = empty_evidence_state()
    pack = state["teaching_evidence_pack"]
    sources = state["retrieval"]["sources"]
    artifact = partial_pack_dsl(pack, sources, topic=state["user_input"], project_id="synthetic", reason=reason)
    assert artifact["generation_stop_reason"] == reason
    assert artifact["teaching_plan"]["missing_component_ids"] == pack["missing_component_ids"]
    assert artifact["evidence_gaps"]["unresolved_questions"] == [{"component_id": "g1.c1", "question": "Queue contract"}]
    assert "teaching_evidence_pack" not in artifact
    with pytest.raises(ValueError):
        ensure_exportable(artifact)
    # The final gate recreates a canonical refusal from checked state, never
    # trusting model-supplied text or gap labels to contain no rejected claims.
    artifact["frames"][0]["narration"] = "Unreviewed guarantee"
    artifact["evidence_gaps"]["unresolved_questions"] = []
    checked = _apply_material_citation_gate(artifact, state, render=True)
    assert "Unreviewed guarantee" not in checked["frames"][0]["narration"]
    assert checked["evidence_gaps"]["unresolved_questions"]
    state["retrieval"]["sources"][0]["version"] = "changed"
    with pytest.raises(ValueError, match="stale_evidence_catalog"):
        _apply_material_citation_gate(checked, state)


@pytest.mark.asyncio
async def test_scheduler_initialization_is_checkpointed_without_returning_unrelated_state():
    from agents.nodes import modules_node

    state = {"project_id": "synthetic", "selected_modules": [], "actor_id": "must-not-copy-entire-input"}
    update = {key: value for key, value in empty_evidence_state().items()
              if key in {"knowledge_graph", "retrieval", "teaching_evidence_pack", "key_terms", "tool_calls"}}

    async def dispatch(_project, shared, _modules, **_kwargs):
        import json

        shared.update(update)
        yield {"event": "done", "data": json.dumps({"module_outputs": {}, "module_errors": {}})}

    with patch("services.module_dispatcher.dispatch_modules", dispatch):
        result = await modules_node(state)
    assert all(result[key] == value for key, value in update.items())
    assert "actor_id" not in result
