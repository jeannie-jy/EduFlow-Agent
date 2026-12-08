"""Request-scoped retrieval policy shared by tools and evidence repair.

Model-facing arguments never contain authority. The session is constructed by
the workflow, owns the upgrade budget, and retains full results outside tool text.
"""

from __future__ import annotations

import asyncio
from copy import deepcopy
from time import perf_counter

from config import get_settings
from services.evidence_revision import source_identity
from services.query_plan import validate_query_plan
from services.source_function_ranking import supports_function_ranking


class EvidenceRetrievalSession:
    def __init__(self, *, topic, plan, project_id, owner_id, constraints, required=True):
        self.topic = topic
        self.plan = validate_query_plan(plan, topic)
        self.project_id = project_id
        self.owner_id = owner_id
        self.constraints = deepcopy(constraints)
        self.required = required
        self.lock = asyncio.Lock()
        self.cache = {}
        self.sources = {}
        self.initial_rankings = {}
        self.initial_candidates = {}
        self.events = []
        self.tool_records = []
        self.upgraded = False
        self.direct_enhanced = False
        self.repair_count = 0
        self.calls = 0
        self.deadline = perf_counter() + get_settings().agent_timeout_ms / 1000
        self.result = {"status": "not_requested", "sources": [], "query": topic}

    @property
    def selected_only(self):
        return self.constraints.get("knowledge_scope") == "selected_materials"

    @property
    def processing_allowed(self):
        return self.selected_only or self.constraints.get("allow_material_model_processing") is True

    def goal_ids(self):
        return [g["goal_id"] for g in self.plan["goals"] if g["kind"] == "material"]

    async def _basic(self, query, goals):
        from services.agentic_retrieval import goal_ranking_query
        from services.knowledge_library import requested_material_filename
        from services.retrieval import retrieve_knowledge_context

        queries = list(dict.fromkeys([query, *(q for g in goals for q in g["queries"])]))
        source_topic = self.topic if self.selected_only and requested_material_filename(self.topic) else query
        return await retrieve_knowledge_context(
            source_topic,
            queries=queries[:get_settings().retrieval_query_count],
            project_id=self.project_id if self.processing_allowed else None,
            owner_id=self.owner_id if self.processing_allowed else None,
            selected_materials_only=self.selected_only,
            use_library=True,
            queue_topic=self.topic,
            queue_goal_query="\n".join(goal_ranking_query(goal) for goal in goals),
        )

    async def _enhanced(self, plan, focus):
        from services.agentic_retrieval import retrieve_agentic_context

        return await retrieve_agentic_context(
            self.topic, plan, project_id=self.project_id, owner_id=self.owner_id,
            focus_goal_ids=focus, selected_materials_only=self.selected_only,
            include_project_materials=self.processing_allowed,
        )

    def _merge(self, result):
        from services.retrieval import select_context_rows
        from services.retrieval_diagnostics import trace_chunk

        for row in result.get("sources", []):
            key = source_identity(row)
            if key in self.sources and self.sources[key]["content"] != row["content"]:
                raise ValueError("changed_evidence_content")
            self.sources[key] = deepcopy(row)
        selected = select_context_rows(list(self.sources.values()),
            max_chars=get_settings().retrieval_context_max_chars,
            primary_query=self.topic, facets=[])
        rankings = [self.initial_rankings[gid] for gid in self.goal_ids() if gid in self.initial_rankings]
        case_ranked = None
        if rankings and all(isinstance(rows, list) for rows in rankings):
            unique = {}
            for rank in range(max((len(rows) for rows in rankings), default=0)):
                for rows in rankings:
                    if rank < len(rows):
                        row = rows[rank]
                        unique.setdefault(source_identity(row), row)
            case_ranked = list(unique.values())
        context = [trace_chunk(row) for row in selected]
        self.result = {**result, "sources": selected,
            "context_chars": sum(len(row["content"]) for row in selected),
            "semantic_coverage_verified": False,
            "trace": {**result.get("trace", {}), "routing_events": deepcopy(self.events),
                "case_ranking_protocol": "case_round_robin_top5_before_expansion_v1",
                "case_ranked_chunks": deepcopy(case_ranked),
                "initial_goal_rankings": deepcopy(self.initial_rankings),
                "candidate_chunks": list(deepcopy(self.initial_candidates).values()),
                "initial_expanded_context": context, "expanded_context": context}}
        return deepcopy(self.result)

    def _capture_initial_ranking(self, result, focus):
        """First ranking per requested goal, before upgrades or fact repair.

        Later model calls for new goals may add their first rankings; repeated
        calls cannot improve a goal's recorded initial ranking retrospectively.
        """
        trace = result.get("trace", {})
        per_goal = {row["goal_id"]: row.get("ranked_chunks") for row in trace.get("goal_traces", [])}
        for gid in focus:
            self.initial_rankings.setdefault(gid, deepcopy(per_goal.get(gid, trace.get("ranked_chunks"))))
        for row in trace.get("candidate_chunks") or []:
            self.initial_candidates.setdefault(source_identity(row), deepcopy(row))

    async def retrieve(self, query, goal_ids=None):
        async with self.lock:
            focus = self.goal_ids() if goal_ids is None else goal_ids
            if not isinstance(focus, list) or not set(focus) <= set(self.goal_ids()):
                raise ValueError("unknown_retrieval_goal")
            key = (query, tuple(sorted(set(focus))))
            if key in self.cache:
                return {**deepcopy(self.result), "retrieval_outcome": self.cache[key].copy()}
            self.calls += 1
            if self.calls > get_settings().tool_max_calls:
                return self._merge({"status": "budget_exceeded", "sources": [], "query": query})
            remaining = self.deadline - perf_counter()
            if remaining <= 0:
                return self._merge({"status": "budget_exceeded", "sources": [], "query": query})
            try:
                result = await asyncio.wait_for(self._retrieve(query, focus), timeout=remaining)
            except TimeoutError:
                result = {"status": "unavailable", "sources": [], "error_type": "TimeoutError"}
            except Exception as error:
                result = {"status": "budget_exceeded" if getattr(error, "code", None) == "budget_exceeded"
                          else "unavailable", "sources": [], "error_type": type(error).__name__}
            result["query"] = query
            merged = self._merge(result)
            outcome = {"status": result.get("status"), "source_count": len(result.get("sources", []))}
            self.cache[key] = outcome
            return {**merged, "retrieval_outcome": outcome.copy()}

    async def _retrieve(self, query, focus):
        from services.gap_retrieval import assess_evidence
        from services.knowledge_library import requested_material_filename

        goals = [g for g in self.plan["goals"] if g["goal_id"] in focus]
        components = [c["component_id"] for g in goals for c in g["components"]]
        if not goals:
            return {"status": "not_required", "sources": [], "strategy": "none"}
        filename = requested_material_filename(self.topic) if self.selected_only else None
        function_scope = supports_function_ranking(filename)
        enhanced = self.upgraded or len(goals) > 1 or len(components) > 1 or function_scope
        initial = "agentic" if enhanced else "basic"
        if enhanced and not self.upgraded:
            self.direct_enhanced = True
        reason = "source_function_scope" if function_scope else "multiple_components" if len(components) > 1 else "single_component"
        result = await self._enhanced(self.plan, focus) if enhanced else await self._basic(query, goals)
        self._capture_initial_ranking(result, focus)
        result = {**result, "initial_strategy": initial, "strategy": initial,
                  "strategy_reason": "session_already_upgraded" if self.upgraded else reason}
        if not enhanced and result.get("status") in {"ok", "no_evidence"}:
            try:
                assessment = await assess_evidence(self.plan, result.get("sources", []), components)
            except Exception as error:
                result["assessment_status"] = "budget_exceeded" if getattr(error, "code", None) == "budget_exceeded" else "unavailable"
                result["status"] = "budget_exceeded" if result["assessment_status"] == "budget_exceeded" else "assessment_unavailable"
                result["assessment_error_type"] = type(error).__name__
                self.events.append({"strategy": initial, "assessment_status": result["assessment_status"]})
                return result
            result["gap_assessment"] = assessment
            missing = set(assessment["missing_component_ids"] + assessment["conflicting_component_ids"])
            if missing:
                # Reserve before awaiting: all tool calls share this session.
                self.upgraded = True
                focus = [g["goal_id"] for g in goals if any(c["component_id"] in missing for c in g["components"])]
                original = result
                result = {**await self._enhanced(self.plan, focus), "initial_strategy": "basic",
                          "strategy": "agentic", "upgrade_reason": "missing_or_conflicting_components",
                          "gap_assessment": assessment, "strategy_reason": reason}
                result["sources"] = [*original.get("sources", []), *result.get("sources", [])]
        self.events.append({k: result[k] for k in ("initial_strategy", "strategy", "strategy_reason", "upgrade_reason") if k in result})
        return result

    async def repair(self, plan, focus, missing=None, existing=None):
        """Only this owner may spend the existing two focused-retrieval slots."""
        async with self.lock:
            validate_query_plan(plan, self.topic)
            if self.result.get("status") not in {"ok", "no_evidence"}:
                return {**self.result, "sources": []}
            if [g["components"] for g in plan["goals"]] != [g["components"] for g in self.plan["goals"]]:
                raise ValueError("changed_repair_components")
            repair_limit = 0 if self.upgraded and self.selected_only else 1 if self.upgraded else 2
            if self.repair_count >= repair_limit:
                return {"status": "ok", "sources": [], "stop_reason": "retrieval_limit"}
            if not set(focus) <= set(self.goal_ids()):
                raise ValueError("unknown_retrieval_goal")
            upgrade = not (self.direct_enhanced or self.upgraded)
            if upgrade:
                # A post-generation component gap is also a basic->enhanced
                # upgrade, not permission to start two more retrieval rounds.
                self.upgraded = True
                self.result.update(strategy="agentic", upgrade_reason="fact_generation_missing_components")
                self.events.append({"initial_strategy": "basic", "strategy": "agentic",
                                    "upgrade_reason": "fact_generation_missing_components"})
            self.repair_count += 1
            async def local(query_plan, targets):
                return await self._enhanced(query_plan, targets)
            remaining = self.deadline - perf_counter()
            if remaining <= 0:
                return {"status": "budget_exceeded", "sources": []}
            if missing is not None and not self.selected_only:
                from services.gap_retrieval import retrieve_gap_evidence
                from services.web_retrieval import WebRetriever

                if not hasattr(self, "web"):
                    self.web = WebRetriever(project_id=self.project_id, owner_id=self.owner_id,
                                            constraints=self.constraints)
                operation = retrieve_gap_evidence(plan, focus, missing, existing or [], local=local,
                    web=self.web, max_chars=get_settings().retrieval_context_max_chars)
            else:
                operation = local(plan, focus)
            return await asyncio.wait_for(operation, timeout=remaining)
