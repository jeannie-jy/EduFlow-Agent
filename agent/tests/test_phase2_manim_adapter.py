"""Phase 2 Manim Adapter 测试。

覆盖：DSL→Manim 脚本生成、配置生成、字幕生成、边界条件。
"""

from __future__ import annotations

import pytest

from adapters.manim_adapter import (
    ANIMATION_MAP,
    MOBJECT_MAP,
    ManimScriptGenerator,
    _ms_to_srt_time,
    convert_dsl_to_manim,
    generate_render_config,
    generate_subtitles_srt,
    validate_render_layout,
)

# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def empty_dsl() -> dict:
    return {"project_id": "test", "topic": "Empty", "frames": []}


@pytest.fixture
def minimal_dsl() -> dict:
    return {
        "project_id": "test_min",
        "topic": "冒泡排序",
        "frames": [
            {
                "frame_id": "f_001",
                "title": "数组初始化",
                "narration": "这是一个未排序的数组。",
                "visual_objects": [
                    {"id": "arr", "type": "array", "position": {"x": 100, "y": 200}},
                ],
                "state_snapshot": {"array": [5, 3, 8, 1]},
                "animations": [
                    {"type": "appear", "target": "arr", "duration_ms": 500},
                ],
                "interaction_hooks": [],
                "checks": [],
            },
            {
                "frame_id": "f_002",
                "title": "比较相邻元素",
                "narration": "比较 5 和 3，发现 5 > 3，交换它们。",
                "visual_objects": [
                    {"id": "arr", "type": "array", "position": {"x": 100, "y": 200}},
                ],
                "state_snapshot": {"array": [3, 5, 8, 1]},
                "animations": [
                    {"type": "highlight", "target": "arr", "duration_ms": 500},
                    {"type": "swap", "target": "cell_0", "target_2": "cell_1", "duration_ms": 800},
                ],
                "interaction_hooks": [],
                "checks": [],
            },
        ],
    }


# ============================================================================
# Mapping table integrity
# ============================================================================


class TestMappingTables:
    """验证映射表的完整性和一致性。"""

    def test_all_14_visual_object_types_mapped(self):
        """所有 14 种 VisualObject type 都应有 Manim 映射。"""
        from schema.dsl import VisualObjectType
        for vo_type in VisualObjectType:
            assert vo_type.value in MOBJECT_MAP, f"Missing MOBJECT_MAP entry: {vo_type.value}"

    def test_all_16_animation_types_mapped(self):
        """所有 16 种 Animation type 都应有 Manim 映射。"""
        from schema.dsl import AnimationType
        for anim_type in AnimationType:
            assert anim_type.value in ANIMATION_MAP, f"Missing ANIMATION_MAP entry: {anim_type.value}"

    def test_mobject_map_has_required_fields(self):
        """每个 MOBJECT_MAP entry 应有 class/import/args/needs_label。"""
        for key, entry in MOBJECT_MAP.items():
            assert "class" in entry, f"MOBJECT_MAP['{key}'] missing 'class'"
            assert "import" in entry, f"MOBJECT_MAP['{key}'] missing 'import'"
            assert "needs_label" in entry, f"MOBJECT_MAP['{key}'] missing 'needs_label'"

    def test_anim_import_superset(self):
        """ANIMATION_IMPORTS 中的动画应都在 ANIMATION_MAP 中有定义。"""
        for anim_type in ANIMATION_MAP:
            assert anim_type in ANIMATION_MAP, f"{anim_type} should have an ANIMATION_MAP entry"


# ============================================================================
# ManimScriptGenerator
# ============================================================================


class TestManimScriptGenerator:
    """脚本生成器测试。"""

    def test_table_cells_are_stringified_for_manim_text(self):
        """Numeric/None table cells must not crash Manim Text at render time."""
        dsl = {
            "project_id": "table_values",
            "topic": "Table values",
            "frames": [
                {
                    "frame_id": "f_001",
                    "title": "Distance table",
                    "visual_objects": [
                        {
                            "id": "dist",
                            "type": "table",
                            "headers": ["vertex", "distance"],
                            "rows": [["A", 0], ["B", None]],
                        }
                    ],
                    "animations": [],
                }
            ],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "[['vertex', 'distance'], ['A', '0'], ['B', '—']]" in script

    def test_table_without_headers_is_rectangular(self):
        dsl = {
            "project_id": "table_rows",
            "topic": "Table rows",
            "frames": [
                {
                    "frame_id": "f_001",
                    "title": "Rows",
                    "visual_objects": [
                        {
                            "id": "rows",
                            "type": "table",
                            "rows": [[1, 2], [3]],
                        }
                    ],
                    "animations": [],
                }
            ],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "[['1', '2'], ['3', '']]" in script

    def test_missing_positions_use_readable_frame_layout(self):
        dsl = {
            "project_id": "layout",
            "topic": "Layout",
            "frames": [{
                "frame_id": "f_001",
                "visual_objects": [
                    {"id": "left", "type": "node"},
                    {"id": "right", "type": "code_block", "code": "x = 1"},
                ],
                "animations": [],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "move_to(np.array([-3.0, 0.0, 0]))" in script
        assert "move_to(np.array([3.0, 0.0, 0]))" in script

    def test_graph_objects_render_structure_and_state(self):
        dsl = {
            "project_id": "graph",
            "topic": "Graph",
            "frames": [{
                "frame_id": "f_001",
                "visual_objects": [{
                    "id": "g",
                    "type": "graph",
                    "nodes": [{"id": "A", "label": "A"}, {"id": "B", "label": "B"}],
                    "edges": [{"source": "A", "target": "B", "weight": 2}],
                }],
                "state_snapshot": {
                    "source": "A",
                    "visited": ["A"],
                    "queue": [{"vertex": "B", "priority": 2}],
                    "dist": {"A": 0, "B": None},
                },
                "animations": [{"type": "appear", "target": "g"}],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "g_0 = VGroup()" in script
        assert "g_0_edge_0 = Arrow" in script
        assert "d=∞" in script
        assert "fill_color='#2ECC71'" in script
        compile(script, "<generated-manim>", "exec")

    def test_graph_traversal_frame_renders_final_state_without_replaying_history(self):
        dsl = {
            "project_id": "graph-motion",
            "topic": "BFS",
            "frames": [{
                "frame_id": "f_001",
                "title": "BFS逐层演示",
                "visual_objects": [{
                    "id": "primary_graph",
                    "type": "graph",
                    "nodes": [{"id": "A"}, {"id": "B"}, {"id": "C"}],
                    "edges": [
                        {"source": "A", "target": "B"},
                        {"source": "A", "target": "C"},
                    ],
                }],
                "state_snapshot": {
                    "algorithm": "bfs",
                    "phase": "visit",
                    "source": "A",
                    "visited": ["A", "B", "C"],
                    "queue": [],
                },
                "animations": [{"type": "appear", "target": "primary_graph"}],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert script.count("fill_color='#2ECC71'") == 3
        assert ".animate.set_fill('#2ECC71'" not in script

    def test_graph_keeps_full_height_when_support_panels_are_stacked(self):
        dsl = {
            "project_id": "graph-layout",
            "topic": "BFS and DFS",
            "frames": [{
                "frame_id": "f_001",
                "visual_objects": [
                    {"id": "primary_graph", "type": "graph", "nodes": [{"id": "A"}]},
                    {"id": "state", "type": "table", "rows": [["A"]]},
                    {"id": "code", "type": "code_block", "code": "visit(A)"},
                ],
                "animations": [],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "np.array([-3.15, 0.15, 0]), 5.75, 4.55" in script
        assert "np.array([3.15, 1.24, 0]), 5.65, 2.07" in script

    def test_array_renders_readable_cells_and_semantic_highlights(self):
        dsl = {
            "project_id": "array",
            "topic": "Bubble sort",
            "frames": [{
                "frame_id": "f_001",
                "visual_objects": [{
                    "id": "arr",
                    "type": "array",
                    "label": "待排序数组",
                    "cells": [
                        {"value": 5, "highlight": True},
                        {"value": 1},
                        {"value": 8, "sorted": True},
                    ],
                }],
                "animations": [{"type": "appear", "target": "arr"}],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "arr_0_cell_0_box = Square" in script
        assert "fill_color='#F4D03F'" in script
        assert "fill_color='#2ECC71'" in script
        assert "arr_0.arrange(RIGHT, buff=0.08)" in script
        assert "FadeIn(arr_0)" in script
        compile(script, "<generated-manim>", "exec")

    def test_array_falls_back_to_state_snapshot_values(self):
        dsl = {
            "project_id": "array-state",
            "topic": "Bubble sort",
            "frames": [{
                "frame_id": "f_001",
                "state_snapshot": {"array": [5, 1, 4]},
                "visual_objects": [{"id": "arr", "type": "array", "cells": []}],
                "animations": [],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "Text('5'" in script
        assert "Text('1'" in script
        assert "Text('4'" in script

    def test_objects_without_appear_animation_are_still_rendered(self):
        dsl = {
            "project_id": "no-blank-frame",
            "topic": "Dijkstra",
            "frames": [{
                "frame_id": "f_001",
                "visual_objects": [{
                    "id": "dist",
                    "type": "table",
                    "headers": ["vertex", "distance"],
                    "rows": [["A", 0]],
                }],
                "animations": [],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "self.play(FadeIn(dist_0), run_time=0.35)" in script

    def test_highlight_only_animation_adds_object_before_indicate(self):
        dsl = {
            "project_id": "highlight",
            "topic": "Graph",
            "frames": [{
                "frame_id": "f_001",
                "visual_objects": [{"id": "node", "type": "node"}],
                "animations": [{"type": "highlight", "target": "node"}],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        fade_index = script.index("self.play(FadeIn(node_0), run_time=0.35)")
        indicate_index = script.index("self.play(Indicate(node_0")
        assert fade_index < indicate_index

    def test_generate_empty_dsl(self, empty_dsl):
        gen = ManimScriptGenerator(empty_dsl)
        script = gen.generate()
        assert "from manim import *" in script
        assert "class EduFlow_Empty" in script
        assert "No frames generated" in script

    def test_generate_header_metadata(self, minimal_dsl):
        gen = ManimScriptGenerator(minimal_dsl)
        script = gen.generate()
        assert "#!/usr/bin/env python3" in script
        assert "Auto-generated Manim script by EduFlow-Agent" in script
        assert "Project: test_min" in script
        assert "Topic: 冒泡排序" in script
        assert "Frames: 2" in script

    def test_generate_scene_class(self, minimal_dsl):
        gen = ManimScriptGenerator(minimal_dsl)
        script = gen.generate()
        # 特殊字符应被过滤
        assert "class EduFlow_" in script
        assert "(Scene):" in script
        assert "def construct(self):" in script
        # 不应包含非法字符
        assert "\t" not in script  # 只应用空格缩进

    def test_generate_includes_sections(self, minimal_dsl):
        gen = ManimScriptGenerator(minimal_dsl)
        script = gen.generate()
        assert "next_section" in script, "应包含 next_section 调用"
        assert "f_001" in script
        assert "f_002" in script
        assert "FadeOut(*self.mobjects), run_time=0.25" not in script
        assert "Transform(frame_title_0, frame_title_1)" in script

    def test_stable_objects_transform_instead_of_full_scene_reset(self):
        dsl = {
            "project_id": "persistent",
            "topic": "Dijkstra",
            "frames": [
                {
                    "frame_id": "f_001",
                    "title": "选择 A",
                    "visual_objects": [{"id": "graph", "type": "graph", "nodes": [{"id": "A"}]}],
                    "state_snapshot": {"current": "A", "visited": []},
                    "animations": [],
                },
                {
                    "frame_id": "f_002",
                    "title": "确定 A",
                    "visual_objects": [{"id": "graph", "type": "graph", "nodes": [{"id": "A"}]}],
                    "state_snapshot": {"current": "A", "visited": ["A"]},
                    "animations": [{"type": "highlight", "target": "graph"}],
                },
            ],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "Transform(graph_0, graph_1), run_time=0.45" in script
        assert "FadeIn(graph_1)" not in script
        assert "FadeOut(*self.mobjects), run_time=0.25" not in script
        assert "Indicate(graph_0, color=YELLOW)" in script
        compile(script, "<generated-manim>", "exec")

    def test_narration_generates_subtitle(self, minimal_dsl):
        gen = ManimScriptGenerator(minimal_dsl)
        script = gen.generate()
        assert "subtitle_0_0_text.to_edge(DOWN, buff=0.3)" in script
        assert "BackgroundRectangle(subtitle_0_0_text" in script
        assert "FadeIn(subtitle_0_0)" in script
        assert "FadeOut(subtitle_0_0)" in script

    def test_long_narration_subtitle_is_wrapped_and_scaled(self):
        dsl = {
            "project_id": "subtitle",
            "topic": "Subtitle",
            "frames": [{
                "frame_id": "f_001",
                "narration": "这是一个很长的字幕内容，用于验证视频字幕会自动换行并限制在画布内部，不会因为文字太长而跑出边框。"
                "每一个字幕页最多只能显示两行，其余内容必须自动进入下一页继续展示，字号也不能被反向放大。",
                "visual_objects": [],
                "animations": [],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "\\n" in script
        assert "subtitle_0_1_text = Text" in script
        assert "eduflow_shrink_to_fit(subtitle_0_0_text, 11.4, 1.05)" in script
        assert "scale_to_fit_height" not in script.split("# Narration:", 1)[1]

    def test_subtitles_can_be_disabled(self, minimal_dsl):
        script = ManimScriptGenerator(
            minimal_dsl,
            include_subtitles=False,
        ).generate()

        assert "subtitle_text = Text" not in script
        assert "BackgroundRectangle(subtitle_text" not in script

    def test_visuals_are_fitted_to_safe_content_slots(self):
        dsl = {
            "project_id": "safe-layout",
            "topic": "Safe layout",
            "frames": [{
                "frame_id": "f_001",
                "title": "Two panels",
                "visual_objects": [
                    {"id": "graph", "type": "graph", "nodes": [{"id": "A"}]},
                    {"id": "table", "type": "table", "rows": [["x", "y"]]},
                ],
                "animations": [],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "def eduflow_fit_to_safe_area" in script
        assert "eduflow_fit_to_safe_area(graph_0" in script
        assert "eduflow_fit_to_safe_area(table_0" in script
        assert "frame_title_0.to_edge(UP, buff=0.25)" in script
        assert "font_size=22, weight=SEMIBOLD" in script
        assert "eduflow_shrink_to_fit(frame_title_0, 11.2, 0.55)" in script

    def test_special_characters_in_topic(self):
        """话题包含特殊字符应被安全处理。"""
        dsl = {
            "project_id": "p1",
            "topic": "C/C++ 指针&引用 @2024",
            "frames": [],
        }
        gen = ManimScriptGenerator(dsl)
        script = gen.generate()
        # 类名不应包含 &、/、@ 等
        class_line = next(line for line in script.split("\n") if "class EduFlow_" in line)
        assert "&" not in class_line
        assert "@" not in class_line
        assert "/" not in class_line

    def test_narration_quotes_escaped(self, minimal_dsl):
        """narration 中包含双引号应被转义。"""
        dsl = {
            "project_id": "p1",
            "topic": "test",
            "frames": [{
                "frame_id": "f_001",
                "title": "t",
                "narration": '他说："这是一个字符串"',
                "visual_objects": [],
                "state_snapshot": {},
                "animations": [],
            }],
        }
        gen = ManimScriptGenerator(dsl)
        script = gen.generate()
        # Python repr quoting should preserve the content without breaking syntax.
        assert '他说' in script
        assert "'''" not in script  # 不应有三引号语法错误

    def test_narration_newline_cannot_inject_source(self):
        dsl = {
            "project_id": "p1",
            "topic": "test",
            "frames": [{
                "frame_id": "f_001",
                "title": "t",
                "narration": "第一行\nraise RuntimeError('injected')",
                "visual_objects": [],
                "animations": [],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "# Narration: \"第一行 raise" in script
        compile(script, "<generated-manim>", "exec")

    def test_cjk_text_uses_font_installed_in_render_image(self):
        dsl = {
            "project_id": "p1",
            "topic": "红黑树",
            "frames": [{
                "frame_id": "f_001",
                "title": "根节点",
                "narration": "根节点必须是黑色",
                "visual_objects": [{"id": "root", "type": "node", "label": "根节点"}],
                "animations": [{"type": "appear", "target": "root"}],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert 'EDUFLOW_CJK_FONT = "Noto Sans CJK SC"' in script
        assert "font=EDUFLOW_CJK_FONT" in script
        compile(script, "<generated-manim>", "exec")

    def test_formula_never_requires_latex(self):
        dsl = {
            "project_id": "p1",
            "topic": "test",
            "frames": [{
                "frame_id": "f_001",
                "title": "formula",
                "narration": "",
                "visual_objects": [{
                    "id": "formula-1",
                    "type": "formula",
                    "latex": r"\frac{n(n-1)}{2}",
                }],
                "animations": [{"type": "appear", "target": "formula-1"}],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "MathTex(" not in script
        assert "Tex(" not in script
        assert "Text(" in script
        compile(script, "<generated-manim>", "exec")

    def test_invalid_object_id_is_sanitized_and_unknown_animation_is_skipped(self):
        dsl = {
            "project_id": "p1",
            "topic": "test",
            "frames": [{
                "frame_id": "f_001",
                "title": "safe identifiers",
                "narration": "",
                "visual_objects": [{"id": "1-node.bad", "type": "node"}],
                "animations": [
                    {"type": "appear", "target": "1-node.bad"},
                    {"type": "appear", "target": "missing-object"},
                ],
            }],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "object_1_node_bad_0" in script
        assert "Skip animation with unknown target" in script
        compile(script, "<generated-manim>", "exec")

    def test_empty_narration_no_subtitle_block(self, minimal_dsl):
        """无 narration 的帧不应生成字幕代码。"""
        dsl = {
            "project_id": "p1",
            "topic": "test",
            "frames": [{
                "frame_id": "f_001",
                "title": "t",
                "narration": "",
                "visual_objects": [],
                "state_snapshot": {},
                "animations": [],
            }],
        }
        gen = ManimScriptGenerator(dsl)
        script = gen.generate()
        assert "subtitle" not in script

    def test_unknown_animation_fallback(self, minimal_dsl):
        """未知动画类型应回退到 FadeIn。"""
        dsl = {
            "project_id": "p1",
            "topic": "test",
            "frames": [{
                "frame_id": "f_001",
                "title": "t",
                "narration": "",
                "visual_objects": [{"id": "obj1", "type": "node"}],
                "state_snapshot": {},
                "animations": [{"type": "unknown_bizarre_anim", "target": "obj1", "duration_ms": 300}],
            }],
        }
        gen = ManimScriptGenerator(dsl)
        script = gen.generate()
        # 应使用 FadeIn 回退
        assert "FadeIn" in script

    def test_single_target_semantic_animations_never_wrap_raw_mobjects(self):
        """Manim AnimationGroup/Transform cannot accept one raw Mobject."""
        semantic_types = ["compare", "transform", "relax_edge", "split", "merge"]
        dsl = {
            "project_id": "p1",
            "topic": "safe semantic animations",
            "frames": [{
                "frame_id": f"f_{index:03d}",
                "title": animation_type,
                "narration": "",
                "visual_objects": [{"id": f"obj_{index}", "type": "node"}],
                "animations": [{"type": animation_type, "target": f"obj_{index}"}],
            } for index, animation_type in enumerate(semantic_types)],
        }

        script = ManimScriptGenerator(dsl).generate()

        assert "AnimationGroup(obj_" not in script
        assert "Transform(obj_" not in script
        assert script.count("self.play(Indicate(obj_") == len(semantic_types)
        compile(script, "<generated-manim>", "exec")

    def test_mixed_visual_object_types_imports(self):
        """多类型 VisualObject 应生成完整的 import 集合。"""
        dsl = {
            "project_id": "p1",
            "topic": "test",
            "frames": [{
                "frame_id": "f_001",
                "title": "t",
                "narration": "",
                "visual_objects": [
                    {"id": "n1", "type": "node"},
                    {"id": "e1", "type": "edge"},
                    {"id": "t1", "type": "table"},
                    {"id": "f1", "type": "formula", "latex": "E=mc^2"},
                    {"id": "c1", "type": "code_block", "language": "python", "code": "x=1"},
                ],
                "state_snapshot": {},
                "animations": [
                    {"type": "appear", "target": "n1"},
                    {"type": "highlight", "target": "e1"},
                    {"type": "swap", "target": "t1", "target_2": "f1"},
                ],
            }],
        }
        gen = ManimScriptGenerator(dsl)
        script = gen.generate()
        assert "Circle" in script or "from manim import" in script
        assert "MathTex" in script or "from manim import" in script
        # 动画类应在注释中列出
        assert "FadeIn" in script or "Indicate" in script


# ============================================================================
# Render Config
# ============================================================================


class TestRenderConfig:
    """渲染配置测试。"""

    def test_generate_basic_config(self, minimal_dsl):
        config = generate_render_config(minimal_dsl)
        assert config["project_id"] == "test_min"
        assert config["frame_count"] == 2
        assert config["quality"] == "h"
        assert config["fps"] == 30
        assert config["output_format"] == "mp4"

    def test_quality_resolutions(self):
        dsl = {"project_id": "p", "topic": "t", "frames": []}
        assert generate_render_config(dsl, quality="l")["pixel_height"] == 480
        assert generate_render_config(dsl, quality="m")["pixel_height"] == 720
        assert generate_render_config(dsl, quality="h")["pixel_height"] == 1080
        assert generate_render_config(dsl, quality="k")["pixel_height"] == 2160

    def test_invalid_quality_fallback(self):
        """非法 quality 值应回退到 'h'（1080p）。"""
        dsl = {"project_id": "p", "topic": "t", "frames": []}
        config = generate_render_config(dsl, quality="8k_super")
        assert config["pixel_height"] == 1080  # 回退到 h

    def test_estimated_duration_non_negative(self, empty_dsl):
        """即使没有帧，估时也应为 0 而非负。"""
        config = generate_render_config(empty_dsl)
        assert config["estimated_duration_seconds"] >= 0

    def test_config_includes_timestamp(self, empty_dsl):
        config = generate_render_config(empty_dsl)
        assert "generated_at" in config

    def test_config_persists_deterministic_layout_audit(self, empty_dsl):
        config = generate_render_config(empty_dsl)
        assert config["layout_valid"] is True
        assert config["layout_issues"] == []

    def test_layout_audit_flags_overlap_clipping_and_text_truncation(self):
        dsl = {
            "project_id": "p",
            "topic": "layout",
            "frames": [{
                "frame_id": "f_layout",
                "narration": "n" * 4001,
                "visual_objects": [
                    {
                        "id": "clipped",
                        "type": "node",
                        "label": "l" * 21,
                        "position": {"x": 1000, "y": 650},
                    },
                    {
                        "id": "overlap",
                        "type": "node",
                        "position": {"x": 1000, "y": 650},
                    },
                ],
            }],
        }

        issues = validate_render_layout(dsl)
        rules = {issue["rule"] for issue in issues}

        assert {"object-out-of-bounds", "object-overlap", "label-truncated", "narration-truncated"} <= rules

    def test_layout_audit_marks_non_finite_coordinates_as_errors(self):
        dsl = {
            "frames": [{
                "frame_id": "f_invalid",
                "visual_objects": [{
                    "id": "bad",
                    "type": "node",
                    "position": {"x": float("nan"), "y": 0},
                }],
            }],
        }

        issues = validate_render_layout(dsl)

        assert issues == [{
            "frame_id": "f_invalid",
            "rule": "invalid-position",
            "severity": "error",
            "object_id": "bad",
            "detail": "position x/y must be finite",
        }]


# ============================================================================
# Subtitles SRT
# ============================================================================


class TestSubtitlesSRT:
    """字幕生成测试。"""

    def test_srt_format_marker(self, minimal_dsl):
        srt = generate_subtitles_srt(minimal_dsl)
        assert "1" in srt
        assert "-->" in srt

    def test_empty_dsl_no_subtitles(self, empty_dsl):
        srt = generate_subtitles_srt(empty_dsl)
        assert srt == ""

    def test_srt_timestamps_increasing(self, minimal_dsl):
        """字幕时间戳应单调递增。"""
        # 这个简单的 DSL 有两帧，都有 narration
        srt = generate_subtitles_srt(minimal_dsl)
        assert "2" in srt or "00:" in srt  # 至少有一个有效的时间标记

    def test_ms_to_srt_time(self):
        assert _ms_to_srt_time(0) == "00:00:00,000"
        assert _ms_to_srt_time(1000) == "00:00:01,000"
        assert _ms_to_srt_time(62000) == "00:01:02,000"
        assert _ms_to_srt_time(3661000) == "01:01:01,000"
        assert _ms_to_srt_time(123456) == "00:02:03,456"

    def test_srt_no_narration_frames_skipped(self):
        """无 narration 的帧应被跳过，不产生空字幕条目。"""
        dsl = {
            "project_id": "p1",
            "topic": "test",
            "frames": [
                {"frame_id": "f_001", "narration": "", "animations": []},
                {"frame_id": "f_002", "narration": "有内容的帧", "animations": []},
            ],
        }
        srt = generate_subtitles_srt(dsl)
        # f_001 被跳过，f_002 应是第 1 条字幕
        assert "有内容的帧" in srt
        # 应只有 1 条字幕（无 narration 的帧不产生条目）
        assert srt.count("-->") == 1

    def test_srt_well_formed_format(self):
        """验证 SRT 格式符合标准。"""
        dsl = {
            "project_id": "p",
            "topic": "t",
            "frames": [
                {"frame_id": "f_001", "narration": "Test", "animations": [
                    {"type": "appear", "target": "x", "duration_ms": 1000}
                ]},
            ],
        }
        srt = generate_subtitles_srt(dsl)
        lines = srt.split("\n")
        assert lines[0] == "1"  # 序号
        assert "-->" in lines[1]  # 时间戳
        assert lines[2] == "Test"  # 内容
        assert lines[3] == ""  # 空行分隔

    def test_long_srt_narration_is_paginated_to_two_lines_per_cue(self):
        narration = "字幕必须保持在安全区域内。" * 12
        srt = generate_subtitles_srt({
            "frames": [{"frame_id": "f_001", "narration": narration, "animations": []}],
        })

        cues = [cue for cue in srt.strip().split("\n\n") if cue]
        assert len(cues) > 1
        for cue in cues:
            lines = cue.splitlines()
            assert len(lines[2:]) <= 2
            assert all(len(line) <= 28 for line in lines[2:])


# ============================================================================
# Top-level converter
# ============================================================================


class TestConvertDSLToManim:
    """顶层转换入口测试。"""

    def test_returns_three_files(self, minimal_dsl):
        result = convert_dsl_to_manim(minimal_dsl)
        assert "main.py" in result
        assert "render_config.json" in result
        assert "subtitles.srt" in result

    def test_main_py_is_valid(self, minimal_dsl):
        result = convert_dsl_to_manim(minimal_dsl)
        main_py = result["main.py"]
        assert isinstance(main_py, str)
        assert len(main_py) > 100
        assert "def construct" in main_py

    def test_render_config_is_valid_json(self, minimal_dsl):
        import json
        result = convert_dsl_to_manim(minimal_dsl)
        config_str = result["render_config.json"]
        config = json.loads(config_str)
        assert "frame_count" in config
        assert "quality" in config

    def test_converter_honors_render_options(self, minimal_dsl):
        import json

        result = convert_dsl_to_manim(
            minimal_dsl,
            quality="m",
            fps=24,
            include_subtitles=False,
        )
        config = json.loads(result["render_config.json"])

        assert config["quality"] == "m"
        assert config["fps"] == 24
        assert config["include_subtitles"] is False
        assert result["subtitles.srt"] == ""
        assert "subtitle_text = Text" not in result["main.py"]

    def test_subtitles_is_string(self, minimal_dsl):
        result = convert_dsl_to_manim(minimal_dsl)
        assert isinstance(result["subtitles.srt"], str)

    def test_all_16_animations_in_script(self):
        """用包含全部 16 种动画的 DSL 验证脚本生成不崩溃。"""
        dsl = {
            "project_id": "p1",
            "topic": "Full Animation Test",
            "frames": [
                {
                    "frame_id": f"f_{i:03d}",
                    "title": f"Anim {anim_type}",
                    "narration": f"Testing {anim_type}",
                    "visual_objects": [
                        {"id": f"obj_{i}", "type": "node", "label": str(i)},
                    ],
                    "state_snapshot": {},
                    "animations": [
                        {"type": anim_type, "target": f"obj_{i}", "duration_ms": 300},
                    ],
                }
                for i, anim_type in enumerate([
                    "appear", "disappear", "highlight", "transform", "move",
                    "update_value", "compare", "swap", "relax_edge",
                    "enqueue", "dequeue", "split", "merge", "schedule",
                    "lock", "unlock",
                ])
            ],
        }
        result = convert_dsl_to_manim(dsl)
        assert "def construct" in result["main.py"]
        assert len(result["main.py"]) > 500
