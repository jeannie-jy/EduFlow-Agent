from __future__ import annotations

from tools.algorithm_trace_compiler import compile_algorithm_trace
from tools.validate_dsl import check_sorting_invariants


def test_source_explanation_only_runs_sorting_invariants_for_explicit_sorting_state():
    frames = [{"state_snapshot": {}}]
    assert not check_sorting_invariants(frames, topic="说明路径插入")["consistent"]
    assert not check_sorting_invariants(frames, topic="说明路径插入", require_execution=False)["checked"]
    frames[0]["state_snapshot"]["sorting_algorithm"] = "bubble_sort"
    assert not check_sorting_invariants(frames, require_execution=False)["consistent"]


def test_material_comparison_example_does_not_become_sorted_terminal_state():
    from tools.sorting_trace_compiler import compile_sorting_trace

    dsl = _dsl("冒泡排序", frame_count=2)
    dsl["knowledge_graph"] = {"teaching_evidence_pack": {"goals": [{"kind": "material"}]}}
    for frame, pair in zip(dsl["frames"], ([1, 2], [0, 1]), strict=True):
        frame["state_snapshot"] = {"array": [5, 3, 8, 4], "compare_pair": pair, "out_of_order": True}
        frame["animations"] = [{"type": "swap"}]
    result = compile_sorting_trace(dsl, algorithm_input=[5, 3, 8, 4])
    assert result["sorting_trace_compilation"]["mode"] == "deterministic_comparison_illustration"
    assert result["frames"][0]["state_snapshot"]["out_of_order"] is False
    assert result["frames"][1]["state_snapshot"]["exchange"] is True
    assert all(f["state_snapshot"]["array"] == [5, 3, 8, 4] and not f["animations"] for f in result["frames"])
    dsl["knowledge_graph"]["teaching_evidence_pack"]["goals"] = [{"kind": "simulation"}]
    assert compile_sorting_trace(dsl, algorithm_input=[5, 3, 8, 4])["frames"][-1]["state_snapshot"]["phase"] == "done"


def test_material_before_after_example_and_absent_hints_never_force_sorted_terminal():
    from tools.sorting_trace_compiler import compile_sorting_trace

    dsl = _dsl("冒泡排序", frame_count=2)
    dsl["knowledge_graph"] = {"teaching_evidence_pack": {"goals": [{"kind": "material"}]}}
    for frame in dsl["frames"]:
        frame["state_snapshot"] = {"array_before": [5, 3, 8, 1], "array_after": [3, 5, 8, 1],
                                   "compare_pair": [0, 1], "swapped": True}
        frame["animations"] = [{"type": "swap", "target": "array-view"}]
    result = compile_sorting_trace(dsl, algorithm_input=[5, 3, 8, 1])
    assert result["sorting_trace_compilation"]["mode"] == "deterministic_comparison_illustration"
    assert all(f["state_snapshot"]["array"] == [5, 3, 8, 1] and not f["animations"] for f in result["frames"])
    assert compile_sorting_trace(result, algorithm_input=[5, 3, 8, 1])["frames"] == result["frames"]
    dsl["frames"][1]["state_snapshot"].pop("compare_pair")
    skipped = compile_sorting_trace(dsl, algorithm_input=[5, 3, 8, 1])
    assert not skipped["sorting_trace_compilation"]["applied"]
    assert skipped["sorting_trace_compilation"]["status"] == "skipped_material_explanation"
    assert skipped["frames"] == dsl["frames"]


def _dsl(topic: str, frame_count: int = 5) -> dict:
    return {
        "project_id": "sorting-compiler-test",
        "topic": topic,
        "frames": [
            {
                "frame_id": f"f_{index:03d}",
                "title": f"第 {index} 步",
                "narration": "保留模型生成的讲解与视觉提示。",
                "visual_objects": [
                    {
                        "id": "array-view",
                        "type": "array",
                        "cells": [{"index": 0, "value": "model-state"}],
                    }
                ],
                "state_snapshot": {"array": [999, 999, 999]},
            }
            for index in range(1, frame_count + 1)
        ],
    }


def test_insertion_sort_compiler_uses_authoritative_input_and_preserves_prompts():
    dsl = _dsl("使用数组 [4,3,2,1] 演示插入排序")
    dsl["frames"][0]["narration"] = "插入排序维护已排序区间，移动元素后插入当前值。"
    compiled = compile_algorithm_trace(
        dsl,
        algorithm_input={"values": [4, 3, 2, 1]},
    )

    report = compiled["sorting_trace_compilation"]
    assert report["applied"] is True
    assert report["input_source"] == "authoritative_algorithm_input"
    assert compiled["frames"][0]["state_snapshot"]["array"] == [4, 3, 2, 1]
    assert compiled["frames"][-1]["state_snapshot"]["array"] == [1, 2, 3, 4]
    assert compiled["frames"][0]["narration"].startswith("插入排序")
    assert [cell["value"] for cell in compiled["frames"][-1]["visual_objects"][0]["cells"]] == [1, 2, 3, 4]


def test_all_supported_sort_compilers_produce_sorted_terminal_state():
    cases = {
        "冒泡排序": "bubble_sort",
        "选择排序": "selection_sort",
        "归并排序": "merge_sort",
        "快速排序": "quick_sort",
    }
    for topic, algorithm in cases.items():
        compiled = compile_algorithm_trace(
            _dsl(topic),
            algorithm_input={"values": [5, 1, 4, 2, 3]},
        )
        report = compiled["sorting_trace_compilation"]
        assert report["algorithm"] == algorithm
        assert compiled["frames"][-1]["state_snapshot"]["array"] == [1, 2, 3, 4, 5]


def test_compiler_repairs_duplicated_model_element_and_syncs_visible_array():
    dsl = _dsl("冒泡排序", frame_count=3)
    dsl["frames"][0]["state_snapshot"]["array"] = [5, 3, 8, 1]
    dsl["frames"][0]["visual_objects"][0]["cells"] = [
        {"value": value} for value in [5, 3, 8, 1]
    ]
    dsl["frames"][1]["state_snapshot"]["array"] = [5, 5, 8, 1]
    dsl["frames"][1]["visual_objects"][0]["cells"] = [
        {"value": value} for value in [5, 5, 8, 1]
    ]

    compiled = compile_algorithm_trace(dsl)

    second_snapshot = compiled["frames"][1]["state_snapshot"]["array"]
    second_visible = [
        cell["value"]
        for cell in compiled["frames"][1]["visual_objects"][0]["cells"]
    ]
    assert sorted(second_snapshot) == [1, 3, 5, 8]
    assert second_visible == second_snapshot
    assert check_sorting_invariants(
        compiled["frames"], topic=compiled["topic"]
    )["consistent"] is True


def test_sorting_invariant_rejects_element_identity_drift():
    frames = [
        {
            "frame_id": "f_001",
            "state_snapshot": {"array": [5, 3, 8, 1]},
            "visual_objects": [{
                "id": "arr", "type": "array",
                "cells": [{"value": value} for value in [5, 3, 8, 1]],
            }],
        },
        {
            "frame_id": "f_002",
            "state_snapshot": {"array": [5, 5, 8, 1]},
            "visual_objects": [{
                "id": "arr", "type": "array",
                "cells": [{"value": value} for value in [5, 5, 8, 1]],
            }],
        },
    ]

    result = check_sorting_invariants(frames, topic="冒泡排序")

    assert result["consistent"] is False
    assert any("丢失、重复" in issue["description"] for issue in result["issues"])


def test_insertion_compiler_never_exposes_temporary_duplicate_values():
    compiled = compile_algorithm_trace(
        _dsl("插入排序", frame_count=8),
        algorithm_input={"values": [4, 3, 2, 1]},
    )

    for frame in compiled["frames"]:
        assert sorted(frame["state_snapshot"]["array"]) == [1, 2, 3, 4]


def test_bubble_settled_suffix_matches_independent_final_positions_in_every_state():
    import random

    from tools.sorting_trace_compiler import _bubble_states

    randomizer = random.Random(20261013)
    cases = [[1], [1, 2, 3, 4], [5, 4, 3, 2, 1], [2, 2, -1, 0], [2**54 + 1, 2**54]]
    cases += [[randomizer.randint(-9, 9) for _ in range(size)] for size in range(2, 10)]
    for values in cases:
        expected = sorted(values)
        for early_stop in (True, False):
            states = _bubble_states(values, early_stop=early_stop)
            for state in states:
                assert sorted(state["array"]) == expected
                settled = state["sorted_suffix"]
                assert not settled or state["array"][-settled:] == expected[-settled:]
            assert states[-1]["sorted_suffix"] == len(values) and states[-1]["phase"] == "done"
            assert states[-1]["array"] == expected
            if not early_stop:
                assert states[-1]["comparisons"] == len(values) * (len(values) - 1) // 2


def test_bubble_variants_report_actual_comparisons_for_sorted_input():
    optimized = compile_algorithm_trace(_dsl("冒泡排序"), algorithm_input={"values": [1, 2, 3, 4, 5], "early_stop": True})
    classic = compile_algorithm_trace(_dsl("冒泡排序"), algorithm_input={"values": [1, 2, 3, 4, 5], "early_stop": False})
    assert optimized["sorting_trace_compilation"]["comparisons"] == 4
    assert classic["sorting_trace_compilation"]["comparisons"] == 10
    assert optimized["sorting_trace_compilation"]["variant"] == "bubble_early_stop"
    assert classic["sorting_trace_compilation"]["variant"] == "bubble_fixed_pass"
    assert classic["frames"][-1]["state_snapshot"]["sorted_suffix"] == 5
    assert check_sorting_invariants(classic["frames"], topic="冒泡排序")["consistent"]


def test_requested_bubble_algorithm_is_not_replaced_by_a_comparison_to_insertion():
    script = _dsl("讲解冒泡排序")
    script["frames"][0]["narration"] = "教材比较冒泡排序和插入排序的交换次数。"
    compiled = compile_algorithm_trace(script, algorithm_input={"values": [3, 2, 1]})
    assert compiled["sorting_trace_compilation"]["algorithm"] == "bubble_sort"


def test_false_settled_suffix_is_rejected_even_when_values_and_visuals_are_consistent():
    frames = [{"frame_id": "first-pass", "state_snapshot": {"array": [4, 3, 2, 1, 5], "sorted_suffix": 2},
               "visual_objects": []}]
    result = check_sorting_invariants(frames, topic="冒泡排序")
    assert not result["consistent"]
    assert any("已就位后缀" in issue["description"] for issue in result["issues"])
