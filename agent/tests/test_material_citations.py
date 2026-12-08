"""The selected-material citation boundary never fabricates support."""

import json
import uuid
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from agents.nodes import _apply_material_citation_gate, _repair_material_citations_once
from agents.workflow_policy import needs_reflection
from services.material_citations import (
    SUPPORT_POLICY,
    check_material_citations,
    citation_catalog_binding,
    citation_evidence,
    coalesce_cut_premise_proofs,
    compose_supported_sentences,
    quote_choices,
    resolve_quote_choices,
    sentence_repair_schema,
    support_schema,
)
from services.project_persistence import load_canonical_project_dsl


def _reply_in_scope(response):
    """Explicitly model the new ephemeral request protocol in repair fixtures."""
    def reply(**kwargs):
        payload = json.loads(kwargs["user_message"])
        result = deepcopy(response)
        if "evidence_scope" in payload:
            result["evidence_scope"] = payload["evidence_scope"]
            for frame in result.get("frames", []):
                for proof in frame.get("citation_support", []):
                    if "quote" in proof or "quote_id" in proof:
                        proof.pop("quote", None)
                        proof.pop("quote_id", None)
                        proof["choice"] = 1
        return result
    return reply


def test_short_choices_resolve_to_canonical_hashes_without_mutation():
    proofs = [{"sentence": 1, "sentence_text": "堆是完全二叉树", "tag": "E1", "choice": 1}]
    resolved = resolve_quote_choices(proofs, SOURCES, expected_binding=citation_catalog_binding(SOURCES))
    assert resolved == [{"sentence": 1, "sentence_text": "堆是完全二叉树", "tag": "E1",
                         "quote_id": quote_choices(SOURCES[0])[0]["quote_id"]}]
    assert "choice" in proofs[0] and "quote_id" not in proofs[0]
    evidence = citation_evidence(SOURCES, use_short_choices=True)
    assert evidence[0]["quote_choices"][0]["choice"] == 1
    assert "quote_id" not in evidence[0]["quote_choices"][0]
    assert "choice" not in citation_evidence(SOURCES)[0]["quote_choices"][0]
    schema = sentence_repair_schema(use_short_choices=True)
    assert "choice" in schema["items"]["required"]
    assert "quote_id" not in schema["items"]["properties"]


@pytest.mark.parametrize("claim", ["Kruskal全局按边权升序扫描", "按权重从小到大取边",
                                   "Kruskal把边按权递增排序", "按权值非递减扫描边",
                                   "Take edges in weight increasing order"])
@pytest.mark.parametrize("complete", [False, True])
def test_kruskal_order_must_appear_in_the_exact_selected_excerpt(claim, complete):
    strategy = "Find minimum weight edge connecting two CC in GA."
    content = "Kruskal's Algorithm\n" + strategy + "\nSort edges into weight increasing order."
    source = {**SOURCES[0], "content": content}
    dsl = _dsl(claim + "【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1",
                                            "quote": content if complete else strategy}]
    _, issues = check_material_citations(dsl, [source], require_support=True)
    assert ("frame_0:sentence_0:missing_edge_order_in_quote" in issues) is not complete


def test_minimum_edge_strategy_is_not_forced_to_assert_sorted_scanning():
    quote = "Find minimum weight edge connecting two CC in GA."
    source = {**SOURCES[0], "content": "Kruskal's Algorithm\n" + quote}
    dsl = _dsl("Kruskal寻找连接两个连通分量的最小权边【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1", "quote": quote}]
    assert check_material_citations(dsl, [source], require_support=True)[1] == []


@pytest.mark.parametrize("complete", [False, True])
def test_kruskal_find_definition_alone_cannot_prove_skip_action(complete):
    definition = "Use disjoint-set data structure! Each set is a CC, u and v in same CC if: Find(u) = Find(v)."
    content = "Kruskal's Algorithm\nif adding edge (u,v) does not form cycle in A\nA := A union {(u,v)}\n" + definition
    source = {**SOURCES[0], "content": content}
    dsl = _dsl("用并查集判断两端是否同分量，Find相同则跳过【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1",
                                            "quote": content if complete else definition}]
    _, issues = check_material_citations(dsl, [source], require_support=True)
    assert ("frame_0:sentence_0:missing_edge_skip_in_quote" in issues) is not complete


def test_kruskal_find_definition_without_skip_claim_remains_supported():
    definition = "Kruskal: u and v in same CC if Find(u) = Find(v)."
    source = {**SOURCES[0], "content": definition}
    dsl = _dsl("Find相同表示两个端点属于同一分量【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1", "quote": definition}]
    assert check_material_citations(dsl, [source], require_support=True)[1] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("mode", ["preserve", "selectors", "bad_number", "rewrite", "drop", "reorder", "append", "bad_evidence"])
async def test_action_excerpt_repair_cannot_remove_atomic_claims(mode, legacy):
    strategy = "Find minimum weight edge connecting two CC in GA."
    definition = "u and v in same CC if Find(u) = Find(v)."
    content = ("Kruskal's Algorithm\nSort edges into weight increasing order\n"
               "if adding edge (u,v) does not form cycle in A\nA := A union {(u,v)}\n"
               + strategy + "\n" + definition)
    sources = [{**SOURCES[0], "content": content}]
    claims = ["Kruskal把边按权递增排序，取连接两个连通分量的最小权边", "Find相同则跳过同分量边"]
    proofs = [{"sentence": n, "tag": "E1", "sentence_text": claim, "quote": quote}
              for n, (claim, quote) in enumerate(zip(claims, [strategy, definition], strict=True), 1)]
    dsl = _dsl(compose_supported_sentences(proofs))
    if legacy:
        proofs = [{key: value for key, value in proof.items() if key != "sentence_text"} for proof in proofs]
        # Persisted refs are not trusted as the source of protected claims.
        dsl["frames"][0]["sentence_citation_refs"] = [{"sentence": 1, "claim": "stale unrelated fact"}]
    dsl["citation_policy_version"] = SUPPORT_POLICY
    dsl["frames"][0]["citation_support"] = proofs
    state = {"user_input": "如何处理连通分量？", "constraints": {"knowledge_scope": "selected_materials"},
             "retrieval": {"sources": sources}}

    def reply(**kwargs):
        prompt = json.loads(kwargs["user_message"])
        assert prompt["frames"][0]["repair_mode"] == "evidence_only"
        assert prompt["frames"][0]["preserve_sentence_text"] == claims
        proof_schema = kwargs["output_schema"]["properties"]["frames"]["items"]["properties"]["citation_support"]["items"]
        assert "sentence_text" not in proof_schema["required"]
        result_claims = list(claims)
        if mode == "rewrite":
            result_claims[0] = "Kruskal把边按权递增排序"
        elif mode == "drop":
            result_claims.pop()
        elif mode == "reorder":
            result_claims.reverse()
        elif mode == "append":
            result_claims.append("每个顶点初始是独立分量")
        options = prompt["evidence"][0]["quote_choices"]
        choice = next(item["choice"] for item in options if (
            "Sort edges" not in item["quote"] if mode == "bad_evidence"
            else "Sort edges" in item["quote"] and "does not form cycle" in item["quote"]))
        selections = [{"sentence": n, "sentence_text": claim, "tag": "E1", "choice": choice}
                      for n, claim in enumerate(result_claims, 1)]
        if mode == "selectors":
            for selection in selections:
                selection.pop("sentence_text")
        elif mode == "bad_number":
            selections[0]["sentence"] = True
        return {"evidence_scope": prompt["evidence_scope"], "frames": [{"frame_id": "f_001",
                                                                     "citation_support": selections}]}

    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as llm:
        llm.side_effect = reply
        repaired = await _repair_material_citations_once(dsl, state)
    if mode in {"drop", "append", "bad_number"}:
        assert repaired["frames"] == dsl["frames"]
        assert repaired["citation_repair_audit"]["status"] == "invalid_evidence_only_selectors"
    elif mode in {"rewrite", "reorder"}:
        assert repaired["frames"] == dsl["frames"]
        assert repaired["citation_repair_audit"]["status"] == "claim_changed_in_evidence_only_repair"
    elif mode in {"preserve", "selectors"}:
        assert repaired["citation_repair_audit"]["status"] == "applied"
        assert [p["sentence_text"] for p in repaired["frames"][0]["citation_support"]] == claims
        assert check_material_citations(repaired, sources, require_support=True)[1] == []
    else:
        assert check_material_citations(repaired, sources, require_support=True)[1]
    assert dsl["frames"][0]["citation_support"] == proofs


@pytest.mark.parametrize("patch_value", [
    {"choice": True}, {"choice": 0}, {"choice": 4}, {"choice": "1"},
    {"choice": None}, {"tag": "E99"}, {"tag": "E01"},
    {"quote": "堆是完全二叉树。"}, {"quote_id": "Q" + "a" * 64},
])
def test_short_choices_reject_invalid_or_mixed_selectors(patch_value):
    proof = {"sentence": 1, "sentence_text": "堆是完全二叉树", "tag": "E1", "choice": 1, **patch_value}
    with pytest.raises(ValueError):
        resolve_quote_choices([proof], SOURCES, expected_binding=citation_catalog_binding(SOURCES))


@pytest.mark.parametrize("field", ["chunk_id", "source_id", "version", "locator", "content", "order"])
def test_short_choices_reject_stale_catalog(field):
    sources = deepcopy(SOURCES)
    binding = citation_catalog_binding(sources)
    if field == "order":
        sources.reverse()
    else:
        sources[0][field] += "changed"
    with pytest.raises(ValueError):
        resolve_quote_choices([{"tag": "E1", "choice": 1}], sources, expected_binding=binding)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["missing", "stale", "mutated", "replaced", "mixed"])
async def test_short_repair_requires_current_request_and_catalog(mode):
    dsl = _dsl("缺引用。")
    dsl["citation_policy_version"] = SUPPORT_POLICY
    sources = deepcopy(SOURCES)
    state = {"constraints": {"knowledge_scope": "selected_materials"}, "retrieval": {"sources": sources}}
    def reply(**kwargs):
        scope = json.loads(kwargs["user_message"])["evidence_scope"]
        response = {"evidence_scope": scope, "frames": [{"frame_id": "f_001", "citation_support": [
            {"sentence": 1, "sentence_text": "堆是完全二叉树", "tag": "E1", "choice": 1}]}]}
        if mode == "missing":
            response.pop("evidence_scope")
        elif mode == "stale":
            response["evidence_scope"] = "previous-request"
        elif mode == "mutated":
            sources[0]["version"] = "changed"
        elif mode == "replaced":
            state["retrieval"]["sources"] = list(reversed(sources))
        elif mode == "mixed":
            response["frames"][0]["citation_support"][0]["quote_id"] = quote_choices(sources[0])[0]["quote_id"]
        return response
    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as llm:
        llm.side_effect = reply
        repaired = await _repair_material_citations_once(dsl, state)
    assert repaired["frames"] == dsl["frames"]
    assert repaired["citation_repair_audit"]["status"] == (
        "invalid_atomic_sentences" if mode == "mixed" else "invalid_evidence_scope")


def test_exact_quote_is_bound_to_one_sentence_chunk_and_original_offsets():
    source = {"chunk_id": "p3", "title": "slides.pdf", "locator": "page:3", "version": "v1",
              "content": "Heading\nA full binary tree has zero or two children.\nEnd"}
    dsl = _dsl("满二叉树节点有0或2个孩子【E1】。")
    dsl["frames"][0]["citation_support"] = [
        {"sentence": 1, "tag": "E1", "quote": "A full binary tree has zero or two children."}]
    checked, issues = check_material_citations(dsl, [source], require_support=True, render=True)
    assert not issues
    proof = checked["frames"][0]["sentence_citation_refs"][0]
    assert source["content"][proof["start"]:proof["end"]] == proof["quote"]
    assert proof["chunk_id"] == "p3" and proof["version"] == "v1"
    assert len(proof["content_sha256"]) == 64
    assert checked["citation_audit"]["semantic_entailment_verified"] is False
    assert checked["citation_audit"]["exact_quotes_required"] is True
    assert "sentence_citation_refs" not in dsl["frames"][0]


@pytest.mark.parametrize("support", [
    None,
    [{"sentence": 1, "tag": "E2", "quote": "堆是完全二叉树。"}],
    [{"sentence": 1, "tag": "E1", "quote": "这里没有该原文摘录。"}],
    [{"sentence": True, "tag": "E1", "quote": "堆是完全二叉树。"}],
    [{"sentence": 1, "tag": "E1", "quote": "完全二叉树"}],
])
def test_new_quote_policy_fails_closed_without_matching_original_support(support):
    dsl = _dsl("堆是完全二叉树【E1】。")
    dsl["citation_policy_version"] = SUPPORT_POLICY
    dsl["frames"][0]["citation_support"] = support
    state = {"constraints": {"knowledge_scope": "selected_materials"}, "retrieval": {"sources": SOURCES}}
    assert _apply_material_citation_gate(dsl, state)["citation_audit"]["status"] == "unverified"


def test_quote_matching_tolerates_whitespace_and_ligatures_but_not_rewritten_conditions():
    source = {"chunk_id": "p1", "locator": "page:1", "content": "Each node has either\nzero or two children. The ﬁrst operation changes parents."}
    dsl = _dsl("每个节点有零个或两个孩子【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1",
        "quote": "Each node has either zero or two children."}]
    checked, issues = check_material_citations(dsl, [source], require_support=True)
    assert not issues
    assert "\n" in checked["frames"][0]["sentence_citation_refs"][0]["quote"]
    dsl["frames"][0]["citation_support"][0]["quote"] = "The first operation changes parents."
    assert not check_material_citations(dsl, [source], require_support=True)[1]
    dsl["frames"][0]["citation_support"][0]["quote"] = "Each node has either zero or three children."
    assert check_material_citations(dsl, [source], require_support=True)[1]


def test_quote_presence_is_not_misreported_as_semantic_entailment():
    dsl = _dsl("堆可以支持未提及的任意高级操作【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1", "quote": "堆是完全二叉树。"}]
    checked, issues = check_material_citations(dsl, SOURCES, require_support=True)
    assert not issues  # Literal membership alone cannot prove this paraphrase.
    assert checked["citation_audit"]["semantic_entailment_verified"] is False


def test_quote_id_preserves_interspersed_animation_text_and_original_offsets():
    source = {"chunk_id": "p5", "source_id": "s", "version": "v2", "locator": "page:5",
              "content": "The space cost is\n1 2 3 4\nΘ(n + m) if G is undirected."}
    choice = quote_choices(source)[0]
    dsl = _dsl("无向图的空间开销为Θ(n+m)【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1",
                                              "quote_id": choice["quote_id"]}]
    result, issues = check_material_citations(dsl, [source], require_support=True)
    assert not issues
    proof = result["frames"][0]["sentence_citation_refs"][0]
    assert proof["quote"] == source["content"] and "1 2 3 4" in proof["quote"]
    assert source["content"][proof["start"]:proof["end"]] == proof["quote"]
    assert result["citation_audit"]["semantic_entailment_verified"] is False


@pytest.mark.parametrize("changed", ["chunk_id", "source_id", "version", "locator", "content"])
def test_quote_id_rejects_stale_or_cross_chunk_binding(changed):
    source = {"chunk_id": "a", "source_id": "s", "version": "v2", "locator": "page:1",
              "content": "This source contains an exact literal passage."}
    choice = quote_choices(source)[0]
    other = {**source, changed: "page:2" if changed == "locator" else source[changed] + " changed"}
    dsl = _dsl("该资料包含原文段落【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1",
        "quote_id": choice["quote_id"], "quote": source["content"]}]
    assert any("unsupported_quote" in issue for issue in
               check_material_citations(dsl, [other], require_support=True)[1])


def test_quote_id_never_falls_back_for_unknown_id_or_conflicting_literal():
    choice = quote_choices(SOURCES[0])[0]
    dsl = _dsl("堆是完全二叉树【E1】。")
    for proof in [{"quote_id": "Q" + "0" * 64, "quote": SOURCES[0]["content"]},
                  {"quote_id": choice["quote_id"], "quote": "错误的摘录内容。"}]:
        dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1", **proof}]
        assert any("unsupported_quote" in issue for issue in
                   check_material_citations(dsl, SOURCES, require_support=True)[1])


@pytest.mark.parametrize("length", [8, 599, 600, 601, 900, 1200])
def test_quote_choices_are_bounded_contiguous_and_cover_entire_normal_chunk(length):
    source = {"chunk_id": "a", "content": "a" * length}
    choices = quote_choices(source)
    assert 1 <= len(choices) <= 4
    covered = set()
    for item in choices:
        assert len(item["quote"]) <= 600
        assert item["quote"] == source["content"][item["start"]:item["end"]]
        covered.update(range(item["start"], item["end"]))
    assert covered == set(range(length))
    assert quote_choices(source) == choices


def test_quote_choices_guard_oversize_and_keep_all_evidence_tags():
    assert not quote_choices({"chunk_id": "a", "content": "a" * 1201})
    assert not quote_choices({"chunk_id": "a", "content": " " * 100})
    evidence = citation_evidence([{**SOURCES[0], "chunk_id": str(n)} for n in range(8)])
    assert [item["tag"] for item in evidence] == [f"E{n}" for n in range(1, 9)]
    assert all(item["quote_choices"] for item in evidence)
    assert support_schema()["items"]["anyOf"] == [
        {"required": ["quote"]}, {"required": ["quote_id"]}]


def test_quote_id_is_not_an_entailment_judge_and_does_not_borrow_numbers():
    source = {"chunk_id": "a", "locator": "page:1", "content":
              "The first operation changes parents." + " x" * 290 + " Complexity is 42."}
    first = quote_choices(source)[0]
    dsl = _dsl("复杂度为42【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1", "quote_id": first["quote_id"]}]
    assert any("unsupported_number" in issue for issue in
               check_material_citations(dsl, [source], require_support=True)[1])


@pytest.mark.parametrize("claim", [
    "BFS运行时间是Θ(n+m)", "非连通图的BFS运行时间是Θ(n+m)",
    "For a disconnected graph the runtime is Θ(n+m)",
])
def test_runtime_bound_cannot_drop_explicit_connected_graph_premise(claim):
    source = {"chunk_id": "p13", "locator": "page:13", "content":
              "Runtime of BFS? (Assuming G is connected.)\nRuntime is Θ(n+m)."}
    dsl = _dsl(claim + "【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1",
                                              "quote": "Runtime is Θ(n+m)."}]
    assert any("missing_connected_graph_assumption" in issue for issue in
               check_material_citations(dsl, [source], require_support=True)[1])
    dsl["frames"][0]["narration"] = "在连通图假设下BFS运行时间是Θ(n+m)【E1】。"
    assert any("missing_connected_premise_in_quote" in issue for issue in
               check_material_citations(dsl, [source], require_support=True)[1])
    dsl["frames"][0]["citation_support"][0]["quote"] = source["content"]
    assert not check_material_citations(dsl, [source], require_support=True)[1]


def test_runtime_bound_requires_implementation_and_premises_in_same_quote():
    source = {"chunk_id": "p13", "locator": "page:13", "content":
              "Runtime of BFS? (Assuming G is connected.) Runtime is Θ(n+m). "
              "What if we use adjacency matrix instead of adjacency list?"}
    dsl = _dsl("在连通图假设下BFS运行时间是Θ(n+m)【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1", "quote_id":
                                              quote_choices(source)[0]["quote_id"]}]
    assert any("missing_adjacency_list_assumption" in issue for issue in
               check_material_citations(dsl, [source], require_support=True)[1])
    dsl["frames"][0]["narration"] = "在连通图假设下邻接表实现的BFS运行时间是Θ(n+m)【E1】。"
    assert not check_material_citations(dsl, [source], require_support=True)[1]


@pytest.mark.parametrize("text", [
    "邻接矩阵查询快；邻接表枚举快", "第一句。第二句", "第一句\n第二句",
    "自行指定来源【E2】", "声称来源（《课件》第2页）", "", "。",
])
def test_atomic_repair_does_not_extend_a_tag_to_another_clause(text):
    with pytest.raises(ValueError):
        compose_supported_sentences([{"sentence": 1, "sentence_text": text, "tag": "E1",
                                      "quote": SOURCES[0]["content"]}])


@pytest.mark.parametrize("indexes", [[True], [2], [1, 1], [2, 1]])
def test_atomic_repair_rejects_ambiguous_sentence_order(indexes):
    with pytest.raises(ValueError):
        compose_supported_sentences([{"sentence": index, "sentence_text": "单个事实", "tag": "E1",
                                      "quote": SOURCES[0]["content"]} for index in indexes])


@pytest.mark.asyncio
async def test_atomic_sentence_repair_composes_each_claim_with_its_own_proof():
    dsl = _dsl("堆是完全二叉树【E1】；插入可上滤。")
    dsl["citation_policy_version"] = SUPPORT_POLICY
    proofs = [
        {"sentence": 1, "sentence_text": "堆是完全二叉树", "tag": "E1",
         "quote_id": quote_choices(SOURCES[0])[0]["quote_id"]},
        {"sentence": 2, "sentence_text": "插入可上滤", "tag": "E2",
         "quote_id": quote_choices(SOURCES[1])[0]["quote_id"]},
    ]
    state = {"constraints": {"knowledge_scope": "selected_materials"}, "retrieval": {"sources": SOURCES},
             "user_input": "解释堆和插入时的上滤"}
    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as llm:
        llm.side_effect = _reply_in_scope({"frames": [{"frame_id": "f_001", "citation_support": proofs}]})
        repaired = await _repair_material_citations_once(dsl, state)
    frame_schema = llm.call_args.kwargs["output_schema"]["properties"]["frames"]["items"]
    assert "narration" not in frame_schema["required"]
    assert "sentence_text" in frame_schema["properties"]["citation_support"]["items"]["required"]
    assert "choice" in frame_schema["properties"]["citation_support"]["items"]["required"]
    assert "quote_id" not in frame_schema["properties"]["citation_support"]["items"]["properties"]
    assert "quote" not in frame_schema["properties"]["citation_support"]["items"]["properties"]
    payload = json.loads(llm.call_args.kwargs["user_message"])
    assert "自带tag和choice" in payload["task"]
    assert payload["user_request"] == state["user_input"]
    assert "quote:" not in payload["support_rule"]
    assert payload["evidence_scope"] == llm.call_args.kwargs["output_schema"]["properties"]["evidence_scope"]["enum"][0]
    assert repaired["frames"][0]["narration"] == "堆是完全二叉树【E1】。插入可上滤【E2】。"
    assert repaired["citation_repair_audit"]["remaining_issue_codes"] == []
    assert _apply_material_citation_gate(repaired, state)["citation_audit"]["exact_quotes_required"]
    assert not repaired["frames"][0]["visual_objects"] and not repaired["assets"]
    assert dsl["frames"][0]["narration"] == "堆是完全二叉树【E1】；插入可上滤。"


@pytest.mark.asyncio
async def test_atomic_repair_refuses_partial_contract_without_changing_claims():
    dsl = _dsl("缺引用的旁白。")
    dsl["citation_policy_version"] = SUPPORT_POLICY
    proofs = [{"sentence": 1, "sentence_text": "堆是完全二叉树", "tag": "E1", "quote": SOURCES[0]["content"]},
              {"sentence": 2, "tag": "E1", "quote": SOURCES[0]["content"]}]
    state = {"constraints": {"knowledge_scope": "selected_materials"}, "retrieval": {"sources": SOURCES}}
    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as llm:
        llm.side_effect = _reply_in_scope({"frames": [{"frame_id": "f_001", "citation_support": proofs}]})
        repaired = await _repair_material_citations_once(dsl, state)
    assert repaired["frames"] == dsl["frames"]
    assert repaired["citation_repair_audit"]["status"] == "invalid_atomic_sentences"


@pytest.mark.asyncio
async def test_new_quote_repair_cannot_echo_legacy_contract():
    dsl = _dsl("缺引用的旁白。")
    dsl["citation_policy_version"] = SUPPORT_POLICY
    state = {"constraints":{"knowledge_scope":"selected_materials"}, "retrieval":{"sources":SOURCES}}
    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as llm:
        llm.side_effect = _reply_in_scope({"frames":[{"frame_id":"f_001", "narration":"堆是完全二叉树【E1】。",
            "citation_support":[{"sentence":1, "tag":"E1", "quote":SOURCES[0]["content"]}]}]})
        repaired = await _repair_material_citations_once(dsl, state)
    assert repaired["frames"] == dsl["frames"]
    assert repaired["citation_repair_audit"]["status"] == "invalid_atomic_sentences"


@pytest.mark.asyncio
async def test_atomic_repair_audit_distinguishes_unchanged_invalid_output():
    dsl = _dsl("插入值45【E1】。")
    dsl["citation_policy_version"] = SUPPORT_POLICY
    proofs = [{"sentence":1, "sentence_text":"插入值45", "tag":"E1",
               "quote_id":quote_choices(SOURCES[0])[0]["quote_id"]}]
    dsl["frames"][0]["citation_support"] = proofs
    state = {"constraints":{"knowledge_scope":"selected_materials"}, "retrieval":{"sources":SOURCES}}
    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as llm:
        llm.side_effect = _reply_in_scope({"frames":[{"frame_id":"f_001", "citation_support":proofs}]})
        repaired = await _repair_material_citations_once(dsl, state)
    audit = repaired["citation_repair_audit"]
    assert audit["status"] == "unchanged"
    assert audit["changed_frame_ids"] == []
    assert audit["remaining_issue_codes"] == audit["original_issue_codes"]
    assert any("unsupported_number" in code for code in audit["remaining_issue_codes"])
    assert _apply_material_citation_gate(repaired, state)["citation_audit"]["status"] == "unverified"


@pytest.mark.asyncio
async def test_sparse_repair_maps_zero_based_issues_to_frame_id_and_one_based_sentence():
    dsl = _dsl("堆是完全二叉树【E1】。")
    dsl["citation_policy_version"] = SUPPORT_POLICY
    proof = {"sentence":1, "tag":"E1", "quote":SOURCES[0]["content"]}
    dsl["frames"][0]["citation_support"] = [proof]
    dsl["frames"].extend([
        {**dsl["frames"][0], "frame_id":"locked"},
        {**dsl["frames"][0], "frame_id":"third", "narration":"插入值45【E1】。"},
    ])
    state = {"constraints":{"knowledge_scope":"selected_materials"}, "retrieval":{"sources":SOURCES}}
    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as llm:
        llm.side_effect = _reply_in_scope({"frames":[{"frame_id":"third", "citation_support":[
            {**proof, "sentence_text":"堆是完全二叉树"}]}]})
        repaired = await _repair_material_citations_once(dsl, state)
    import json
    payload = json.loads(llm.await_args.kwargs["user_message"])
    assert payload["failed_sentences"] == [{"frame_id":"third", "sentence":1, "issue":"unsupported_number"}]
    assert repaired["frames"][:2] == dsl["frames"][:2]
    assert repaired["citation_repair_audit"]["changed_frame_ids"] == ["third"]
    assert repaired["citation_repair_audit"]["remaining_issue_codes"] == []


def test_quote_policy_rejects_duplicate_sentence_numbers():
    dsl = _dsl("堆是完全二叉树【E1】。堆仍是完全二叉树【E1】。")
    dsl["frames"][0]["citation_support"] = [
        {"sentence": 1, "tag": "E1", "quote": "堆是完全二叉树。"},
        {"sentence": 1, "tag": "E1", "quote": "堆是完全二叉树。"}]
    assert any("invalid_sentence_support" in issue for issue in
               check_material_citations(dsl, SOURCES, require_support=True)[1])


@pytest.mark.asyncio
async def test_quote_repair_updates_proof_even_when_narration_is_unchanged():
    dsl = _dsl("堆是完全二叉树【E1】。")
    dsl["citation_policy_version"] = SUPPORT_POLICY
    state = {"constraints": {"knowledge_scope": "selected_materials"}, "retrieval": {"sources": SOURCES}}
    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as llm:
        llm.side_effect = _reply_in_scope({"frames": [{"frame_id": "f_001", "narration": "堆是完全二叉树【E1】。",
            "citation_support": [{"sentence": 1, "sentence_text": "堆是完全二叉树", "tag": "E1", "quote": "堆是完全二叉树。"}]}]})
        repaired = await _repair_material_citations_once(dsl, state)
    assert "citation_support" in llm.call_args.kwargs["output_schema"]["properties"]["frames"]["items"]["required"]
    assert _apply_material_citation_gate(repaired, state)["citation_audit"]["exact_quotes_required"]


@pytest.mark.asyncio
async def test_scoped_quote_repair_preserves_locked_legacy_frame():
    dsl = _dsl("堆是完全二叉树【E1】。")
    locked = {"frame_id": "locked", "narration": "旧引用（《旧课件》第2页）。",
              "citation_support": [{"sentence": 1, "tag": "old", "quote": "retained legacy metadata"}],
              "sentence_citation_refs": [{"chunk_id": "legacy", "quote": "retained"}]}
    dsl["frames"].insert(0, locked)
    dsl["citation_policy_version"] = SUPPORT_POLICY
    state = {"constraints": {"knowledge_scope": "selected_materials"}, "retrieval": {"sources": SOURCES},
             "citation_target_frame_ids": ["f_001"]}
    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as llm:
        llm.side_effect = _reply_in_scope({"frames": [{"frame_id": "f_001", "narration": "堆是完全二叉树【E1】。",
            "citation_support": [{"sentence": 1, "sentence_text": "堆是完全二叉树", "tag": "E1", "quote": "堆是完全二叉树。"}]}]})
        repaired = await _repair_material_citations_once(dsl, state)
    assert repaired["frames"][0] == locked
    assert _apply_material_citation_gate(repaired, state)["frames"][0] == locked


@pytest.mark.asyncio
@pytest.mark.parametrize("extra_id", ["locked", "f_001"])
async def test_repair_rejects_unrequested_or_duplicate_frame_ids(extra_id):
    dsl = _dsl("堆是完全二叉树【E1】。")
    dsl["citation_policy_version"] = SUPPORT_POLICY
    dsl["frames"].append({"frame_id": "locked", "narration": "旧帧不应改变。"})
    state = {"constraints": {"knowledge_scope": "selected_materials"}, "retrieval": {"sources": SOURCES},
             "citation_target_frame_ids": ["f_001"]}
    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as llm:
        llm.return_value = {"frames": [{"frame_id": "f_001", "narration": "合法修订【E1】。"},
                                        {"frame_id": extra_id, "narration": "越界修订【E1】。"}]}
        assert await _repair_material_citations_once(dsl, state) is dsl

SOURCES = [
    {"chunk_id": "heap-p3", "source_id": "heap", "title": "5.堆.pdf",
     "locator": "page:3", "version": "sha256:one", "content": "堆是完全二叉树。"},
    {"chunk_id": "heap-p13", "source_id": "heap", "title": "5.堆.pdf",
     "locator": "page:13;char:0-100", "version": "sha256:one",
     "content": "插入时上滤，时间复杂度 O(log n)。"},
]


def _dsl(narration: str):
    return {"frames": [{"frame_id": "f_001", "title": "堆插入",
                        "narration": narration, "visual_objects": [{"id": "v1", "type": "formula"}],
                        "state_snapshot": {}}], "assets": [{"title": "asset"}]}


def test_valid_per_sentence_chunk_citations_render_with_precise_pages():
    checked, issues = check_material_citations(
        _dsl("堆是完全二叉树【E1】。插入可上滤【E2】。"), SOURCES, render=True,
    )
    assert issues == []
    frame = checked["frames"][0]
    assert "《5.堆.pdf》第3页" in frame["narration"]
    assert "《5.堆.pdf》第13页" in frame["narration"]
    assert [item["chunk_id"] for item in frame["citation_refs"]] == ["heap-p3", "heap-p13"]
    assert checked["citation_audit"]["status"] == "locator_checked_not_semantically_verified"


def test_missing_or_wrong_page_or_invented_number_fails_closed():
    examples = (
        ("堆是完全二叉树。", "missing_or_unknown_chunk"),
        ("课件第1页说明堆是完全二叉树【E1】。", "wrong_page"),
        ("插入数值45后上滤【E2】。", "unsupported_number"),
        ("堆是完全二叉树【E9】。", "missing_or_unknown_chunk"),
    )
    for narration, expected in examples:
        _, issues = check_material_citations(_dsl(narration), SOURCES)
        assert any(expected in issue for issue in issues)


def test_hash_uniform_definition_can_be_cited_without_unsourced_probability_formula():
    sources = [{"chunk_id": "hash-p11", "source_id": "hash", "title": "10.散列表.pdf",
                "locator": "page:11", "version": "v1",
                "content": "Every key is equally likely to map to every bucket. "
                           "Keys are mapped independently."}]
    valid = _dsl("课件第11页说每个键等可能映射到每个桶【E1】。不同键的映射彼此独立【E1】。")
    checked, issues = check_material_citations(valid, sources, render=True)
    assert issues == []
    assert checked["citation_audit"]["status"] == "locator_checked_not_semantically_verified"
    assert "《10.散列表.pdf》第11页" in checked["frames"][0]["narration"]
    unsupported = _dsl("每个桶的概率是1/m【E1】。")
    _, issues = check_material_citations(unsupported, sources)
    assert any("unsupported_number" in issue for issue in issues)


def test_heap_array_index_formula_needs_same_chunk_not_diagram_node_numbers():
    diagram = {"chunk_id": "heap-p3", "source_id": "heap", "title": "5.堆.pdf",
               "locator": "page:3", "content": "Binary heap is a complete binary tree. Node values: 1 2 3."}
    formula = {**diagram, "chunk_id": "heap-p4", "locator": "page:4",
               "content": "Represent the heap with an array. Left child: 2i. Right child: 2i+1."}
    claim = "数组中节点 i 的两个子节点下标是 2i 和 2i+1【E1】。"
    _, issues = check_material_citations(_dsl(claim), [diagram, formula])
    assert any("unsupported_formula" in issue for issue in issues)
    checked, issues = check_material_citations(_dsl(claim.replace("【E1】", "【E2】")),
                                               [diagram, formula])
    assert issues == []
    assert checked["citation_audit"]["status"] == "locator_checked_not_semantically_verified"


def test_one_sentence_must_not_attribute_the_same_claim_to_two_pages():
    sources = [{"chunk_id": "rod-p3", "locator": "page:3", "title": "19.动态规划.pdf",
                "content": "There are 2^(n-1) ways to cut a rod."},
               {"chunk_id": "rod-p4", "locator": "page:4", "title": "19.动态规划.pdf",
                "content": "Optimal substructure recurrence."}]
    _, issues = check_material_citations(
        _dsl("钢条共有 2^(n-1) 种切法【E1】【E2】。"), sources,
    )
    assert any("ambiguous_multiple_chunks" in issue for issue in issues)


def test_big_o_on_one_page_cannot_be_upgraded_to_theta_on_that_page():
    sources = [{"chunk_id": "hash-p12", "locator": "page:12", "title": "10.散列表.pdf",
                "content": "Search will on average cost O(1 + α)."},
               {"chunk_id": "hash-p14", "locator": "page:14", "title": "10.散列表.pdf",
                "content": "Successful search is Θ(1 + α)."}]
    _, issues = check_material_citations(_dsl("成功查找平均为 Theta(1+alpha)【E1】。"), sources)
    assert any("unsupported_asymptotic_bound" in issue for issue in issues)
    checked, issues = check_material_citations(_dsl("成功查找平均为 Theta(1+alpha)【E2】。"), sources)
    assert issues == []
    assert checked["citation_audit"]["status"] == "locator_checked_not_semantically_verified"


@pytest.mark.parametrize("claim", ["运行时间是O(n)", "运行时间是O(log n)", "运行时间是Ω(n)"])
def test_one_sided_runtime_bound_cannot_cite_a_definition_without_bounds(claim):
    definition = {"chunk_id": "definition", "locator": "page:5", "content":
                  "Each node stores an element. Left keys are smaller, right keys are larger."}
    runtime = {"chunk_id": "runtime", "locator": "page:8", "content": "Search costs Θ(h)."}
    dsl = _dsl(f"{claim}【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence":1, "tag":"E1", "quote":definition["content"]}]
    _, issues = check_material_citations(dsl, [definition, runtime], require_support=True)
    assert any("unsupported_asymptotic_bound" in issue for issue in issues)


@pytest.mark.parametrize("claim,evidence,accepted", [
    ("O(n)", "Runtime is Θ(n).", True),
    ("Ω(n)", "Runtime is Θ(n).", True),
    ("Ω(n)", "Runtime is O(n).", False),
    ("Θ(n)", "Runtime is Ω(n).", False),
    ("O(n)", "Runtime is Ω(n).", False),
])
def test_asymptotic_kind_guard_preserves_direction_without_entailment_claim(claim, evidence, accepted):
    source = {"chunk_id":"bound", "locator":"page:1", "content":evidence}
    checked, issues = check_material_citations(_dsl(f"运行时间为{claim}【E1】。"), [source])
    assert (not issues) is accepted
    if accepted:
        assert checked["citation_audit"]["semantic_entailment_verified"] is False


def test_spelled_out_english_child_counts_support_equivalent_digits():
    source = {"chunk_id": "tree-p6", "locator": "page:6", "title": "8.树.pdf",
              "content": "A full binary tree is a binary tree where each node has either zero or two children."}
    checked, issues = check_material_citations(_dsl("满二叉树每个节点有0个或2个孩子【E1】。"), [source])
    assert issues == []
    assert checked["citation_audit"]["status"] == "locator_checked_not_semantically_verified"
    _, issues = check_material_citations(_dsl("满二叉树每个节点有3个孩子【E1】。"), [source])
    assert any("unsupported_number" in issue for issue in issues)


@pytest.mark.asyncio
async def test_one_repair_can_restore_citation_without_retaining_old_visual_claims():
    source = {"chunk_id": "heap-p13", "locator": "page:13", "title": "5.堆.pdf",
              "content": "HeapInsert adds x at the end, then compares and swaps with its parent."}
    dsl = _dsl("插入自拟数值 17 后上滤【E1】。")
    state = {"constraints": {"knowledge_scope": "selected_materials"},
             "retrieval": {"sources": [source]}}
    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as llm:
        llm.return_value = {"frames": [{"frame_id": "f_001", "narration": "插入时沿父节点路径比较交换【E1】。"}]}
        repaired = await _repair_material_citations_once(dsl, state)
    llm.assert_awaited_once()
    assert repaired["frames"][0]["visual_objects"] == []
    assert repaired["assets"] == []
    assert repaired["frames"][0]["narration"] == "插入时沿父节点路径比较交换【E1】。"
    assert _apply_material_citation_gate(repaired, state)["citation_audit"]["status"] != "unverified"


@pytest.mark.asyncio
async def test_quote_repair_requests_only_failing_frames():
    good = _dsl("堆是完全二叉树【E1】。")
    good["citation_policy_version"] = "exact_quote_v1"
    good["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1", "quote": SOURCES[0]["content"]}]
    bad = {**good["frames"][0], "frame_id": "bad", "citation_support": []}
    good["frames"].append(bad)
    state = {"constraints": {"knowledge_scope": "selected_materials"},
             "retrieval": {"sources": SOURCES}}
    response = {"frames": [{**bad, "citation_support": [
        {**good["frames"][0]["citation_support"][0], "sentence_text":"堆是完全二叉树"}]}]}
    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as llm:
        llm.side_effect = _reply_in_scope(response)
        repaired = await _repair_material_citations_once(good, state)
    import json
    payload = json.loads(llm.await_args.kwargs["user_message"])
    assert [frame["frame_id"] for frame in payload["frames"]] == ["bad"]
    assert repaired["frames"][0] == good["frames"][0]
    assert check_material_citations(repaired, SOURCES, require_support=True)[1] == []


@pytest.mark.asyncio
async def test_repair_never_calls_model_without_selected_evidence():
    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as llm:
        dsl = _dsl("没有来源。")
        assert await _repair_material_citations_once(
            dsl, {"constraints": {"knowledge_scope": "selected_materials"},
                  "retrieval": {"sources": []}},
        ) is dsl
    llm.assert_not_awaited()


def test_unverified_material_frame_is_replaced_and_not_reflected():
    state = {"constraints": {"knowledge_scope": "selected_materials"},
             "retrieval": {"sources": SOURCES}}
    blocked = _apply_material_citation_gate(_dsl("自拟45的插入过程【E2】。"), state)
    assert blocked["citation_audit"]["status"] == "unverified"
    assert blocked["frames"][0]["visual_objects"] == []
    assert blocked["assets"] == []
    assert "引用待核验" in blocked["frames"][0]["title"]
    assert needs_reflection({**state, "dsl": blocked, "quality_report": {"is_blocking": True}}) is False


def test_open_mode_is_not_changed_by_selected_material_gate():
    dsl = _dsl("普通开放讲解。")
    assert _apply_material_citation_gate(dsl, {"constraints": {}, "retrieval": {"sources": SOURCES}}) is dsl


@pytest.mark.parametrize(("claim", "quote", "extra", "expected"), [
    ("空间为Θ(n+m)", "The space cost is 1 2 1 2", "Runtime is Θ(n+m).", "unsupported_asymptotic_bound"),
    ("无向图每边出现两次", "Each edge appears twice if G", " is undirected.", "incomplete_condition_quote"),
    ("使用3个槽位", "Use a fixed array.", "There are 3 nodes in the example.", "unsupported_number"),
])
def test_quote_cannot_borrow_numbers_or_conditions_from_the_rest_of_a_page(claim, quote, extra, expected):
    source = {**SOURCES[0], "content": quote + extra}
    dsl = _dsl(claim + "【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1", "quote": quote}]
    _, issues = check_material_citations(dsl, [source], require_support=True)
    assert f"frame_0:sentence_0:{expected}" in issues


def test_animation_numbers_cannot_be_deleted_to_create_a_quote():
    source = {**SOURCES[0], "content": "swapped := false for j := 1 to n - 1\n2\n3\n1\nif A[j] > A[j+1]\nSwap(A[j], A[j+1]) swapped := true"}
    dsl = _dsl("用 swapped 标志记录本轮是否交换【E1】。")
    dsl["citation_support"] = []
    frame = dsl["frames"][0]
    frame["citation_support"] = [{"sentence": 1, "tag": "E1", "quote":
        "swapped := false for j := 1 to n - 1\nif A[j] > A[j+1]\nSwap(A[j], A[j+1]) swapped := true"}]
    _, issues = check_material_citations(dsl, [source], require_support=True)
    assert "frame_0:sentence_0:unsupported_quote" in issues
    # Copying the entire continuous span is permitted; source contents are
    # neither silently cleaned nor replaced by reconstructed pseudocode.
    frame["citation_support"][0]["quote"] = source["content"]
    _, issues = check_material_citations(dsl, [source], require_support=True)
    assert issues == []


@pytest.mark.parametrize("claim,quote,expected", [
    ("BST查找从根x开始比较", "Given a BST root x and key k, find an element?", "missing_search_comparison_in_quote"),
    ("给定BST的根x，若x.key=k则返回x", "If x.key = k then return and we are done!", "missing_search_root_in_quote"),
    ("BST查找若x.key=k则返回x", "If x.key = k then return and we are done!", "missing_search_return_operand_in_quote"),
    ("BST查找若x.key=k则返回x", "If x.key = k then return y and we are done!", "missing_search_return_operand_in_quote"),
])
def test_search_quote_cannot_borrow_operation_parts_from_page(claim, quote, expected):
    source = {**SOURCES[0], "content": "Given a BST root x; compare x.key = k then return x.\n" + quote}
    dsl = _dsl(claim + "【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence":1, "tag":"E1", "quote":quote}]
    _, issues = check_material_citations(dsl, [source], require_support=True)
    assert f"frame_0:sentence_0:{expected}" in issues


@pytest.mark.parametrize("quote", [
    "Given a BST root x, compare x.key = k then return x.",
    "Given a BST root x, compare x.key = k then return and we are done!\nx",
    "给定BST的根x，比较x.key=k，返回x。",
])
def test_complete_search_quotes_accept_literal_operand_layout(quote):
    source = {**SOURCES[0], "content":quote}
    dsl = _dsl("BST查找从根x比较，相等时返回x【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence":1, "tag":"E1", "quote":quote}]
    _, issues = check_material_citations(dsl, [source], require_support=True)
    assert issues == []


_CUT_THEOREM = ("Theorem [Cut Property] Assume A is included in the edge set of some MST. "
                "Let a cut respecting A be given. If (u,v) is a light edge crossing the cut, "
                "then (u,v) is safe for A.")
_CUT_COMPLETE_CLAIM = "若A包含于某棵MST且割尊重A，(u,v)为跨割轻边，则(u,v)对A安全"


@pytest.mark.parametrize("claim,quote,expected", [
    ("若割尊重A且(u,v)是跨割轻边，则(u,v)对A安全", _CUT_THEOREM, "missing_mst_subset_assumption"),
    ("若A包含于某棵MST且(u,v)是跨割轻边，则(u,v)对A安全", _CUT_THEOREM, "missing_cut_respect_assumption"),
    (_CUT_COMPLETE_CLAIM, "If (u,v) is a light edge crossing the cut, then (u,v) is safe for A.", "missing_mst_subset_premise_in_quote"),
    (_CUT_COMPLETE_CLAIM, "If (u,v) is a light edge crossing the cut, then (u,v) is safe for A.", "missing_cut_respect_premise_in_quote"),
    ("若A包含于某棵MST且割不尊重A，(u,v)为跨割轻边，则对A安全", _CUT_THEOREM, "missing_cut_respect_assumption"),
    ("因此(u,v)对A安全", _CUT_THEOREM, "missing_mst_subset_assumption"),
    ("因此(u,v)对A安全", _CUT_THEOREM, "missing_cut_respect_assumption"),
    ("因此(u,v)对A安全", _CUT_THEOREM, "missing_crossing_light_edge_assumption"),
    ("若A包含于某棵MST且割没有尊重A，(u,v)为跨割轻边，则对A安全", _CUT_THEOREM, "missing_cut_respect_assumption"),
])
def test_cut_safety_cannot_omit_or_borrow_theorem_premises(claim, quote, expected):
    source = {**SOURCES[0], "content":_CUT_THEOREM}
    dsl = _dsl(claim + "【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence":1, "tag":"E1", "quote":quote}]
    _, issues = check_material_citations(dsl, [source], require_support=True)
    assert f"frame_0:sentence_0:{expected}" in issues


@pytest.mark.parametrize("content", [
    _CUT_THEOREM,
    "Theorem [Cut Property] Assume be any cut respecting A (u,v). If is included in "
    "the edge set of some MST, let A is a light edge crossing the cut, then (u,v) is safe for A.",
])
def test_complete_cut_safety_claim_and_literal_quote_are_accepted(content):
    source = {**SOURCES[0], "content":content}
    dsl = _dsl(_CUT_COMPLETE_CLAIM + "【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence":1, "tag":"E1", "quote":content}]
    _, issues = check_material_citations(dsl, [source], require_support=True)
    assert issues == []


def test_cut_definition_is_not_forced_to_assert_safety_theorem():
    source = {**SOURCES[0], "content":_CUT_THEOREM}
    dsl = _dsl("课件用light edge表示跨割轻边【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence":1, "tag":"E1", "quote":_CUT_THEOREM}]
    _, issues = check_material_citations(dsl, [source], require_support=True)
    assert issues == []


@pytest.mark.parametrize("premise", [
    "A被某棵最小生成树的边集包含", "A 被某棵 MST 的边集包含",
    "A被某棵最小生成树的边集不包含", "A被某棵MST未包含", "A不被某棵MST包含",
])
def test_passive_mst_subset_wording_keeps_negation_fail_closed(premise):
    source = {**SOURCES[0], "content": _CUT_THEOREM}
    claim = f"假设{premise}且割尊重A，若(u,v)是跨割轻边则(u,v)对A安全"
    dsl = _dsl(claim + "【E1】。")
    dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1", "quote": _CUT_THEOREM}]
    _, issues = check_material_citations(dsl, [source], require_support=True)
    if "不" in premise or "未" in premise:
        assert any("missing_mst_subset_assumption" in issue for issue in issues)
    else:
        assert issues == []


def test_passive_mst_and_cut_premises_can_coalesce_from_same_explicit_quote():
    source = {**SOURCES[0], "content": _CUT_THEOREM}
    claims = ["假设A被某棵最小生成树的边集包含且(S,V−S)是任意尊重A的割",
              "若(u,v)是跨越该割的轻边则(u,v)对A是安全的"]
    proofs = [{"sentence": n, "sentence_text": text, "tag": "E1",
               "quote_id": quote_choices(source)[0]["quote_id"]} for n, text in enumerate(claims, 1)]
    merged = coalesce_cut_premise_proofs(proofs, [source])
    assert len(merged) == 1
    dsl = _dsl(compose_supported_sentences(merged))
    dsl["frames"][0]["citation_support"] = merged
    assert check_material_citations(dsl, [source], require_support=True)[1] == []


def test_reversed_cut_respect_wording_does_not_accept_negated_premises():
    source = {**SOURCES[0], "content": _CUT_THEOREM}
    for respect in ("尊重A的割", "不尊重A的割", "未尊重A的割", "没有尊重A的割"):
        claim = f"假设A包含于某棵MST且给定{respect}，若(u,v)是跨割轻边则(u,v)对A安全"
        dsl = _dsl(claim + "【E1】。")
        dsl["frames"][0]["citation_support"] = [{"sentence": 1, "tag": "E1", "quote": _CUT_THEOREM}]
        _, issues = check_material_citations(dsl, [source], require_support=True)
        if respect == "尊重A的割":
            assert issues == []
        else:
            assert any("missing_cut_respect_assumption" in issue for issue in issues)


@pytest.mark.parametrize("mode", ["same_quote", "different_source", "literal_quote", "negated"])
def test_cut_premise_coalescing_never_borrows_another_evidence_context(mode):
    sources = [{**SOURCES[0], "content":_CUT_THEOREM}, {**SOURCES[1], "content":_CUT_THEOREM}]
    first = "设A是某棵最小生成树边集的子集" if mode != "negated" else "设A不是某棵最小生成树边集的子集"
    second = "若割尊重A且(u,v)是跨割轻边则(u,v)对A安全"
    proofs = [{"sentence":1,"sentence_text":first,"tag":"E1","quote_id":quote_choices(sources[0])[0]["quote_id"]},
              {"sentence":2,"sentence_text":second,"tag":"E1","quote_id":quote_choices(sources[0])[0]["quote_id"]}]
    if mode == "different_source":
        proofs[1].update(tag="E2",quote_id=quote_choices(sources[1])[0]["quote_id"])
    if mode == "literal_quote":
        for proof in proofs:
            proof.pop("quote_id")
            proof["quote"] = _CUT_THEOREM
    merged = coalesce_cut_premise_proofs(proofs,sources)
    assert len(proofs) == 2  # Never mutate the model response or saved proof.
    if mode == "same_quote":
        assert len(merged) == 1 and merged[0]["sentence"] == 1
        assert merged[0]["sentence_text"] == first + "，" + second
        dsl = _dsl(compose_supported_sentences(merged))
        dsl["frames"][0]["citation_support"] = merged
        assert check_material_citations(dsl,sources,require_support=True)[1] == []
    else:
        assert merged == proofs


@pytest.mark.parametrize("mode", ["complete", "missing", "unrelated", "different_quote", "negated"])
def test_cut_three_claim_chain_only_merges_explicit_useful_premises(mode):
    source = {**SOURCES[0], "content": _CUT_THEOREM}
    claims = ["假设A包含于某棵MST", "设(S,V−S)是任意尊重A的割", "若(u,v)是跨割轻边则(u,v)对A安全"]
    if mode == "missing":
        claims.pop(1)
    if mode == "unrelated":
        claims[0] = "这是图的定义"
    if mode == "negated":
        claims[0] = "假设A不包含于某棵MST"
    proofs = [{"sentence": n, "sentence_text": text, "tag": "E1",
               "quote_id": quote_choices(source)[0]["quote_id"]} for n, text in enumerate(claims, 1)]
    if mode == "different_quote":
        proofs[1]["quote_id"] = "Q" + "f" * 64
    original = deepcopy(proofs)
    merged = coalesce_cut_premise_proofs(proofs, [source])
    assert proofs == original
    if mode == "complete":
        assert len(merged) == 1
        assert merged[0]["sentence_text"] == "，".join(claims)
        dsl = _dsl(compose_supported_sentences(merged))
        dsl["frames"][0]["citation_support"] = merged
        assert check_material_citations(dsl, [source], require_support=True)[1] == []
    else:
        assert merged == proofs


def test_rejected_claim_clears_user_visible_graph_but_keeps_internal_retrieval():
    dsl = _dsl("自拟45的插入过程【E2】。")
    dsl["knowledge_graph"] = {"concepts": [{"name": "unsupported concept"}],
                              "edges": [{"source": "a", "target": "b"}], "sources": SOURCES}
    state = {"constraints": {"knowledge_scope": "selected_materials"},
             "retrieval": {"sources": SOURCES}}
    blocked = _apply_material_citation_gate(dsl, state)
    assert blocked["knowledge_graph"] == {"concepts": [], "edges": [], "sources": [],
                                          "evidence_status": "citation_unverified"}
    assert state["retrieval"]["sources"] == SOURCES
    assert dsl["knowledge_graph"]["sources"] == SOURCES
    assert blocked["citation_audit"]["issue_codes"]
    assert not blocked["frames"][0].get("citation_refs")


def test_already_rejected_boundary_cannot_retain_candidate_graph_sources():
    state = {"constraints": {"knowledge_scope": "selected_materials"}, "retrieval": {}}
    boundary = {"frames": [{"narration": "请补充资料。", "state_snapshot": {
        "evidence_status": "citation_unverified"}}],
        "knowledge_graph": {"concepts": [{"name": "claim"}], "sources": SOURCES},
        "citation_audit": {"status": "unverified", "issue_codes": ["wrong_page"]}}
    cleaned = _apply_material_citation_gate(boundary, state)
    assert not cleaned["knowledge_graph"]["sources"]
    assert not cleaned["knowledge_graph"]["concepts"]
    assert cleaned["citation_audit"]["issue_codes"] == boundary["citation_audit"]["issue_codes"]
    assert cleaned["citation_audit"]["status"] == "unverified"
    assert cleaned["citation_audit"]["semantic_entailment_verified"] is False
    assert boundary["knowledge_graph"]["sources"] == SOURCES
    assert _apply_material_citation_gate(cleaned, state) == cleaned


def test_scoped_regeneration_checks_only_new_frames_and_keeps_old_citations():
    dsl = _dsl("堆是完全二叉树【E1】。")
    dsl["frames"].insert(0, {
        "frame_id": "f_000", "title": "旧帧", "narration": "旧版已核验文本（《课件》第2页）。",
        "visual_objects": [], "state_snapshot": {},
    })
    checked, issues = check_material_citations(
        dsl, SOURCES, render=True, frame_ids={"f_001"},
    )
    assert issues == []
    assert checked["frames"][0]["narration"] == dsl["frames"][0]["narration"]
    assert "《5.堆.pdf》第3页" in checked["frames"][1]["narration"]


@pytest.mark.asyncio
async def test_active_read_keeps_refs_only_while_editable_narration_is_unchanged():
    stored = {"frame_id": "f_001", "narration": "堆是完全二叉树（《5.堆.pdf》第3页）。",
              "citation_refs": [{"chunk_id": "heap-p3", "locator": "page:3"}],
              "citation_support": [{"sentence": 1, "tag": "E1", "quote": "堆是完全二叉树。"}],
              "sentence_citation_refs": [{"sentence": 1, "chunk_id": "heap-p3", "quote": "堆是完全二叉树。"}]}
    project = SimpleNamespace(id=uuid.uuid4(), dsl_snapshot={"frames": [stored]})
    row = SimpleNamespace(
        frame_id="f_001", title="堆", learning_goal="", narration=stored["narration"],
        visual_objects=[], state_snapshot={}, animations=[], interaction_hooks=[],
        checks=[], quality_status="ok", is_locked=False,
    )
    query = MagicMock()
    query.scalars.return_value.all.return_value = [row]
    session = MagicMock(execute=AsyncMock(return_value=query))
    current = await load_canonical_project_dsl(project, session)
    assert current["frames"][0]["citation_refs"] == stored["citation_refs"]
    assert current["frames"][0]["sentence_citation_refs"] == stored["sentence_citation_refs"]
    assert current["frames"][0]["citation_support"] == stored["citation_support"]
    row.narration = "人工编辑后的句子。"
    edited = await load_canonical_project_dsl(project, session)
    assert "citation_refs" not in edited["frames"][0]
    assert "sentence_citation_refs" not in edited["frames"][0]
    assert "citation_support" not in edited["frames"][0]
    assert edited["citation_audit"]["status"] == "stale_after_frame_edit"
