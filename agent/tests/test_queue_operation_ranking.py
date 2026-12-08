from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest

from services.queue_operation_ranking import rank_queue_operations
from services.retrieval import retrieve_knowledge_context
from services.retrieval_diagnostics import SearchResults


def rows_for(title, sections):
    rows, offset = [], 0
    for index, content in enumerate(sections):
        end = offset + len(content)
        rows.append({"title": title, "source_key": "teacher-source", "version": "v1", "chunk_id": str(index),
                     "locator": f"section:1;char:{offset}-{end}", "content": content, "scope": "teacher"})
        offset = end
    return rows


def test_queue_ranking_respects_chinese_reporting_phrase_and_test_intent():
    queue, pop, tests = rows_for("search.rs", [
        "queue.push_back(next);\n",
        "while let Some(node) = queue.pop_front() { visit(node); }\n",
        "#[cfg(test)]\nmod tests { assert_eq!(1, 1); }\n",
    ])
    current = [tests, pop, queue]
    assert rank_queue_operations(current, topic="先说明何时入队，再给出队列调用。") == [queue, pop, tests]
    assert rank_queue_operations(current, topic="说明读取队首的步骤") == [pop, queue, tests]
    assert rank_queue_operations(current, topic="测试断言是什么？出队细节不在范围内") == current


def test_python_hint_binds_methods_to_the_named_function_and_real_receiver():
    header, put, append = rows_for("search.py", [
        "from queue import Queue\nfrom collections import deque\n",
        "def breadth():\n    q = Queue()\n    q.put('甲')\n    return q.get()\n",
        "def breadth_fast():\n    q = deque()\n    result = []\n    result.append('甲')\n    q.append('乙')\n",
    ])
    original = [append, put, header]
    assert rank_queue_operations(original, topic="解释 breadth 中的入队") == [put, append, header]
    assert rank_queue_operations(original, topic="解释 breadth_fast 中的入队") == original
    assert rank_queue_operations(original, topic="比较 breadth 和 breadth_fast 中的入队") == original
    assert rank_queue_operations([append, put], topic="解释 breadth 的队首读取") == [append, put]


@pytest.mark.asyncio
async def test_basic_retrieval_reorders_selected_sources_before_context_packing():
    other, correct = rows_for("example.js", [
        "queue.enqueue(nextVertex);\n", "const vertex = queue.dequeue();\n",
    ])

    @asynccontextmanager
    async def session():
        yield object()

    async def search(*_args, **_kwargs):
        return SearchResults([other, correct], channels=["keyword"])

    with (patch("db.database.async_session_factory", session),
          patch("services.knowledge_library.search_library", side_effect=search),
          patch("services.retrieval._supplement_material_context", new=AsyncMock(return_value=[]))):
        result = await retrieve_knowledge_context(
            "取出顶点", project_id=str(UUID(int=1)), owner_id=str(UUID(int=2)), selected_materials_only=True,
            queue_topic="怎样读取队首？", queue_goal_query="说明出队调用",
        )
    assert result["trace"]["ranked_chunks"][0]["chunk_id"] == correct["chunk_id"]
    assert result["sources"][0]["chunk_id"] == correct["chunk_id"]
