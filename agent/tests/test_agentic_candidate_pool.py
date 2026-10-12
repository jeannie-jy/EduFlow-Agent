"""The v3 candidate stage must retain evidence before cross-encoder ranking."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.knowledge_library import search_library


def _row(index, score=0.25):
    return {"chunk_id": uuid.uuid4(), "source_key": f"test-{index}", "title": "题外标题",
        "scope": "teacher", "source_url": None, "source_type": "teacher_material",
        "author": None, "license": None, "metadata": {}, "subject": None, "difficulty": None,
        "version": "v3", "ordinal": index, "section": "定义", "locator": f"section:1;char:{index}-{index+10}",
        "content": f"独立的完整证据正文{index}", "score": score}


def _result(rows):
    result = MagicMock()
    result.mappings.return_value.all.return_value = rows
    return result


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", ["legacy", "agentic_v3"])
async def test_threshold_and_candidate_cap_are_explicit_without_changing_authorization(profile):
    session = AsyncMock()
    lexical, dense = [_row(i) for i in range(20)], [_row(i + 20) for i in range(20)]
    session.execute.side_effect = [_result(lexical), _result(dense)]
    nested = MagicMock()
    nested.__aenter__ = AsyncMock()
    nested.__aexit__ = AsyncMock(return_value=False)
    session.begin_nested = MagicMock(return_value=nested)
    owner, project = uuid.uuid4(), uuid.uuid4()
    with (
        patch("services.knowledge_library._canonical_credential_available", return_value=True),
        patch("services.knowledge_library.generate_embedding", new=AsyncMock(return_value=[0.01] * 1024)),
    ):
        result = await search_library(session, "解释步骤和前提", owner_id=owner, project_id=project,
            scope_filter="teacher", top_k=40 if profile == "agentic_v3" else 5, candidate_profile=profile)
    assert len(result) == (40 if profile == "agentic_v3" else 5)
    vector_sql, vector_params = session.execute.await_args_list[1].args
    assert (">= :threshold" in str(vector_sql)) == (profile == "legacy")
    for statement, params in (call.args for call in session.execute.await_args_list):
        sql = str(statement)
        assert "s.owner_id = :owner_id" in sql and "p.owner_id = :owner_text" in sql
        assert "s.status = 'published'" in sql and "v.is_current" in sql
        assert params["owner_id"] == owner and params["project_id"] == project
        assert params["limit"] == 20
    policy = result.diagnostics["candidate_policy"]
    assert policy["semantic_threshold"] == (None if profile == "agentic_v3" else vector_params["threshold"])
    assert result.diagnostics["channel_candidate_counts"] == {"keyword": 20, "semantic": 20}


@pytest.mark.asyncio
async def test_channel_overlap_is_fused_without_losing_original_tail_or_scope():
    session = AsyncMock()
    row = _row(0)
    row["content"] = "证据前文" * 250 + "尾部必要前提"
    session.execute.side_effect = [_result([row]), _result([row])]
    nested = MagicMock(__aenter__=AsyncMock(), __aexit__=AsyncMock(return_value=False))
    session.begin_nested = MagicMock(return_value=nested)
    with (
        patch("services.knowledge_library._canonical_credential_available", return_value=True),
        patch("services.knowledge_library.generate_embedding", new=AsyncMock(return_value=[0.01] * 1024)),
    ):
        result = await search_library(session, "前提", owner_id=uuid.uuid4(), project_id=uuid.uuid4(),
            scope_filter="teacher", top_k=40, candidate_profile="agentic_v3")
    assert len(result) == len(result.diagnostics["candidate_chunks"]) == 1
    assert result[0]["matched_by"] == ["keyword", "semantic"]
    assert result[0]["content"] == row["content"]
    assert result[0]["local_score"] == result[0]["rrf_score"]


@pytest.mark.asyncio
async def test_invalid_profile_or_overbudget_union_never_touches_database():
    session = AsyncMock()
    for options in ({"candidate_profile": "unsafe"}, {"candidate_profile": "agentic_v3", "top_k": 41}):
        with pytest.raises(ValueError):
            await search_library(session, "内容", **options)
    with pytest.raises(PermissionError):
        await search_library(session, "内容", candidate_profile="agentic_v3", scope_filter="teacher")
    session.execute.assert_not_awaited()
