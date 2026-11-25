"""Versioned, permission-scoped knowledge indexing and hybrid retrieval."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from agents.llm_client import generate_embedding
from config import get_settings
from services.provider_credentials import current_embedding_credential
from services.retrieval_diagnostics import SearchResults

logger = logging.getLogger(__name__)
INDEX_EMBEDDING_MODEL = "text-embedding-v4"
INDEX_EMBEDDING_DIMENSION = 1024


def split_text(content: str, *, max_chars: int = 900, overlap: int = 100) -> list[dict[str, str]]:
    """Split a bounded text stream while retaining headings and stable offsets."""
    if max_chars <= overlap or overlap < 0:
        raise ValueError("max_chars must exceed overlap")
    normalized = "\n".join(line.rstrip() for line in content.splitlines()).strip()
    if not normalized:
        return []
    chunks: list[dict[str, str]] = []
    start = 0
    while start < len(normalized):
        end = min(start + max_chars, len(normalized))
        if end < len(normalized):
            boundary = normalized.rfind("\n", start + max_chars // 2, end)
            if boundary > start:
                end = boundary + 1
        part = normalized[start:end].strip()
        if part:
            chunks.append({"section": "", "locator": f"char:{start}-{end}", "content": part})
        if end == len(normalized):
            break
        start = max(start + 1, end - overlap)
    return chunks


def _vector_literal(values: list[float]) -> str:
    if len(values) != INDEX_EMBEDDING_DIMENSION:
        raise ValueError("knowledge embedding must have 1024 dimensions")
    return "[" + ",".join(str(float(value)) for value in values) + "]"


def _canonical_credential_available() -> bool:
    credential = current_embedding_credential()
    settings = get_settings()
    return (
        credential is not None
        and credential.model == INDEX_EMBEDDING_MODEL
        and settings.knowledge_embedding_model == INDEX_EMBEDDING_MODEL
        and settings.embedding_dimension == INDEX_EMBEDDING_DIMENSION
    )


def _teacher_page_shingles(content: str) -> set[str]:
    """Normalize whitespace/layout before comparing near-identical slide pages."""
    normalized = re.sub(r"[^\w\u3400-\u9fff]+", "", content.casefold())
    return {normalized[index:index + 4] for index in range(max(len(normalized) - 3, 0))}


def _diversify_teacher_pages(rows: list[dict[str, Any]], top_k: int) -> list[dict[str, Any]]:
    """Keep a repeated animation slide from occupying the whole context.

    Compare only chunks from the same material. Never merge pages or change
    their locators; a skipped page can still be returned for a different query.
    """
    chosen: list[dict[str, Any]] = []
    deferred: list[dict[str, Any]] = []
    signatures: dict[str, set[str]] = {}
    for row in rows:
        signature = _teacher_page_shingles(str(row["content"]))
        duplicate = False
        if len(signature) >= 8:
            for prior in chosen:
                if prior["source_key"] != row["source_key"]:
                    continue
                previous = signatures[str(prior["chunk_id"])]
                if len(previous) >= 8:
                    shared = len(signature & previous)
                    if (shared / len(signature | previous) >= 0.72
                            or shared / min(len(signature), len(previous)) >= 0.85):
                        duplicate = True
                        break
        if duplicate:
            deferred.append(row)
        else:
            chosen.append(row)
            signatures[str(row["chunk_id"])] = signature
        if len(chosen) >= top_k:
            break
    if len(chosen) < top_k:
        chosen.extend(deferred[:top_k - len(chosen)])
    return chosen[:top_k]


MATERIAL_CONCEPT_ALIASES = {
    "选择排序": ("selection sort", "selectionsort"),
    "满二叉树": ("full binary tree",),
    "完全二叉树": ("complete binary tree",),
    "完美二叉树": ("perfect binary tree",),
    "活动选择": ("activity-selection", "activity selection"),
    "并查集": ("disjoint-set", "disjointset", "union-find"),
    "二叉搜索树": ("binary search tree", "bst"),
    "前序遍历": ("preorder",),
    "后序遍历": ("postorder",),
    "中序遍历": ("inorder",),
    "路径压缩": ("path compression", "path-compression"),
    "拟阵交": ("matroid intersection",),
    "增广图": ("augmenting graph",),
    "红黑树": ("red-black tree", "red black tree"),
    "可持久化并查集": ("persistent union-find", "persistent disjoint", "persistent dsu"),
}


def _material_cross_language_terms(query: str) -> list[str]:
    """Add a few reviewed course-term equivalents to the lexical channel.

    Uploaded slides may be in English while the question is in Chinese. Keep
    these aliases scoped to material search, not general/unknown-topic search.
    They are search hints only; the returned page still has to contain evidence.
    """
    terms = []
    if "冒泡排序" in query:
        # Slides use both the prose name and the pseudocode identifier. The
        # topic itself must remain a candidate, not just its early-stop facet.
        terms.extend(("bubble sort", "bubblesort"))
    if "邻接矩阵" in query:
        terms.append("adjacency matrix")
    if "邻接表" in query:
        terms.append("adjacency list")
    if any(term in query for term in ("钢条切割", "切杆问题", "切割钢条")):
        terms.append("rod-cutting")
        if any(term in query for term in ("优化目标", "最大收入", "最大收益")):
            terms.append("maximum revenue")
        if any(term in query for term in ("切法", "切割方式")):
            terms.append("ways to cut")
    if any(term in query for term in ("没有交换", "无交换", "未发生交换")):
        terms.extend(("never swap", "no swap"))
    if any(term in query for term in ("运行时间", "时间复杂度")):
        terms.append("runtime")
    if "负环" in query:
        terms.append("negative cycle")
    for concept, aliases in MATERIAL_CONCEPT_ALIASES.items():
        if concept in query:
            terms.extend(aliases)
    if "查找" in query:
        terms.append("search")
    if "复杂度" in query or "最坏查找时间" in query:
        terms.append("complexity")
    if "活动选择" in query and "优化目标" in query:
        terms.append("maximum number of activities")
    if "交换论证" in query:
        terms.extend(("exchange argument", "feasible solution", "same size"))
    if "跨割轻边" in query:
        terms.append("light edge")
    if "尊重" in query and "割" in query:
        terms.append("respects")
    # User-written mechanism facets rank ahead of a repeated course/algorithm
    # name. This is bilingual vocabulary, never model-authored evidence.
    mechanism_terms = []
    early_stop = any(term in query for term in ("没有交换", "无交换", "未发生交换"))
    supported_topic = bool(re.search(r"\bBFS\b|Dijkstra|冒泡排序|bubble\s*sort|广度优先", query, re.I))
    for chinese, english in (
        ("相邻", "adjacent"), ("比较", "compar"), ("交换", "swap"), ("最大", "largest"),
        ("松弛", "relax"), ("最小", "minimum"), ("队列", "queue"), ("按层", "level"),
        ("初始化", "initial"), ("父节点", "parent"), ("父结点", "parent"),
    ):
        if supported_topic and chinese in query and not (chinese == "交换" and early_stop):
            mechanism_terms.append(english)
    return list(dict.fromkeys(terms + mechanism_terms if early_stop else mechanism_terms + terms))


async def index_source(
    session: AsyncSession,
    *,
    source_key: str,
    scope: str,
    title: str,
    version: str,
    chunks: list[dict[str, str]],
    subject: str | None = None,
    difficulty: int | None = None,
    metadata: dict[str, Any] | None = None,
    owner_id: uuid.UUID | None = None,
    material_id: uuid.UUID | None = None,
    source_url: str | None = None,
    source_type: str | None = None,
    author: str | None = None,
    license_name: str | None = None,
    allow_embedding: bool = False,
    publish: bool = False,
    review_status: str = "pending",
) -> dict[str, Any]:
    """Create one immutable source version; retries of the same content are no-ops.

    A new version never becomes visible until all chunks have been persisted.
    Callers control consent for outbound embedding and commit the transaction.
    """
    if scope not in {"builtin", "teacher", "external"}:
        raise ValueError("invalid knowledge scope")
    if scope == "teacher" and (owner_id is None or material_id is None):
        raise ValueError("teacher knowledge requires an owner and material")
    if not source_key or len(source_key) > 240 or not chunks:
        raise ValueError("source key and nonempty chunks are required")
    from services.material_indexing import validate_chunk_structure

    for chunk in chunks:
        validate_chunk_structure(chunk)
    if allow_embedding and not _canonical_credential_available():
        raise ValueError("the active embedding model does not match the knowledge index")
    digest = hashlib.sha256(
        json.dumps(chunks, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    row = (await session.execute(
        text("SELECT id, owner_id, scope FROM knowledge_sources WHERE source_key = :source_key"),
        {"source_key": source_key},
    )).mappings().first()
    if row is not None and (row["scope"] != scope or row["owner_id"] != owner_id):
        raise PermissionError("source key belongs to a different knowledge owner")
    source_id = row["id"] if row else uuid.uuid4()
    if row is None:
        await session.execute(text("""
            INSERT INTO knowledge_sources
                (id, source_key, scope, owner_id, material_id, title, subject, difficulty,
                 metadata, source_url, source_type, author, license, status)
            VALUES
                (:id, :source_key, :scope, :owner_id, :material_id, :title, :subject, :difficulty,
                 CAST(:metadata AS jsonb), :source_url, :source_type, :author, :license, 'draft')
        """), {
            "id": source_id, "source_key": source_key, "scope": scope,
            "owner_id": owner_id, "material_id": material_id, "title": title,
            "subject": subject, "difficulty": difficulty,
            "metadata": json.dumps(metadata or {}, ensure_ascii=False),
            "source_url": source_url, "source_type": source_type,
            "author": author, "license": license_name,
        })
    previous = (await session.execute(text("""
        SELECT id, checksum, is_current, embedding_model FROM knowledge_versions
        WHERE source_id = :source_id AND version = :version
    """), {"source_id": source_id, "version": version})).mappings().first()
    if previous is not None:
        if previous["checksum"] != digest:
            raise ValueError("a published version cannot be overwritten")
        if not allow_embedding or previous.get("embedding_model") == INDEX_EMBEDDING_MODEL:
            if publish and not previous["is_current"]:
                await publish_version(session, source_id=source_id, version_id=previous["id"])
            return {"source_id": str(source_id), "version_id": str(previous["id"]), "indexed": False}
    vectors: list[str | None] = []
    if allow_embedding:
        for chunk in chunks:
            heading = " / ".join(chunk.get("heading_path", []))
            index_text = f"{title}: {heading}\n{chunk['content']}" if heading else f"{title}: {chunk['content']}"
            vectors.append(_vector_literal(await generate_embedding(index_text, allow_retries=False)))
    else:
        vectors = [None] * len(chunks)
    if previous is not None:
        if allow_embedding:
            for ordinal, vector in enumerate(vectors):
                await session.execute(text("""
                    UPDATE knowledge_chunks SET embedding = CAST(:embedding AS vector)
                    WHERE version_id = :version_id AND ordinal = :ordinal AND embedding IS NULL
                """), {"embedding": vector, "version_id": previous["id"], "ordinal": ordinal})
            await session.execute(text("""
                UPDATE knowledge_versions SET embedding_model = :model, indexed_at = :indexed_at
                WHERE id = :version_id
            """), {"model": get_settings().knowledge_embedding_model,
                   "indexed_at": datetime.now(UTC), "version_id": previous["id"]})
        if publish and not previous["is_current"]:
            await publish_version(session, source_id=source_id, version_id=previous["id"])
        return {"source_id": str(source_id), "version_id": str(previous["id"]), "indexed": False}

    version_id = uuid.uuid4()
    await session.execute(text("""
        INSERT INTO knowledge_versions
            (id, source_id, version, checksum, embedding_model, is_current, review_status, indexed_at)
        VALUES
            (:id, :source_id, :version, :checksum, :model, false, :review_status, :indexed_at)
    """), {
        "id": version_id, "source_id": source_id, "version": version,
        "checksum": digest, "model": get_settings().knowledge_embedding_model if allow_embedding else None,
        "review_status": review_status, "indexed_at": datetime.now(UTC),
    })
    for ordinal, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
        await session.execute(text("""
            INSERT INTO knowledge_chunks
                (id, version_id, ordinal, section, locator, content, embedding, content_kind, parent_key, block_id, heading_path)
            VALUES
                (:id, :version_id, :ordinal, :section, :locator, :content, CAST(:embedding AS vector),
                 :content_kind, :parent_key, :block_id, CAST(:heading_path AS jsonb))
        """), {
            "id": uuid.uuid4(), "version_id": version_id, "ordinal": ordinal,
            "section": chunk.get("section", "")[:500],
            "locator": chunk.get("locator", "")[:100],
            "content": chunk["content"], "embedding": vector,
            "content_kind": chunk.get("content_kind", "legacy"), "parent_key": chunk.get("parent_key"),
            "block_id": chunk.get("block_id"), "heading_path": json.dumps(chunk.get("heading_path", []), ensure_ascii=False),
        })
    if publish:
        await publish_version(session, source_id=source_id, version_id=version_id)
    return {"source_id": str(source_id), "version_id": str(version_id), "indexed": True}


async def publish_version(
    session: AsyncSession, *, source_id: uuid.UUID, version_id: uuid.UUID
) -> None:
    """Atomically replace a current version after editorial or owner approval."""
    review = (await session.execute(text("""
        SELECT s.scope, v.review_status FROM knowledge_versions v
        JOIN knowledge_sources s ON s.id = v.source_id
        WHERE v.id = :version_id AND s.id = :source_id
    """), {"source_id": source_id, "version_id": version_id})).mappings().first()
    if review is None:
        raise ValueError("knowledge version not found")
    if review["scope"] != "teacher" and review["review_status"] not in {"approved", "legacy"}:
        raise PermissionError("editorial approval required before publishing")
    await session.execute(text("""
        UPDATE knowledge_versions SET is_current = false
        WHERE source_id = :source_id AND is_current
    """), {"source_id": source_id})
    result = await session.execute(text("""
        UPDATE knowledge_versions
        SET is_current = true, published_at = :published_at
        WHERE id = :version_id AND source_id = :source_id
    """), {"source_id": source_id, "version_id": version_id, "published_at": datetime.now(UTC)})
    if result.rowcount != 1:
        raise ValueError("knowledge version not found")
    await session.execute(text("""
        UPDATE knowledge_sources SET status = 'published', updated_at = :updated_at
        WHERE id = :source_id
    """), {"source_id": source_id, "updated_at": datetime.now(UTC)})


async def material_context_neighbors(session: AsyncSession, anchors: list[dict], *, project_id: str, owner_id: str) -> list[dict]:
    """Fetch at most six same/adjacent-page chunks, with SQL authorization before LIMIT."""
    if not project_id or not owner_id:
        raise PermissionError("material context requires an owned project")
    rows, seen = [], set()
    for anchor in anchors[:3]:
        result = await session.execute(text("""
            SELECT c.id AS chunk_id, s.source_key, s.title, c.content, c.section, c.locator,
                   v.version, s.scope, s.subject, s.difficulty, s.source_url, s.author, s.license
            FROM knowledge_chunks c
            JOIN knowledge_versions v ON v.id = c.version_id AND v.is_current
            JOIN knowledge_sources s ON s.id = v.source_id
            JOIN knowledge_chunks a ON a.version_id = v.id AND a.id = :anchor_id
            JOIN project_knowledge_sources pks ON pks.source_id = s.id AND pks.project_id = :project_id
            JOIN projects p ON p.id = pks.project_id AND p.owner_id = :owner_text
            WHERE s.scope = 'teacher' AND s.status = 'published' AND s.owner_id = :owner_id
              AND s.source_key = :source_key AND v.version = :version
              AND c.id != a.id AND ABS(c.ordinal - a.ordinal) <= 1
            ORDER BY ABS(c.ordinal - a.ordinal), c.ordinal, c.id LIMIT 2
        """), {"anchor_id": uuid.UUID(str(anchor["chunk_id"])), "project_id": uuid.UUID(project_id),
                "owner_id": uuid.UUID(owner_id), "owner_text": owner_id,
                "source_key": anchor["source_key"], "version": anchor["version"]})
        for row in result.mappings().all():
            if str(row["chunk_id"]) not in seen:
                rows.append({**dict(row), "chunk_id": str(row["chunk_id"]),
                             "source_id": row["source_key"], "similarity": 0.0,
                             "matched_by": ["authorized_neighbor"]})
                seen.add(str(row["chunk_id"]))
    return rows


async def material_parent_context(session: AsyncSession, anchors: list[dict], *, project_id: str, owner_id: str) -> list[dict]:
    """Recover nearest siblings inside an authorized/current parent; never merge quotes."""
    if not project_id or not owner_id:
        raise PermissionError("parent context requires an owned project")
    rows, seen = [], set()
    for anchor in anchors[:3]:
        if not anchor.get("parent_key"):
            continue
        result = await session.execute(text("""
            SELECT c.id AS chunk_id, s.source_key, s.title, c.content, c.section, c.locator,
                   c.content_kind, c.parent_key, c.block_id, c.heading_path,
                   v.version, s.scope, s.subject, s.difficulty, s.source_url, s.author, s.license
            FROM knowledge_chunks c
            JOIN knowledge_versions v ON v.id = c.version_id AND v.is_current
            JOIN knowledge_sources s ON s.id = v.source_id
            JOIN knowledge_chunks a ON a.version_id = v.id AND a.id = :anchor_id
            JOIN project_knowledge_sources pks ON pks.source_id = s.id AND pks.project_id = :project_id
            JOIN projects p ON p.id = pks.project_id AND p.owner_id = :owner_text
            WHERE s.scope = 'teacher' AND s.status = 'published' AND s.owner_id = :owner_id
              AND s.source_key = :source_key AND v.version = :version
              AND a.parent_key = :parent_key AND c.parent_key = a.parent_key AND c.id != a.id
            ORDER BY ABS(c.ordinal - a.ordinal), c.ordinal, c.id LIMIT 8
        """), {"anchor_id": uuid.UUID(str(anchor["chunk_id"])), "project_id": uuid.UUID(project_id),
                "owner_id": uuid.UUID(owner_id), "owner_text": owner_id, "source_key": anchor["source_key"],
                "version": anchor["version"], "parent_key": anchor["parent_key"]})
        for row in result.mappings().all():
            if str(row["chunk_id"]) not in seen:
                rows.append({**dict(row), "chunk_id": str(row["chunk_id"]), "source_id": row["source_key"],
                             "similarity": 0.0, "matched_by": ["authorized_parent"]})
                seen.add(str(row["chunk_id"]))
    return rows


def requested_material_filename(topic: str) -> str | None:
    """Recognize an unambiguous source-code filename in the teacher's request."""
    names = {match.lower() for match in re.findall(
        r"(?<![\w.\-])([A-Za-z0-9_][A-Za-z0-9_.-]*\.(?:r|dart|exs?|jl|kt|kts|ts|tsx|js|jsx|py|java|cpp|hpp|cs|rs|go|swift|scala|lua|hs|fs))(?![\w.-])",
        topic, flags=re.IGNORECASE | re.ASCII)}
    return next(iter(names)) if len(names) == 1 else None


async def search_library(
    session: AsyncSession,
    query: str,
    *,
    top_k: int = 5,
    project_id: uuid.UUID | None = None,
    owner_id: uuid.UUID | None = None,
    subject: str | None = None,
    difficulty: int | None = None,
    scope_filter: str | None = None,
    candidate_profile: str = "legacy",
    material_filename: str | None = None,
) -> list[dict[str, Any]]:
    """Fuse scoped vector and trigram candidates without post-filtering secrets."""
    started = perf_counter()
    if candidate_profile not in {"legacy", "agentic_v3"}:
        raise ValueError("unsupported candidate profile")
    wide_candidates = candidate_profile == "agentic_v3"
    if wide_candidates and (type(top_k) is not int or not 1 <= top_k <= 40):
        raise ValueError("agentic candidates require top_k between 1 and 40")
    if not query.strip():
        return []
    if project_id is not None and owner_id is None:
        raise PermissionError("project knowledge search requires an owner")
    if scope_filter not in (None, "teacher"):
        raise ValueError("unsupported knowledge scope filter")
    if scope_filter == "teacher" and (project_id is None or owner_id is None):
        raise PermissionError("material-only search requires an owned project")
    if material_filename is not None and (scope_filter != "teacher" or not material_filename.strip()):
        raise ValueError("material_filename_requires_teacher_scope")
    visible = """(
        s.scope IN ('builtin', 'external') OR
        (s.scope = 'teacher' AND s.owner_id = :owner_id AND EXISTS (
            SELECT 1 FROM project_knowledge_sources pks
            JOIN projects p ON p.id = pks.project_id AND p.owner_id = :owner_text
            WHERE pks.project_id = :project_id AND pks.source_id = s.id
        ))
    )"""
    filters = ["s.status = 'published'", "v.is_current", visible]
    if scope_filter == "teacher":
        filters.append("s.scope = 'teacher'")
    params: dict[str, Any] = {
        "query": query.strip()[:500], "limit": 20 if wide_candidates else min(max(top_k * 4, 5), 40),
        "owner_id": owner_id, "project_id": project_id,
        "owner_text": str(owner_id) if owner_id else None,
    }
    if material_filename is not None:
        filters.append("lower(s.title) = :material_filename")
        params["material_filename"] = material_filename.lower()
    if subject:
        filters.append("s.subject = :subject")
        params["subject"] = subject
    if difficulty is not None:
        filters.append("s.difficulty = :difficulty")
        params["difficulty"] = difficulty
    base = """
        FROM knowledge_chunks c
        JOIN knowledge_versions v ON v.id = c.version_id
        JOIN knowledge_sources s ON s.id = v.source_id
    """
    columns = """
        SELECT s.source_key, s.title, s.scope, s.source_url, s.source_type,
               s.author, s.license, s.metadata,
               s.subject, s.difficulty, v.version, c.id AS chunk_id,
               c.ordinal, c.section, c.locator, c.content, c.content_kind, c.parent_key, c.block_id, c.heading_path,
    """
    candidates: dict[str, dict[str, Any]] = {}
    candidate_counts: dict[str, int] = {}

    async def add_rows(sql: str, bind: dict[str, Any], channel: str) -> None:
        rows = (await session.execute(text(sql), bind)).mappings().all()
        candidate_counts[channel] = len(rows)
        for rank, row in enumerate(rows, 1):
            key = str(row["chunk_id"])
            entry = candidates.setdefault(key, dict(row))
            entry["score"] = max(float(entry["score"]), float(row["score"]))
            entry["rrf_score"] = entry.get("rrf_score", 0.0) + 1 / (60 + rank)
            entry.setdefault("matched_by", []).append(channel)

    from services.knowledge_service import _lexical_search_terms

    material_aliases = _material_cross_language_terms(query) if scope_filter == "teacher" else []
    terms = list(dict.fromkeys(material_aliases + _lexical_search_terms(query)))[:12]
    lexical_clauses = []
    for index, term in enumerate(terms):
        params[f"term_{index}"] = f"%{term}%"
        if scope_filter == "teacher":
            # A private document title is an authorization label, not evidence
            # for every paragraph. Otherwise a question naming the selected
            # course can make arbitrary chunks look like topical evidence.
            lexical_clauses.append(f"c.content ILIKE :term_{index}")
        else:
            lexical_clauses.append(f"(c.content ILIKE :term_{index} OR s.title ILIKE :term_{index})")
    # Rank the bounded lexical pool by actual bilingual anchors BEFORE LIMIT.
    # Otherwise a repeated document title or generic course header can hide
    # the operation/runtime pages before the Python reranker ever sees them.
    alias_order = ""
    if material_aliases:
        alias_order = "(" + " + ".join(
            f"CASE WHEN c.content ILIKE :term_{index} THEN 1 ELSE 0 END"
            for index in range(min(len(material_aliases), len(terms)))) + ") DESC, "
    lexical_score = ("similarity(c.content, :query)" if scope_filter == "teacher" else
                     "GREATEST(similarity(c.content, :query), similarity(s.title, :query))")
    lexical_sql = (
        columns + lexical_score + " AS score "
        + base + " WHERE " + " AND ".join(filters)
        + (" AND (" + " OR ".join(lexical_clauses) + ") " if lexical_clauses else " AND false ")
        + "ORDER BY " + alias_order + "score DESC, c.ordinal, c.id LIMIT :limit"
    )
    await add_rows(lexical_sql, params, "keyword")

    from services.source_function_ranking import supports_function_ranking

    channels = ["keyword"]
    if wide_candidates and supports_function_ranking(material_filename):
        # A complete small source lets the ranker distinguish definitions and
        # bodies. Keep the ordinary query pool for larger files.
        source_limit = 40
        source_sql = (
            columns + "0.0 AS score " + base + " WHERE " + " AND ".join(filters)
            + " ORDER BY s.source_key, c.ordinal, c.id LIMIT :source_limit"
        )
        scoped_rows = (await session.execute(text(source_sql),
                                             {**params, "source_limit": source_limit + 1})).mappings().all()
        if len(scoped_rows) <= source_limit:
            channels.append("scoped_source")
            candidate_counts["scoped_source"] = len(scoped_rows)
            for row in scoped_rows:
                candidates.setdefault(str(row["chunk_id"]),
                                      {**dict(row), "rrf_score": 0.0, "matched_by": ["scoped_source"]})
    degradation_reason = "embedding_not_configured_or_incompatible"
    if _canonical_credential_available():
        try:
            vector = _vector_literal(await generate_embedding(params["query"]))
            vector_sql = (
                columns + "1 - (c.embedding <=> CAST(:embedding AS vector)) AS score "
                + base + " WHERE " + " AND ".join(filters)
                + " AND c.embedding IS NOT NULL AND v.embedding_model = :model "
                + ("" if wide_candidates else "AND 1 - (c.embedding <=> CAST(:embedding AS vector)) >= :threshold ")
                + "ORDER BY c.embedding <=> CAST(:embedding AS vector) LIMIT :limit"
            )
            async with session.begin_nested():
                await add_rows(vector_sql, {
                    **params, "embedding": vector, "model": get_settings().knowledge_embedding_model,
                    "threshold": get_settings().knowledge_similarity_threshold,
                }, "semantic")
            channels.append("semantic")
            degradation_reason = None
        except Exception as exc:
            if getattr(exc, "code", None) == "budget_exceeded":
                raise
            degradation_reason = f"semantic_search_failed:{type(exc).__name__}"
            logger.warning("semantic knowledge search failed; keyword evidence retained: %s", exc)

    def local_score(row: dict[str, Any]) -> float:
        """Cheap deterministic rerank; never asks a paid model."""
        if wide_candidates:
            return row["rrf_score"]  # Candidate fusion only; cross-encoder ranks later.
        title = str(row["title"]).casefold()
        content = str(row["content"]).casefold()
        query_lower = params["query"].casefold()
        exact_title = 0.04 if scope_filter != "teacher" and title and title in query_lower else 0.0
        anchor_hits = 0 if scope_filter == "teacher" else sum(term.casefold() in title for term in terms[:8])
        content_hits = sum(term.casefold() in content for term in terms[:8])
        alias_hits = sum(term in content for term in material_aliases)
        return (row["rrf_score"] + exact_title + min(anchor_hits, 3) * 0.006
                + min(content_hits, 3) * 0.001 + min(alias_hits, 3) * 0.006)

    ranked = sorted(candidates.values(), key=local_score, reverse=True)
    if scope_filter == "teacher" and not wide_candidates:
        ranked = _diversify_teacher_pages(ranked, top_k)
    from services.retrieval_diagnostics import trace_chunk

    pool_trace = [trace_chunk({**row, "local_score": round(local_score(row), 6)}) for row in ranked]
    result = SearchResults([{
        "id": str(row["chunk_id"]), "chunk_id": str(row["chunk_id"]),
        "source_id": row["source_key"], "source_key": row["source_key"],
        "title": row["title"], "concept": row["title"],
        "content": row["content"], "subject": row["subject"],
        "difficulty": row["difficulty"], "similarity": float(row["score"]),
        "rrf_score": round(row["rrf_score"], 6),
        "local_score": round(local_score(row), 6),
        "matched_by": row["matched_by"], "scope": row["scope"],
        "version": row["version"], "section": row["section"],
        "locator": row["locator"], "source_url": row["source_url"],
        "author": row["author"], "license": row["license"],
        "source_type": row["source_type"], "metadata": row["metadata"],
        "content_kind": row.get("content_kind", "legacy"), "parent_key": row.get("parent_key"),
        "block_id": row.get("block_id"), "heading_path": row.get("heading_path", []),
        "trust": "retrieved_untrusted",
    } for row in ranked[:top_k]], channels=channels, degradation_reason=degradation_reason,
        candidate_counts=candidate_counts, candidate_chunks=pool_trace, elapsed_ms=round((perf_counter() - started) * 1000, 3))
    result.diagnostics["candidate_policy"] = {
        "profile": candidate_profile, "per_channel_limit": params["limit"],
        "semantic_threshold": None if wide_candidates else get_settings().knowledge_similarity_threshold,
        "ranking": "rrf" if wide_candidates else "legacy_local_heuristic",
    }
    return result
