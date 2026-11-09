"""Pytest 全局配置与共享 fixtures。

提供：
- Mock LLM 客户端（可控返回）
- Mock Embedding 客户端
- 测试数据工厂（DSL、AgentState）
- SQLite 临时数据库
"""

from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

# Settings loads the repository-level .env by default.  Keep the test suite
# deterministic and independent from a developer's local authentication mode.
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("AUTH_REQUIRED", "false")


# The LLM gateway keeps circuit-breaker state at process scope.  Isolate tests
# so an expected provider failure in one test cannot open the circuit for an
# unrelated test that happens to use the same configured endpoint.
@pytest.fixture(autouse=True)
def reset_llm_gateway_state():
    from services.llm_gateway import reset_gateway_state

    reset_gateway_state()
    yield
    reset_gateway_state()


# ============================================================================
# Mock LLM 客户端
# ============================================================================


class MockLLMResponse:
    """可配置的 Mock LLM 响应构建器。"""

    def __init__(self, tool_content: dict[str, Any] | None = None, *, text_content: str | None = None):
        self._tool_content = tool_content
        self._text_content = text_content

    def build(self) -> MagicMock:
        """构建一个完整的 mock chat.completions.create 返回值。"""
        import json

        response = MagicMock()
        choice = MagicMock()
        message = MagicMock()

        if self._tool_content is not None:
            tool_call = MagicMock()
            tool_call.id = "call_mock_001"
            tool_call.function.name = "output_structured_result"
            tool_call.function.arguments = json.dumps(self._tool_content, ensure_ascii=False)
            message.tool_calls = [tool_call]
            message.content = None
        elif self._text_content is not None:
            message.tool_calls = []
            message.content = self._text_content
        else:
            message.tool_calls = []
            message.content = "{}"

        choice.message = message
        response.choices = [choice]
        response.usage = MagicMock()
        response.usage.prompt_tokens = 500
        response.usage.completion_tokens = 200
        response.usage.total_tokens = 700
        return response


def create_mock_llm_response(tool_content: dict[str, Any] | None = None) -> MagicMock:
    """快捷创建带 tool_calls 的 mock LLM 响应。"""
    return MockLLMResponse(tool_content=tool_content).build()


def create_mock_embedding_response(dim: int = 1024) -> MagicMock:
    """创建 mock embedding 响应。"""
    import random
    response = MagicMock()
    embedding_data = MagicMock()
    embedding_data.embedding = [random.uniform(-1, 1) for _ in range(dim)]
    response.data = [embedding_data]
    return response


# ============================================================================
# Test Data Factories
# ============================================================================


class AgentStateFactory:
    """AgentState 测试数据工厂。"""

    @staticmethod
    def minimal(project_id: str | None = None) -> dict[str, Any]:
        return {
            "user_input": "讲解冒泡排序",
            "project_id": project_id or str(uuid.uuid4()),
            "materials": [],
            "constraints": {},
            "status": "draft",
            "reflection_count": 0,
            "revision_history": [],
        }

    @staticmethod
    def with_plan() -> dict[str, Any]:
        state = AgentStateFactory.minimal()
        state["teaching_plan"] = {
            "target_audience_level": "undergraduate_cs",
            "prerequisites": ["数组", "循环"],
            "objectives": ["理解冒泡排序原理", "掌握时间复杂度分析"],
            "outline": [
                {
                    "step": 1,
                    "title": "算法介绍",
                    "key_points": ["什么是冒泡排序", "名称由来"],
                    "estimated_frames": 3,
                },
                {
                    "step": 2,
                    "title": "逐步演示",
                    "key_points": ["第一轮遍历", "交换过程", "冒泡到末尾"],
                    "estimated_frames": 5,
                },
            ],
            "teaching_approach": "直觉先行 → 逐步演示 → 伪代码",
            "difficulty_curve": "beginner_friendly",
            "estimated_total_frames": 8,
            "risk_notes": [],
            "suggested_parameters": [],
        }
        state["status"] = "planning"
        return state

    @staticmethod
    def with_knowledge() -> dict[str, Any]:
        state = AgentStateFactory.with_plan()
        state["knowledge_graph"] = {
            "concepts": [
                {"id": "c1", "name": "冒泡排序", "type": "definition"},
                {"id": "c2", "name": "比较交换", "type": "core_mechanism"},
            ],
            "edges": [
                {"source": "c1", "target": "c2", "relation": "leads_to"},
            ],
        }
        state["key_terms"] = ["冒泡排序", "比较交换", "时间复杂度"]
        return state

    @staticmethod
    def with_dsl() -> dict[str, Any]:
        state = AgentStateFactory.with_knowledge()
        state["dsl"] = DSLFactory.bubble_sort_minimal()
        state["status"] = "generating"
        return state

    @staticmethod
    def with_quality_report() -> dict[str, Any]:
        state = AgentStateFactory.with_dsl()
        state["quality_report"] = {
            "scores": {
                "correctness": 0.9,
                "clarity": 0.85,
                "coherence": 0.8,
                "interactivity": 0.7,
                "renderability": 0.95,
                "completeness": 0.85,
            },
            "overall_score": 0.84,
            "issues": [],
            "suggestions": [],
            "is_blocking": False,
        }
        state["status"] = "reviewing"
        return state


class DSLFactory:
    """DSL 测试数据工厂。"""

    @staticmethod
    def bubble_sort_minimal() -> dict[str, Any]:
        return {
            "project_id": "test_001",
            "topic": "冒泡排序",
            "audience": "undergraduate_cs",
            "difficulty": "intermediate",
            "teaching_strategy": {
                "objectives": ["理解冒泡排序"],
                "prerequisites": ["数组"],
                "approach": "直觉先行",
            },
            "knowledge_graph": {
                "concepts": [
                    {"id": "c1", "name": "冒泡排序", "type": "definition"},
                ],
                "edges": [],
            },
            "parameters": [],
            "frames": [
                {
                    "frame_id": "f_001",
                    "title": "数组初始化",
                    "learning_goal": "了解初始数组",
                    "narration": "这是一个未排序的数组 [5, 3, 8, 1]。",
                    "visual_objects": [
                        {
                            "id": "arr_display",
                            "type": "array",
                            "label": "数组",
                            "position": {"x": 100, "y": 200},
                            "cells": [
                                {"value": 5}, {"value": 3}, {"value": 8}, {"value": 1},
                            ],
                        },
                    ],
                    "state_snapshot": {"array": [5, 3, 8, 1]},
                    "animations": [
                        {"type": "appear", "target": "arr_display", "duration_ms": 500},
                    ],
                    "interaction_hooks": [],
                    "checks": [],
                },
                {
                    "frame_id": "f_002",
                    "title": "第一轮比较",
                    "learning_goal": "理解相邻元素比较",
                    "narration": "比较 5 和 3，5 > 3，交换。",
                    "visual_objects": [
                        {
                            "id": "arr_display",
                            "type": "array",
                            "label": "数组",
                            "position": {"x": 100, "y": 200},
                            "cells": [
                                {"value": 3}, {"value": 5}, {"value": 8}, {"value": 1},
                            ],
                        },
                    ],
                    "state_snapshot": {"array": [3, 5, 8, 1]},
                    "animations": [
                        {"type": "highlight", "target": "arr_display", "duration_ms": 500},
                        {"type": "swap", "target": "cell_0", "target_2": "cell_1", "duration_ms": 800},
                    ],
                    "interaction_hooks": [],
                    "checks": [],
                },
            ],
            "assets": [],
            "export_targets": ["web", "manim_video"],
        }

    @staticmethod
    def with_quality_issues() -> dict[str, Any]:
        """包含质量问题（帧缺少 frame_id、状态不一致）的 DSL。"""
        dsl = DSLFactory.bubble_sort_minimal()
        # 添加一个缺少 frame_id 的帧
        dsl["frames"].append({
            "title": "问题帧",
            "narration": "缺少 frame_id",
            "visual_objects": [],
            "state_snapshot": {},
            "animations": [],
            "interaction_hooks": [],
            "checks": [],
        })
        return dsl

    @staticmethod
    def empty() -> dict[str, Any]:
        return {
            "project_id": "test_empty",
            "topic": "空测试",
            "audience": "undergraduate_cs",
            "difficulty": "intermediate",
            "teaching_strategy": {
                "objectives": [],
                "prerequisites": [],
                "approach": "",
            },
            "knowledge_graph": {"concepts": [], "edges": []},
            "parameters": [],
            "frames": [],
            "assets": [],
            "export_targets": ["web"],
        }


# ============================================================================
# Async helpers
# ============================================================================


def async_return(value: Any) -> AsyncMock:
    """创建返回指定值的 AsyncMock。"""
    mock = AsyncMock()
    mock.return_value = value
    return mock


# ============================================================================
# SQLite test database
# ============================================================================


@pytest_asyncio.fixture
async def test_db():
    """创建 SQLite 临时数据库用于集成测试。

    使用文件数据库让 aiosqlite 的并发会话各自拥有独立连接，避免
    后台任务与测试读会话共享 StaticPool 内存连接时互相回滚事务。
    """
    from sqlalchemy.ext.asyncio import (
        AsyncSession,
        async_sessionmaker,
        create_async_engine,
    )

    from db.models import Base

    with tempfile.TemporaryDirectory(prefix="eduflow-test-db-") as temp_dir:
        database_path = Path(temp_dir) / "test.db"
        engine = create_async_engine(f"sqlite+aiosqlite:///{database_path}", echo=False)

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async_session = async_sessionmaker(
            engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

        try:
            async with async_session() as session:
                yield session
        finally:
            await engine.dispose()


# ============================================================================
# Mock LLM fixture
# ============================================================================


@pytest.fixture
def mock_llm_client():
    """Mock LLM 客户端 — 所有 chat.completions.create 调用被拦截。"""
    with patch("agents.llm_client._get_llm_client") as mock_get:
        mock_client = MagicMock()
        mock_client.chat = MagicMock()
        mock_client.chat.completions = MagicMock()
        mock_client.chat.completions.create = AsyncMock()
        mock_get.return_value = mock_client
        yield mock_client


@pytest.fixture
def mock_embedding_client():
    """Mock Embedding 客户端。"""
    with patch("agents.llm_client._get_embedding_client") as mock_get:
        mock_client = MagicMock()
        mock_client.embeddings = MagicMock()
        mock_client.embeddings.create = AsyncMock()
        mock_get.return_value = mock_client
        yield mock_client


@pytest.fixture
def isolated_planner_scope():
    """Unit prompt/schema tests isolate scope review, covered by its own suites."""
    async def accept(topic, plan, **kwargs):
        from agents.nodes import _bounded_teaching_plan
        return _bounded_teaching_plan(plan), None
    with patch("services.scope_planning.resolve_scope", new=AsyncMock(side_effect=accept)):
        yield


@pytest.fixture
def isolated_optional_evidence():
    """Graph-generation unit tests isolate the separately tested evidence workflow."""
    async def optional(state, plan):
        return plan, None, {"status": "not_requested", "sources": []}, []
    with patch("services.evidence_workflow.run_evidence_workflow", new=AsyncMock(side_effect=optional)):
        yield
