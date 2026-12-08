"""Frames Generator — DSL 逐帧推演生成器。

首次生成与局部重生成使用同一帧生成实现。
生成交互式教学推演 DSL（frames + parameters）。
保持与旧流程完全一致的产出格式。
"""

from __future__ import annotations

import logging
from typing import Any

from .base import BaseGenerator
from .registry import register_generator

logger = logging.getLogger(__name__)

# ============================================================================
# 直接复用 agents/prompts.py 的 CODER_SYSTEM_PROMPT
# ============================================================================


def _get_coder_prompt() -> str:
    """延迟导入 CODER_SYSTEM_PROMPT，避免模块加载时依赖 agent 包。"""
    from agents.prompts import CODER_SYSTEM_PROMPT
    return CODER_SYSTEM_PROMPT


# ============================================================================
# 推演帧输出 Schema
# ============================================================================


FRAMES_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "frames": {
            "type": "array",
            "minItems": 1,
            "maxItems": 12,
            "items": {
                "type": "object",
                "properties": {
                    "frame_id": {"type": "string", "maxLength": 40},
                    "title": {"type": "string", "maxLength": 80},
                    "learning_goal": {"type": "string", "maxLength": 180},
                    "narration": {"type": "string", "maxLength": 360},
                    "visual_objects": {
                        "type": "array",
                        "maxItems": 4,
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "type": {
                                    "type": "string",
                                    "enum": [
                                        "node", "edge", "array", "linked_list", "tree",
                                        "graph", "table", "code_block", "memory_block",
                                        "process", "timeline", "formula", "mindmap",
                                    ],
                                },
                                "label": {"type": "string"},
                                "graph_role": {
                                    "type": "string",
                                    "enum": ["primary", "derived", "secondary"],
                                },
                                "cells": {"type": "array", "maxItems": 32},
                                "nodes": {
                                    "type": "array",
                                    "maxItems": 32,
                                    "items": {"type": "object"},
                                },
                                "edges": {
                                    "type": "array",
                                    "maxItems": 64,
                                    "items": {"type": "object"},
                                },
                                "root_id": {"type": "string"},
                                "headers": {"type": "array", "maxItems": 12},
                                "rows": {"type": "array", "maxItems": 32},
                                "language": {"type": "string"},
                                "code": {"type": "string", "maxLength": 1800},
                                "highlight_lines": {"type": "array", "maxItems": 12},
                                "latex": {"type": "string"},
                                "node_type": {"type": "string"},
                                "source": {"type": "string"},
                                "target": {"type": "string"},
                                "weight": {"type": "number"},
                                "directed": {"type": "boolean"},
                                "blocks": {"type": "array", "maxItems": 16},
                                "pid": {"type": "string"},
                                "state": {"type": "string"},
                                "attributes": {"type": "object"},
                                "title": {"type": "string"},
                                "content": {"type": "string", "maxLength": 1200},
                                "events": {"type": "array", "maxItems": 16},
                                "root": {
                                    "type": "object",
                                    "properties": {
                                        "name": {"type": "string"},
                                        "label": {"type": "string"},
                                    },
                                },
                                "children": {
                                    "type": "array",
                                    "maxItems": 16,
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "name": {"type": "string"},
                                            "label": {"type": "string"},
                                            "children": {
                                                "type": "array",
                                                "items": {"type": "object"},
                                            },
                                        },
                                    },
                                },
                                "position": {"type": "object"},
                                "style": {"type": "object"},
                            },
                            "required": ["id", "type"],
                        },
                    },
                    "state_snapshot": {"type": "object"},
                    "animations": {
                        "type": "array",
                        "maxItems": 6,
                        "items": {
                            "type": "object",
                            "properties": {
                                "type": {
                                    "type": "string",
                                    "enum": [
                                        "appear", "disappear", "highlight", "transform", "move",
                                        "update_value", "compare", "swap", "relax_edge", "enqueue",
                                        "dequeue", "split", "merge", "schedule", "lock", "unlock",
                                    ],
                                },
                                "target": {"type": "string"},
                                "target_2": {"type": "string"},
                                "duration_ms": {"type": "integer"},
                                "params": {"type": "object"},
                                "from_value": {},
                                "to_value": {},
                            },
                            "required": ["type", "target"],
                        },
                    },
                    "interaction_hooks": {
                        "type": "array",
                        "maxItems": 3,
                        "items": {
                            "type": "object",
                            "properties": {
                                "type": {"type": "string", "enum": ["slider", "select", "switch", "button"]},
                                "param": {"type": "string"},
                                "label": {"type": "string"},
                                "range": {"type": "array", "maxItems": 2},
                                "options": {"type": "array", "items": {"type": "string"}, "maxItems": 16},
                                "default": {},
                            },
                            "required": ["type", "param"],
                        },
                    },
                    "checks": {
                        "type": "array",
                        "maxItems": 3,
                        "items": {
                            "type": "object",
                            "properties": {
                                "type": {"type": "string", "enum": ["distance_consistency", "state_consistency", "invariant", "boundary"]},
                                "rule": {"type": "string", "maxLength": 500},
                            },
                            "required": ["type", "rule"],
                        },
                    },
                    "depends_on_parameters": {
                        "type": "array",
                        "maxItems": 8,
                        "items": {"type": "string", "maxLength": 80},
                    },
                },
                "required": ["frame_id", "title", "narration", "visual_objects", "state_snapshot"],
            },
        },
        "parameters": {
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "label": {"type": "string"},
                    "param_type": {"type": "string"},
                    "default_value": {},
                    "current_value": {},
                    "constraints": {"type": "object"},
                    "visibility": {"type": "string", "enum": ["student", "teacher"]},
                    "recompute_scope": {"type": "string", "enum": ["local", "all_frames"]},
                    "affects_frame_ids": {
                        "type": "array",
                        "maxItems": 12,
                        "items": {"type": "string", "maxLength": 40},
                    },
                },
                "required": ["key", "label", "param_type", "recompute_scope"],
            },
        },
        "assets": {"type": "array", "maxItems": 12},
    },
    "required": ["frames"],
}


class FramesGenerator(BaseGenerator):
    """DSL 逐帧推演生成器。

    产出完整 RenderScript，并支持指定范围内的帧替换。
    这是提供向后兼容性的关键模块。
    """

    module_id = "frames"
    display_name = "推演脚本"
    description = "生成结构化教学推演脚本（逐帧 DSL），可用于视频导出和步骤预览"
    icon = "play"
    category = "interactive"
    priority = 3
    version = "1.0.0"

    temperature = 0.3
    # 每次只生成最多 3 帧；单批 8K 足够且可避免一次 32K 长响应阻塞 SSE。
    max_tokens = 8192

    @property
    def output_schema(self) -> dict[str, Any]:
        return FRAMES_OUTPUT_SCHEMA

    def get_system_prompt(self) -> str:
        return _get_coder_prompt()

    async def generate(
        self,
        teaching_plan: dict[str, Any],
        knowledge_graph: dict[str, Any],
        user_input: str,
        constraints: dict[str, Any],
        project_id: str,
        existing_outputs: dict[str, Any] | None = None,
        *,
        frame_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        from agents.llm_client import call_llm_structured
        from agents.nodes import generate_frames_dsl

        result = await generate_frames_dsl({
            **(frame_context or {}),
            "teaching_plan": teaching_plan,
            "knowledge_graph": knowledge_graph,
            "user_input": user_input,
            "constraints": constraints,
            "project_id": project_id,
            "retrieval": (frame_context or {}).get("retrieval") or {"sources": knowledge_graph.get("sources", [])},
            "coder_batch_mode": True,
        }, llm_call=call_llm_structured)
        if frame_context is not None and "raw_coder_output" in result:
            frame_context["raw_coder_output"] = result["raw_coder_output"]
        return result["dsl"]

    def validate(self, output: dict[str, Any]) -> list[dict[str, Any]]:
        """校验 DSL 帧结构（复用现有 validate_dsl 逻辑）。"""
        issues: list[dict[str, Any]] = super().validate(output)
        if any(i["severity"] == "high" and i["type"] == "schema_error" for i in issues):
            return issues

        frames = output.get("frames", [])
        if not isinstance(frames, list):
            issues.append({
                "severity": "high",
                "type": "invalid_frames",
                "description": f"frames 应为列表，实际为 {type(frames).__name__}",
            })
            return issues
        if len(frames) == 0:
            issues.append({
                "severity": "high",
                "type": "empty_frames",
                "description": "DSL 没有任何帧",
            })
            return issues

        # 检查帧是否为合法对象列表
        for i, f in enumerate(frames):
            if not isinstance(f, dict):
                issues.append({
                    "severity": "high",
                    "type": "invalid_frame_object",
                    "description": f"Frame at index {i} is not a dict: {type(f).__name__}",
                })

        # 检查帧 ID 唯一性
        frame_ids = [f.get("frame_id", "") if isinstance(f, dict) else "" for f in frames]
        if len(frame_ids) != len(set(frame_ids)):
            issues.append({
                "severity": "high",
                "type": "duplicate_frame_ids",
                "description": "存在重复的 frame_id",
            })

        # 检查每帧必要字段（非 dict 帧已在上面标记，此处跳过避免崩溃）
        for i, frame in enumerate(frames):
            if not isinstance(frame, dict):
                continue
            fid = frame.get("frame_id", f"index_{i}")
            if not frame.get("narration"):
                issues.append({
                    "severity": "low",
                    "type": "empty_narration",
                    "description": f"帧 {fid} 缺少讲解文本 (narration)",
                })
            vos = frame.get("visual_objects", [])
            if len(vos) == 0:
                from services.teaching_evidence import _canonical_gap_frame

                pack = output.get("teaching_evidence_pack") or {}
                if _canonical_gap_frame(frame, pack):
                    continue
                issues.append({
                    "severity": "low",
                    "type": "empty_visuals",
                    "description": f"帧 {fid} 没有 visual_objects",
                })

        return issues


# ── 自动注册 ──────────────────────────────────────────────────

register_generator(FramesGenerator())
logger.info("FramesGenerator 已注册 (module_id=frames)")
