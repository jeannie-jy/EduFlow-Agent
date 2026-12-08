from __future__ import annotations

from tools.algorithm_trace_compiler import compile_algorithm_trace
from tools.normalize_dsl import normalize_dsl


def _dijkstra_dsl() -> dict:
    graph = {
        "id": "primary_graph",
        "type": "graph",
        "graph_role": "primary",
        "nodes": [{"id": "s"}, {"id": "a"}, {"id": "b"}],
        "edges": [
            {"source": "s", "target": "a", "weight": 4},
            {"source": "s", "target": "b", "weight": 1},
            {"source": "b", "target": "a", "weight": 2},
        ],
    }
    return {
        "topic": "Dijkstra 最短路径",
        "frames": [
            {
                "frame_id": "f_001",
                "title": "初始化",
                "visual_objects": [graph],
                "state_snapshot": {"distances": {"s": 0, "a": "∞", "b": "∞"}},
            },
            {
                "frame_id": "f_002",
                "title": "取出 s 并松弛邻边",
                "visual_objects": [graph],
                "state_snapshot": {
                    "current": "s",
                    "dist": {"s": 0, "a": "∞", "b": "∞"},
                    "visited": ["s"],
                    "queue": [["a", 4], ["b", 1]],
                },
            },
            {
                "frame_id": "f_003",
                "title": "取出 b 并松弛",
                "visual_objects": [graph],
                "state_snapshot": {
                    "current": "b",
                    "dist": {"s": 0, "a": 3, "b": 1},
                    "visited": ["s", "b"],
                    "events": [
                        {"operation": "select", "target": "b"},
                        {"operation": "relax", "source": "b", "target": "a", "weight": 2},
                    ],
                },
            },
        ],
    }


def test_compiler_derives_canonical_dijkstra_state_and_events():
    result = compile_algorithm_trace(normalize_dsl(_dijkstra_dsl()))

    report = result["algorithm_trace_compilation"]
    assert report["applied"] is True
    assert report["frames_compiled"] == 3
    assert report["issues"] == []
    final = result["frames"][-1]["state_snapshot"]
    assert final["schema_version"] == "algorithm-trace-v1"
    assert final["algorithm"] == "dijkstra"
    assert final["dist"] == {"s": 0, "a": 3, "b": 1}
    assert final["predecessor"] == {"s": None, "a": "b", "b": "s"}
    assert final["events"]


def test_compiler_repairs_conflicting_semantic_hint_and_records_warning():
    dsl = _dijkstra_dsl()
    dsl["frames"][1]["state_snapshot"]["dist"]["a"] = 99
    result = compile_algorithm_trace(normalize_dsl(dsl))

    frame = result["frames"][1]
    assert frame["state_snapshot"]["dist"]["a"] == 4
    report = result["algorithm_trace_compilation"]
    assert report["issues"] == []
    assert any("dist[a] conflicts" in warning["description"] for warning in report["warnings"])


def test_compiler_replaces_invalid_event_proposal_with_simulator_events():
    dsl = _dijkstra_dsl()
    dsl["frames"][2]["state_snapshot"]["events"][1]["target"] = "missing"
    result = compile_algorithm_trace(normalize_dsl(dsl))

    report = result["algorithm_trace_compilation"]
    assert report["issues"] == []
    assert any("non-existent edge" in warning["description"] for warning in report["warnings"])
    assert all(
        event.get("target") != "missing"
        for event in result["frames"][2]["state_snapshot"]["events"]
    )


def test_compiler_reads_legacy_nested_bellman_graph_data():
    graph = {
        "id": "bellman_graph",
        "type": "graph",
        "data": {
            "nodes": ["s", "a", "b"],
            "edges": [
                {"from": "s", "to": "a", "weight": 4},
                {"from": "a", "to": "b", "weight": -2},
            ],
        },
    }
    dsl = {
        "topic": "Bellman-Ford 负权边",
        "frames": [{
            "frame_id": "f_001",
            "title": "初始化",
            "visual_objects": [graph],
            "state_snapshot": {
                "dist": {"s": 0, "a": "∞", "b": "∞"},
                "round": 0,
            },
        }],
    }
    result = compile_algorithm_trace(normalize_dsl(dsl))
    assert result["algorithm_trace_compilation"]["issues"] == []
    assert result["frames"][0]["state_snapshot"]["algorithm"] == "bellman_ford"


def test_compiler_migrates_bfs_and_dfs_traversal_state():
    graph = {
        "id": "primary_graph",
        "type": "graph",
        "nodes": [{"id": "s"}, {"id": "a"}, {"id": "b"}],
        "edges": [
            {"source": "s", "target": "a"},
            {"source": "s", "target": "b"},
        ],
    }
    for topic, algorithm, order, queue in [
        ("BFS 广度优先搜索", "bfs", ["s", "a", "b"], ["a", "b"]),
        ("DFS 深度优先搜索", "dfs", ["s", "a", "b"], ["b", "a"]),
    ]:
        dsl = {
            "topic": topic,
            "frames": [{
                "frame_id": "f_001",
                "title": "访问 s",
                "visual_objects": [graph],
                "state_snapshot": {
                    "visited": ["s"],
                    "queue": queue,
                    "events": [{"operation": "visit", "target": "s"}],
                },
            }],
        }
        result = compile_algorithm_trace(normalize_dsl(dsl))
        assert result["algorithm_trace_compilation"]["issues"] == []
        snapshot = result["frames"][0]["state_snapshot"]
        assert snapshot["algorithm"] == algorithm
        assert snapshot["visited"] == order[:1]


def test_compiler_clears_stale_report_after_trace_is_normalized_to_generic():
    dsl = {
        "topic": "讲解队列",
        "frames": [{
            "frame_id": "f_001",
            "title": "BFS 是队列的应用",
            "visual_objects": [{"id": "queue", "type": "array", "cells": []}],
            "state_snapshot": {
                "schema_version": "algorithm-trace-v1",
                "algorithm": "generic",
                "queue": [],
            },
        }],
        "algorithm_trace_compilation": {
            "applied": False,
            "algorithm": "bfs",
            "issues": ["primary graph with executable edges was not found"],
        },
    }

    result = compile_algorithm_trace(normalize_dsl(dsl))

    assert "algorithm_trace_compilation" not in result


def test_dijkstra_heading_follows_compiled_state_instead_of_stale_vertex_claim():
    # The compiler replaces executable hints. Its heading must change with
    # those values rather than continue asserting a different selected node.
    dsl = {"topic": "Dijkstra", "frames": [{"frame_id": "f1", "title": "选择 B",
        "visual_objects": [{"id": "g", "type": "graph", "nodes": [{"id": "A"}, {"id": "B"}],
                            "edges": [{"source": "A", "target": "B", "weight": 2}], "directed": True}],
        "state_snapshot": {"algorithm": "dijkstra", "source": "A", "phase": "summary",
                           "events": [{"operation": "complete"}]}}]}
    result = compile_algorithm_trace(dsl)
    assert result["algorithm_trace_compilation"]["applied"]
    assert result["frames"][0]["title"] == "推演完成：最短路径结果（教学构造示例）"
    assert result["frames"][0]["state_snapshot"]["phase"] == "summary"


def test_unknown_event_uses_current_vertex_instead_of_last_relaxation():
    from tools.algorithm_simulator import simulate_dijkstra
    from tools.algorithm_trace_compiler import _bind_state_tables, _state_for_frame

    graph = {"nodes": [{"id": "A"}, {"id": "B"}, {"id": "C"}], "directed": True,
             "edges": [{"source": "A", "target": "B", "weight": 1},
                       {"source": "B", "target": "C", "weight": 2}]}
    states = simulate_dijkstra(graph, "A")
    frame = {"title": "选择最小顶点 A", "visual_objects": [{"type": "table", "headers": ["顶点", "暂定距离 dis", "是否已确定"],
                                                              "rows": [["A", 99, "未确定"]]}]}
    snapshot = {"phase": "relax", "current": "A", "events": [{"operation": "select_min", "target": "A"}]}
    expected = _state_for_frame(frame, snapshot, states, algorithm="dijkstra")
    assert expected["visited"] == ["A"]
    _bind_state_tables(frame, expected)
    assert frame["visual_objects"][0]["rows"][:2] == [["A", 0, "已确定"], ["B", 1, "未确定"]]
