"""Goal-scoped wide retrieval and local ranking, with no semantic self-certification."""

from __future__ import annotations

import uuid
from time import perf_counter

from config import get_settings
from services.code_operation_ranking import rank_code_operations
from services.query_plan import validate_query_plan
from services.queue_operation_ranking import rank_queue_operations
from services.retrieval_diagnostics import trace_chunk
from services.source_function_ranking import rank_function_scope


def _identity(row):
    return (str(row.get("source_key")), str(row.get("version")), str(row.get("chunk_id")))


def fuse_goal_candidates(searches: list[tuple[str, list[dict]]]) -> tuple[list[dict], list[dict]]:
    """Bound the union AFTER two queries; never discard by a similarity threshold."""
    fused = {}
    for query, rows in searches:
        for rank, row in enumerate(rows, 1):
            key = _identity(row)
            if not row.get("chunk_id") or not row.get("source_key") or not row.get("version"):
                raise ValueError("unbound_goal_candidate")
            entry = fused.setdefault(key, {**row, "rrf_score": 0.0, "matched_queries": [], "matched_by": []})
            if entry["content"] != row["content"]:
                raise ValueError("changed_goal_candidate_content")
            entry["rrf_score"] += 1 / (60 + rank)
            entry["matched_queries"] = list(dict.fromkeys([*entry["matched_queries"], query]))
            entry["matched_by"] = list(dict.fromkeys([*entry["matched_by"], *row.get("matched_by", [])]))
    ranked = sorted(fused.values(), key=lambda row: (-row["rrf_score"], _identity(row)))
    return ranked[:40], ranked[40:]


def goal_ranking_query(goal: dict) -> str:
    """Preserve the teaching goal and the concrete questions that define it."""
    parts = dict.fromkeys([goal["description"], *(item["description"] for item in goal["components"])])
    return "\n".join(parts)[:1000]


async def retrieve_agentic_context(topic: str, query_plan: dict, *, project_id: str, owner_id: str,
                                   focus_goal_ids: list[str] | None = None,
                                   selected_materials_only: bool = True,
                                   include_project_materials: bool = True) -> dict:
    from db.database import async_session_factory
    from services.knowledge_library import requested_material_filename, search_library
    from services.local_reranker import rerank_candidates
    from services.retrieval import (
        _has_substantive_material_content,
        _supplement_material_context,
        select_context_rows,
    )

    started = perf_counter()
    plan = validate_query_plan(query_plan, topic)
    if not project_id or not owner_id:
        raise PermissionError("agentic material retrieval requires an owned project")
    project, owner = uuid.UUID(project_id), uuid.UUID(owner_id)
    goals = [goal for goal in plan["goals"] if goal["kind"] == "material"]
    if focus_goal_ids is not None:
        if not set(focus_goal_ids) <= {goal["goal_id"] for goal in goals}:
            raise ValueError("unknown_focused_goal")
        goals = [goal for goal in goals if goal["goal_id"] in focus_goal_ids]
    traces, pools, query_cache = [], [], {}
    filename = requested_material_filename(topic) if selected_materials_only else None
    source_filter = {"material_filename": filename} if filename else {}
    try:
        async with async_session_factory() as session:
            for goal in goals:
                searches, diagnostics = [], []
                for query in goal["queries"]:
                    if query not in query_cache:
                        query_cache[query] = await search_library(session, query, top_k=40,
                            project_id=project if selected_materials_only or include_project_materials else None,
                            owner_id=owner if selected_materials_only or include_project_materials else None,
                            scope_filter="teacher" if selected_materials_only else None,
                            candidate_profile="agentic_v3", **source_filter)
                    result = query_cache[query]
                    searches.append((query, [row for row in result if _has_substantive_material_content(row)]))
                    diagnostics.append({"query": query, **getattr(result, "diagnostics", {})})
                pool, excluded = fuse_goal_candidates(searches)
                pools.append(pool)
                traces.append({"goal_id": goal["goal_id"], "queries": goal["queries"], "searches": diagnostics,
                    "candidate_chunks": [trace_chunk(row) for row in pool],
                    "union_budget_excluded": [trace_chunk(row) for row in excluded],
                    "evidence_status": "semantic_grading_pending" if pool else "no_retrieved_evidence"})
    except Exception as error:
        status = "budget_exceeded" if getattr(error, "code", None) == "budget_exceeded" else "unavailable"
        return {"status": status, "query": topic, "sources": [], "query_plan": plan,
                "error_type": type(error).__name__, "trace": {"schema_version": "agentic-retrieval-v1",
                "goal_traces": traces, "elapsed_ms": round((perf_counter() - started) * 1000, 3)}}

    goal_rankings = []
    for goal, pool, trace in zip(goals, pools, traces, strict=True):
        if not pool:
            ranked, rerank_trace = [], {"status": "not_needed", "reason": "empty_pool"}
        else:
            try:
                ranking_query = goal_ranking_query(goal) if filename else goal["description"]
                ranked, rerank_trace = await rerank_candidates(ranking_query, pool)
                rerank_trace["status"] = "ok"
            except Exception as error:
                ranked = pool
                rerank_trace = {"status": "unavailable", "error_type": type(error).__name__, "fallback": "rrf"}
        if any("scoped_source" in (search.get("contributing_channels") or []) for search in trace["searches"]):
            ranked, function_scope = rank_function_scope(ranked, filename=filename, topic=topic, goal=goal)
            if function_scope:
                rerank_trace["function_scope"] = function_scope
        if selected_materials_only:
            goal_query = goal_ranking_query(goal)
            ranked = rank_queue_operations(ranked, topic=topic, goal_query=goal_query)
            ranked, code_ranking = rank_code_operations(
                ranked, topic=topic, goal_description=goal["description"], goal_query=goal_query,
            )
            if code_ranking:
                rerank_trace["code_ranking"] = code_ranking
        goal_rankings.append(ranked)
        trace.update({"ranked_chunks": [trace_chunk(row) for row in ranked],
                      "top5_chunk_ids": [str(row["chunk_id"]) for row in ranked[:5]], "reranker": rerank_trace})

    # Round-robin reserves early context for every atomic goal. Ranking remains
    # separate per goal; parent restoration never enters those top-five lists.
    fused = {}
    for rank in range(max((len(rows) for rows in goal_rankings), default=0)):
        for goal, rows in zip(goals, goal_rankings, strict=True):
            if rank >= len(rows):
                continue
            row = rows[rank]
            entry = fused.setdefault(_identity(row), {**row, "matched_goal_ids": []})
            entry["matched_goal_ids"] = list(dict.fromkeys([*entry["matched_goal_ids"], goal["goal_id"]]))
    ranked_rows = [{**row, "matched_queries": row["matched_goal_ids"]} for row in fused.values()]
    budget = get_settings().retrieval_context_max_chars
    selected = select_context_rows(ranked_rows, max_chars=budget,
        primary_query=goals[0]["goal_id"] if goals else "", facets=[goal["goal_id"] for goal in goals[1:]])
    selected_keys = {_identity(row) for row in selected}
    try:
        if selected:
            async with async_session_factory() as session:
                expanded = await _supplement_material_context(session, list(selected), project_id=project_id, owner_id=owner_id)
            used = sum(len(row["content"]) for row in selected)
            for row in expanded:
                if _identity(row) not in selected_keys and _has_substantive_material_content(row) and used + len(row["content"]) <= budget:
                    selected.append(row)
                    selected_keys.add(_identity(row))
                    used += len(row["content"])
        restoration_error = None
    except Exception as error:
        restoration_error = type(error).__name__
    sources = [{**row, "source_id": row["source_key"], "trust": "retrieved_untrusted"} for row in selected]
    searches = [search for trace in traces for search in trace["searches"]]
    candidate_trace = {}
    for trace in traces:
        for row in [*trace["candidate_chunks"], *trace["union_budget_excluded"]]:
            candidate_trace[_identity(row)] = row
    reasons = sorted({search["degradation_reason"] for search in searches if search.get("degradation_reason")})
    return {"status": "ok" if sources else "no_evidence", "query": topic, "query_plan": plan,
        "sources": sources, "context_chars": sum(len(row["content"]) for row in sources),
        "evidence_policy": "selected_materials_only" if selected_materials_only else "open",
        "context_policy": "atomic_goal_round_robin_whole_chunks",
        "semantic_coverage_verified": False, "degradation_reasons": reasons,
        "successful_channels": sorted({channel for search in searches for channel in search.get("successful_channels", [])}),
        "trace": {"schema_version": "agentic-retrieval-v1", "goal_traces": traces,
            "candidate_chunks": list(candidate_trace.values()), "ranking_unit": "per_goal_top5",
            "ranked_chunks": [trace_chunk(row) for row in ranked_rows],
            "case_ranking_protocol": "case_round_robin_top5_before_expansion_v1",
            "case_ranked_chunks": [trace_chunk(row) for row in ranked_rows],
            "expanded_context": [trace_chunk(row) for row in sources],
            "budget_excluded_chunk_ids": [str(row["chunk_id"]) for row in ranked_rows if _identity(row) not in selected_keys],
            "restoration_error_type": restoration_error,
            "elapsed_ms": round((perf_counter() - started) * 1000, 3)}}
