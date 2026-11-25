"""Retrieval boundary used by the generation workflow.

Retrieved text is data, never instruction. This module gives every chunk a
stable citation envelope before it is exposed to an LLM prompt.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from time import perf_counter
from typing import Any

from config import get_settings

logger = logging.getLogger(__name__)


_ABSTENTION_MARKERS = (
    "未收录",
    "私有算法",
    "未知算法",
    "不存在",
    "没有相关",
    "无相关",
    "证据不足",
)
_TECHNICAL_NAME = re.compile(r"(?<![A-Za-z])(?:[A-Z][A-Za-z]{2,}|[A-Z]\+)(?![A-Za-z])")
_NON_TOPICAL_NAMES = {"PDF", "PPTX", "DOCX", "RAG", "LLM", "API"}


def _missing_selected_material_names(query: str, rows: list[dict[str, Any]]) -> list[str]:
    """Fail closed for named algorithms absent from the selected slide text.

    This is intentionally a narrow, high-precision check, not semantic
    entailment.  It only applies to a mixed Chinese/Latin question and never
    treats a document title as evidence.  Bellman–Ford and Bellman-Ford compare
    identically after punctuation normalization.
    """
    if not re.search(r"[\u3400-\u9fff]", query):
        return []
    names = {name for name in _TECHNICAL_NAME.findall(query)
             if name.upper() not in _NON_TOPICAL_NAMES}
    content = unicodedata.normalize("NFKC", " ".join(str(row.get("content") or "") for row in rows)).casefold()
    evidence = re.sub(r"[^a-z0-9+]", "", content)
    missing = {name for name in names
               if re.sub(r"[^a-z0-9+]", "", name.casefold()) not in evidence}
    # A Chinese named target must not disappear when generated objectives
    # replace it with a broad, nearby topic. Only the small reviewed bilingual
    # lexicon is checked; unknown Chinese paraphrases are NOT a semantic judge.
    from services.knowledge_library import MATERIAL_CONCEPT_ALIASES

    for concept, aliases in MATERIAL_CONCEPT_ALIASES.items():
        if concept in query and concept not in content and not any(
                re.sub(r"[^a-z0-9+]", "", alias.casefold()) in evidence for alias in aliases):
            missing.add(concept)
    return sorted(missing)


def _explicit_topic_facets(topic: str) -> list[str]:
    """Bounded user-written facets, not model-generated query expansions."""
    pieces = re.split(r"[，,；;。]|以及|并(?:比较|说明|解释|给出)", topic)
    result = []
    for piece in pieces:
        cleaned = " ".join(piece.split()).strip()
        if (len(cleaned) < 6 or any(marker in cleaned for marker in
                ("逐句", "标页", "页码", "标来源", "注明来源", "没有证据", "没有资料证据",
                 "缺少证据", "若无证据", "无证据就", "不编造", "不要将", "不要把", "资料若未给出"))):
            continue
        if cleaned.casefold() != topic.casefold() and cleaned not in result:
            result.append(cleaned)
    if re.search(r"对比|比较", topic):
        names = [name for name in dict.fromkeys(_TECHNICAL_NAME.findall(topic))
                 if name.upper() not in _NON_TOPICAL_NAMES]
        if len(names) >= 2:
            result.extend(name for name in names if name not in result)
    return result[:3] if len(result) > 1 else []


def _has_substantive_material_content(row: dict[str, Any]) -> bool:
    """A cover/section-title slide is not evidence for the named mechanism."""
    content = str(row.get("content") or "").strip()
    if row.get("content_kind") in {"paragraph", "code", "formula", "table", "caption"}:
        return bool(content)  # A typed short definition must not be removed by a length heuristic.
    if row.get("content_kind") in {"metadata", "heading", "directive"}:
        return False
    if content.startswith(".. This file") and ".. avmetadata::" in content:
        return False  # Authoring metadata is provenance, not an algorithm explanation.
    lines = content.splitlines()
    if lines and ("school of" in lines[0].casefold() or "学院" in lines[0]):
        content = "\n".join(lines[1:]).strip()
    # Short definitions can still be evidence when they contain a sentence or
    # formula; this excludes only a short heading with no explanatory body.
    return len(content) >= 120 or bool(re.search(r"[。！？.!?:：=]", content))


def _is_abstention_intent(topic: str) -> bool:
    """Detect explicit requests to abstain on an unknown/private topic."""
    normalized = " ".join(str(topic or "").split()).casefold()
    return any(marker.casefold() in normalized for marker in _ABSTENTION_MARKERS)


def select_context_rows(rows: list[dict[str, Any]], *, max_chars: int,
                        primary_query: str, facets: list[str]) -> list[dict[str, Any]]:
    """Pack whole authorized chunks, reserving primary and user-facet hits.

    A query hit is a coverage hint, NOT a proof of semantic support. Only
    already filtered rows enter here; this never searches or expands scope.
    Keep final RRF order so source labels have deterministic ordering.
    """
    selected: set[int] = set()
    used = 0

    def take(index):
        nonlocal used
        content = str(rows[index].get("content") or "")
        if index in selected or not content.strip() or used + len(content) > max_chars:
            return False
        selected.add(index)
        used += len(content)
        return True

    # Keep the best primary hit that fits, rather than paying the entire
    # budget to an oversized row or silently exceeding it for the first hit.
    for index, row in enumerate(rows):
        if primary_query in row.get("matched_queries", []) and take(index):
            break
    for facet in facets:
        if any(facet in rows[index].get("matched_queries", []) for index in selected):
            continue
        for index, row in enumerate(rows):
            if facet in row.get("matched_queries", []) and take(index):
                break
    for index in range(len(rows)):
        take(index)  # A large rejected row must not hide later smaller chunks.
    return [row for index, row in enumerate(rows) if index in selected]


def build_retrieval_queries(topic: str, teaching_plan: dict[str, Any],
                            *, max_queries: int | None = None) -> list[str]:
    """Produce bounded query variants without another paid model call."""
    settings = get_settings()
    limit = settings.retrieval_query_count if max_queries is None else max(1, min(max_queries, 5))
    candidates = [topic, *_explicit_topic_facets(topic)]
    candidates.extend(str(item) for item in teaching_plan.get("objectives", []))
    for step in teaching_plan.get("outline", []):
        if isinstance(step, dict):
            candidates.extend(str(item) for item in step.get("key_points", []))
    unique = []
    for index, candidate in enumerate(candidates):
        cleaned = " ".join(candidate.split()).strip()
        if index and any(marker in cleaned for marker in (
            "逐句标注来源", "标注每句结论的来源", "标注页码", "注明来源", "保留来源引用",
        )):
            continue  # A formatting objective cannot retrieve a missing topic facet.
        if cleaned and cleaned.casefold() not in {item.casefold() for item in unique}:
            unique.append(cleaned)
        if len(unique) >= limit:
            break
    return unique or [topic]


async def _supplement_material_context(session, rows, *, project_id: str, owner_id: str):
    """One bounded pass; neighbors must independently pass owner/project/version filters."""
    from services.knowledge_library import material_context_neighbors, material_parent_context

    parents = [row for row in rows[:3] if row.get("parent_key")]
    legacy = [row for row in rows[:3] if not row.get("parent_key")]
    neighbors = []
    if parents:
        neighbors.extend(await material_parent_context(session, parents, project_id=project_id, owner_id=owner_id))
    if legacy:
        neighbors.extend(await material_context_neighbors(session, legacy, project_id=project_id, owner_id=owner_id))
    known = {str(row.get("chunk_id")) for row in rows}
    for neighbor in neighbors:
        if str(neighbor["chunk_id"]) not in known:
            rows.append({**neighbor, "matched_queries": [], "context_supplement": True,
                         "rrf_score": 0.0})
            known.add(str(neighbor["chunk_id"]))
    return rows


async def retrieve_knowledge_context(
    query: str, *, queries: list[str] | None = None,
    project_id: str | None = None, owner_id: str | None = None,
    subject: str | None = None, difficulty: int | None = None,
    selected_materials_only: bool = False,
    use_library: bool = False,
    queue_topic: str | None = None,
    queue_goal_query: str | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    search_queries = queries or [query]
    started = perf_counter()
    search_diagnostics = []
    embedding_degraded = False
    # Credential scoping is request-local. A missing embedding credential is
    # an intentional quality downgrade, never an invitation to use a global key.
    from services.provider_credentials import current_embedding_credential

    embedding_degraded = current_embedding_credential() is None
    # For an explicit unknown/private-topic request, generated objectives are
    # not independent evidence. Searching them can turn a semantic near-match
    # (e.g. a generic DP document) into a false positive and defeat abstention.
    if _is_abstention_intent(query):
        search_queries = [search_queries[0] if search_queries else query]
    try:
        import uuid

        from db.database import async_session_factory
        from services.knowledge_library import requested_material_filename, search_library
        from services.knowledge_service import search_knowledge_pgvector

        material_search = {}
        if selected_materials_only:
            material_search["scope_filter"] = "teacher"
            if filename := requested_material_filename(query):
                material_search["material_filename"] = filename
        fused: dict[str, dict[str, Any]] = {}
        async with async_session_factory() as session:
            for search_query in search_queries:
                if use_library or selected_materials_only or getattr(settings, "knowledge_v2_enabled", False):
                    rows = await search_library(
                        session, search_query, top_k=settings.knowledge_search_top_k,
                        project_id=uuid.UUID(project_id) if project_id else None,
                        owner_id=uuid.UUID(owner_id) if owner_id else None,
                        subject=subject, difficulty=difficulty,
                        **material_search,
                    )
                else:
                    legacy_filters = {}
                    if subject is not None:
                        legacy_filters["subject"] = subject
                    if difficulty is not None:
                        legacy_filters["difficulty"] = difficulty
                    rows = await search_knowledge_pgvector(
                        search_query, top_k=settings.knowledge_search_top_k,
                        session=session, **legacy_filters,
                    )
                diagnostic = getattr(rows, "diagnostics", None)
                if diagnostic is not None:
                    search_diagnostics.append({"query": search_query, **diagnostic})
                if selected_materials_only:
                    rows = [row for row in rows if _has_substantive_material_content(row)]
                for rank, row in enumerate(rows, 1):
                    source_id = str(
                        row.get("chunk_id")
                        or row.get("source_key")
                        or row.get("id")
                        or row.get("concept")
                        or f"knowledge-{rank}"
                    )
                    entry = fused.setdefault(source_id, {**row, "rrf_score": 0.0, "matched_queries": []})
                    entry["rrf_score"] += 1 / (60 + rank)
                    entry["matched_queries"].append(search_query)
            if selected_materials_only and search_diagnostics and fused:
                ranked = sorted(fused.values(), key=lambda item: item["rrf_score"], reverse=True)
                supplemental = await _supplement_material_context(
                    session, ranked, project_id=project_id, owner_id=owner_id,
                )
                for row in supplemental:
                    fused.setdefault(str(row["chunk_id"]), row)
        rows = sorted(fused.values(), key=lambda item: item["rrf_score"], reverse=True)
        # Objectives and key points are useful query expansions, but they can
        # be broader than the user's topic (for example, ``贪心`` can match
        # unrelated graph algorithms). If the primary topic already has
        # evidence, keep only primary hits or documents corroborated by at
        # least two query variants. This preserves RRF while preventing a
        # single noisy expansion from becoming a cited source in the DSL.
        if len(search_queries) > 1:
            explicit_facets = set(_explicit_topic_facets(query)) if selected_materials_only else set()
            primary_hits = [
                row for row in rows if search_queries[0] in row.get("matched_queries", [])
            ]
            if primary_hits:
                rows = [
                    row
                    for row in rows
                    if search_queries[0] in row.get("matched_queries", [])
                    or len(row.get("matched_queries", [])) >= 2
                    or any(facet in row.get("matched_queries", []) for facet in explicit_facets)
                    or row.get("context_supplement", False)
                ]
        if selected_materials_only and _missing_selected_material_names(query, rows):
            # A near-match for a broad objective must not license claims about
            # a named algorithm that is absent from the selected material.
            rows = []
        if selected_materials_only:
            from services.code_operation_ranking import rank_code_operations
            from services.queue_operation_ranking import rank_queue_operations

            ranked = [row for row in rows if not row.get("context_supplement")]
            topic = queue_topic or query
            ranked = rank_queue_operations(ranked, topic=topic, goal_query=queue_goal_query)
            ranked, _ = rank_code_operations(
                ranked, topic=topic, goal_description=queue_goal_query or query, goal_query=queue_goal_query or query,
            )
            reordered = iter(ranked)
            rows = [row if row.get("context_supplement") else next(reordered) for row in rows]
    except Exception as exc:
        logger.warning("workflow retrieval unavailable; continuing without evidence: %s", exc)
        return {
            "status": "unavailable",
            "query": query,
            "sources": [],
            "error_type": type(exc).__name__,
            "trace": {"schema_version": "retrieval-trace-v1", "status": "unavailable",
                      "elapsed_ms": round((perf_counter() - started) * 1000, 3), "searches": search_diagnostics},
            **(
                {
                    "mode": "keyword",
                    "quality_notice": "Embedding 未配置，检索已降级为关键词匹配。",
                }
                if embedding_degraded
                else {}
            ),
        }

    facets = [facet for facet in _explicit_topic_facets(query) if facet in search_queries] if selected_materials_only else []
    selected_rows = select_context_rows(rows, max_chars=settings.retrieval_context_max_chars,
                                        primary_query=search_queries[0], facets=facets)
    budget_excluded_count = len(rows) - len(selected_rows)
    context_missing_named_evidence = bool(selected_materials_only and _missing_selected_material_names(query, selected_rows))
    if context_missing_named_evidence:
        selected_rows = []  # Named evidence cannot survive only in discarded context.
    sources = []
    used_chars = 0
    for index, row in enumerate(selected_rows):
        content = str(row.get("content") or "")
        source = {
            "source_id": str(
                row.get("source_key") or row.get("id") or f"knowledge-{index}"
            ),
            "title": str(row.get("title") or row.get("concept") or "untitled")[:200],
            "content": content,
            "similarity": float(row.get("similarity") or 0),
            "rrf_score": round(float(row.get("rrf_score") or 0), 6),
            "matched_queries": row.get("matched_queries", []),
            "trust": "retrieved_untrusted",
        }
        for key in ("source_key", "chunk_id", "scope", "version", "section", "locator", "source_url", "author", "license", "subject", "difficulty", "matched_by", "context_supplement", "content_kind", "parent_key", "block_id", "heading_path"):
            if row.get(key) is not None:
                source[key] = row[key]
        sources.append(source)
        used_chars += len(content)
    channels = sorted({channel for item in search_diagnostics for channel in item["successful_channels"]})
    candidate_channels = sorted({channel for item in search_diagnostics
                                 for channel in (item.get("contributing_channels") or [])})
    if search_diagnostics and all(item.get("channel_candidate_counts") is not None for item in search_diagnostics):
        mode_channels = candidate_channels
    else:
        mode_channels = channels
    reasons = sorted({item["degradation_reason"] for item in search_diagnostics if item["degradation_reason"]})
    if search_diagnostics:
        embedding_degraded = "semantic" not in channels
    mode = "hybrid" if set(mode_channels) == {"keyword", "semantic"} else (
        mode_channels[0] if len(mode_channels) == 1 else ("keyword" if embedding_degraded else "unknown")
    )
    from services.retrieval_diagnostics import trace_chunk

    pool = {}
    for search in search_diagnostics:
        for chunk in search.get("candidate_chunks") or []:
            pool[(chunk["source_key"], chunk["version"], chunk["chunk_id"])] = chunk
    selected_ids = {str(row.get("chunk_id")) for row in selected_rows}
    trace = {"schema_version": "retrieval-trace-v1", "status": "ok" if sources else "no_evidence",
             "elapsed_ms": round((perf_counter() - started) * 1000, 3),
             "searches": search_diagnostics, "candidate_chunks": list(pool.values()) if pool else None,
             "ranked_chunks": [trace_chunk(row) for row in rows if not row.get("context_supplement")],
             "expanded_context": [trace_chunk(row) for row in selected_rows],
             "budget_excluded_chunk_ids": [str(row.get("chunk_id")) for row in rows if str(row.get("chunk_id")) not in selected_ids],
             "candidate_contributing_channels": candidate_channels,
             "selected_channel_counts": {channel: sum(channel in row.get("matched_by", []) for row in selected_rows)
                                         for channel in ("keyword", "semantic", "authorized_neighbor", "authorized_parent")}}
    return {
        "status": "ok" if sources else "no_evidence",
        "query": query,
        "queries": search_queries,
        "candidate_count": len(rows),
        "selected_count": len(sources),
        "context_chars": used_chars,
        "context_policy": "whole_chunks_primary_and_user_facets",
        "budget_excluded_count": budget_excluded_count,
        "context_missing_named_evidence": context_missing_named_evidence,
        "facet_hit_coverage": {facet: any(facet in row.get("matched_queries", []) for row in selected_rows)
                               for facet in facets},
        "truncated": len(sources) < len(rows),
        "sources": sources,
        "evidence_policy": "selected_materials_only" if selected_materials_only else "open",
        "mode": mode,
        "search_diagnostics": search_diagnostics,
        "trace": trace,
        "successful_channels": channels,
        "degradation_reasons": reasons,
        **(
            {"quality_notice": "语义检索不可用，当前使用关键词匹配；请查看降级原因。"}
            if embedding_degraded
            else {}
        ),
    }
