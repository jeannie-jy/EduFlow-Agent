import re

import pytest

from adapters.manim_adapter import MAX_FRAME_NARRATION_CHARS, _strip_latex, generate_subtitles_srt
from services.teaching_evidence import finish_teaching_trace
from tools.algorithm_trace_compiler import compile_algorithm_trace
from tools.normalize_dsl import normalize_dsl


def test_material_explanation_keeps_last_step_instead_of_forcing_completion():
    dsl = {"topic": "BFS", "frames": [{"title": "队首取出"}, {
        "title": "先改灰再入队", "state_snapshot": {"phase": "discover"},
        "visual_objects": [{"type": "code_block", "code": "color = gray; enqueue(v)"}]}]}
    assert finish_teaching_trace(dsl, {"goals": [{"kind": "material"}]}) == dsl
    changed = finish_teaching_trace(dsl, {"goals": [{"kind": "simulation"}]})
    assert changed["frames"][-1]["state_snapshot"]["phase"] == "summary"
    assert dsl["frames"][-1]["state_snapshot"]["phase"] == "discover"


def test_material_queue_diagram_does_not_claim_an_executable_bfs_snapshot():
    dsl = {"topic": "BFS", "frames": [{"frame_id": "queue", "title": "出队位置",
        "state_snapshot": {"algorithm": "bfs", "schema_version": "algorithm-trace-v1",
                           "queue": ["start", "neighbor"], "phase": "dequeue", "note": "自拟队列例子"},
        "visual_objects": [{"type": "array", "label": "队首在左", "cells": [{"value": "start"}]}],
        "animations": [{"type": "dequeue"}, {"type": "highlight"}]}]}
    result = finish_teaching_trace(dsl, {"goals": [{"kind": "material"}]})
    frame = result["frames"][0]
    assert frame["state_snapshot"] == {"phase": "dequeue", "illustration_only": True, "note": "自拟队列例子"}
    assert frame["visual_objects"][0]["label"].endswith("（教学构造示意）")
    assert frame["animations"] == [{"type": "highlight"}]
    assert finish_teaching_trace(result, {"goals": [{"kind": "material"}]}) == result
    assert finish_teaching_trace(dsl, {"goals": [{"kind": "simulation"}]}) == dsl
    assert dsl["frames"][0]["state_snapshot"]["algorithm"] == "bfs"


def test_long_narration_retains_ending_fact_and_citation_in_srt():
    text = "需要保留的事实和适用条件。" * 30 + "END_REQUIRED_CITATION"
    srt = generate_subtitles_srt({"frames": [{"narration": text}]})
    caption = "".join(line for line in srt.splitlines() if line and not line.isdigit() and "-->" not in line)
    assert caption == text


def test_oversized_narration_is_rejected_instead_of_silently_cut():
    with pytest.raises(ValueError, match="不会截断"):
        generate_subtitles_srt({"frames": [{"narration": "x" * (MAX_FRAME_NARRATION_CHARS + 1)}]})


def test_teaching_terminal_state_overrides_stale_relaxation_events():
    graph = {"id": "primary_graph", "type": "graph", "graph_role": "primary",
             "nodes": [{"id": "s"}, {"id": "a"}, {"id": "b"}],
             "edges": [{"source": "s", "target": "a", "weight": 4},
                       {"source": "s", "target": "b", "weight": 1},
                       {"source": "b", "target": "a", "weight": 2}]}
    dsl = {"topic": "Dijkstra", "frames": [
        {"frame_id": "f1", "visual_objects": [graph], "state_snapshot": {"phase": "init", "source": "s"}},
        {"frame_id": "f2", "title": "松弛 s", "visual_objects": [graph], "state_snapshot": {
            "phase": "relax", "events": [{"operation": "relax", "source": "s", "target": "a"}]}}]}
    result = compile_algorithm_trace(normalize_dsl(finish_teaching_trace(dsl)))
    assert result["frames"][-1]["state_snapshot"]["phase"] == "summary"
    assert result["frames"][-1]["state_snapshot"]["dist"] == {"s": 0, "a": 3, "b": 1}
    assert re.search("完成", result["frames"][-1]["title"])


def test_chinese_adjacent_bfs_ends_with_empty_queue():
    graph = {"id": "g", "type": "graph", "nodes": [{"id": "s"}, {"id": "a"}],
             "edges": [{"source": "s", "target": "a"}]}
    table = {"type": "table", "headers": ["队首", "队尾"], "rows": [["s", "a"]]}
    dsl = {"topic": "讲解BFS如何按层访问", "frames": [
        {"frame_id": "f1", "visual_objects": [graph], "state_snapshot": {"phase": "init", "source": "s"}},
        {"frame_id": "f2", "visual_objects": [graph, table], "state_snapshot": {"phase": "dequeue"}}]}
    result = compile_algorithm_trace(normalize_dsl(finish_teaching_trace(dsl)))
    assert result["frames"][-1]["state_snapshot"]["queue"] == []
    assert result["frames"][-1]["visual_objects"][-1]["rows"] == [["∅", "∅"]]


def test_distance_table_cannot_keep_model_values_after_compilation():
    graph = {"id": "g", "type": "graph", "nodes": [{"id": "s"}, {"id": "a"}],
             "edges": [{"source": "s", "target": "a", "weight": 2}]}
    table = {"type": "table", "headers": ["顶点", "dist", "parent"], "rows": [["a", 999, "wrong"]]}
    dsl = {"topic": "Dijkstra", "frames": [
        {"frame_id": "f1", "visual_objects": [graph], "state_snapshot": {"phase": "init", "source": "s"}},
        {"frame_id": "f2", "visual_objects": [graph, table], "state_snapshot": {"phase": "summary"}}]}
    result = compile_algorithm_trace(normalize_dsl(dsl))
    assert result["frames"][-1]["visual_objects"][-1]["rows"] == [["s", 0, "NIL"], ["a", 2, "s"]]


def test_constructed_array_input_label_is_complete_and_matches_simulated_input():
    dsl = {"topic": "冒泡排序", "frames": [
        {"frame_id": "f1", "visual_objects": [{"type": "array", "label": "教学构造例子（自拟示例）：[4,2,7,",
                                               "values": [5, 3, 8, 4]}]},
        {"frame_id": "f2", "visual_objects": [{"type": "array", "label": "自拟输入[9,9]", "values": [9, 9]}]}]}
    result = compile_algorithm_trace(normalize_dsl(dsl), algorithm_input=[5, 3, 8, 4])
    assert result["frames"][0]["visual_objects"][0]["label"] == "教学构造输入：[5,3,8,4]"
    assert result["frames"][-1]["visual_objects"][0]["label"] == "已就位：4项（教学构造）"


def test_fallback_math_preserves_common_inequality_symbols():
    assert _strip_latex(r"\forall (u,v)\in E:\ w(u,v)\ge 0") == "∀ (u,v)∈ E: w(u,v)≥ 0"
    assert _strip_latex(r"a\geq b\leq c") == "a≥ b≤ c"
