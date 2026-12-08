"""Algorithm Comparison Generator — 算法对比生成器。

对同一问题域的 2-3 种算法进行多维度对比分析，
生成并排对比表和场景推荐。
"""

from __future__ import annotations

import logging
from typing import Any

from .base import BaseGenerator
from .registry import register_generator

logger = logging.getLogger(__name__)


COMPARISON_SYSTEM_PROMPT = """你是教学对比分析专家。根据教学目标、主题和概念选择2至3个同类对象。
先确定一个比较目的及对象类别，算法与算法、协议与协议、设备与设备比较。
不把交换机与CSMA/CD等不同层面的对象作为互相替代的选项。
比较维度必须适合本主题，不强制使用算法复杂度。至少4个有意义的维度。
每个对象提供稳定唯一id、名称、描述、优缺点；每个维度覆盖所有对象。
comparison_table每行包含dimension以及values，values将对象id映射到说明文本。
对象名称只是展示文字，关联必须使用id；dimensions与表格dimension逐字一致。
给出清晰的适用场景与选型结论，事实矛盾需要修正，不能仅改名掩盖类别错误。
"""


COMPARISON_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "topic": {"type": "string"},
        "algorithms": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "pros": {"type": "array", "items": {"type": "string"}},
                    "cons": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "description", "pros", "cons"],
            },
        },
        "dimensions": {"type": "array", "items": {"type": "string"}},
        "comparison_table": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "dimension": {"type": "string"},
                    "values": {"type": "object", "additionalProperties": {"type": "string"}},
                },
                "required": ["dimension"],
                "additionalProperties": {"type": "string"},
            },
        },
        "scenario_analysis": {"type": "string"},
    },
    "required": ["topic", "algorithms", "dimensions", "comparison_table", "scenario_analysis"],
}


class ComparisonGenerator(BaseGenerator):
    """算法对比生成器。

    对同一问题域的算法进行多维度对比分析。
    """

    module_id = "comparison"
    display_name = "对比分析"
    description = "按当前主题对算法、概念、机制、协议阶段或方案进行多维对比"
    icon = "comparison"
    category = "visual"
    priority = 6
    version = "1.0.0"

    temperature = 0.2
    max_tokens = 8192

    @property
    def output_schema(self) -> dict[str, Any]:
        return COMPARISON_OUTPUT_SCHEMA

    def get_system_prompt(self) -> str:
        return COMPARISON_SYSTEM_PROMPT + (
            "\n以以下规则覆盖示例格式：每个对象必须提供唯一稳定id（如object_1）。"
            "comparison_table每行只含dimension和values；values是对象id到比较说明的映射。"
            "对象改名不得改变id。dimensions必须与表格dimension逐字一致。"
            "先确定一个明确比较目的和同类对象：访问控制协议与协议比较，设备与设备比较。"
            "不得把交换机设备与CSMA/CD等协议当作同类备选方案。"
            "维度按主题选择，非算法主题不要强行使用时间/空间复杂度。"
        )

    async def generate(self, **kwargs):
        from services.comparison_artifact import normalize_comparison

        return normalize_comparison(await super().generate(**kwargs))

    def _build_context(
        self,
        teaching_plan: dict[str, Any],
        knowledge_graph: dict[str, Any],
        user_input: str,
        constraints: dict[str, Any],
    ) -> dict[str, Any]:
        concepts = knowledge_graph.get("concepts", [])
        concept_names = [c.get("name", "") for c in concepts]

        return {
            "topic": user_input,
            "objectives": teaching_plan.get("objectives", []),
            "concepts": concept_names,
            "approach": teaching_plan.get("teaching_approach", ""),
        }

    def validate(self, output: dict[str, Any]) -> list[dict[str, Any]]:
        from services.comparison_artifact import normalize_comparison

        output = normalize_comparison(output) if isinstance(output, dict) else output
        issues = super().validate(output)
        if any(i["severity"] == "high" and i["type"] == "schema_error" for i in issues):
            return issues

        algorithms = output.get("algorithms", [])
        if len(algorithms) < 2:
            issues.append({"severity": "high", "type": "too_few_algorithms",
                           "description": f"需要至少 2 个算法进行对比，当前 {len(algorithms)} 个"})
        if len(algorithms) > 5:
            issues.append({"severity": "low", "type": "too_many_algorithms",
                           "description": f"对比算法过多 ({len(algorithms)} 个)，建议 2-3 个"})

        for i, algo in enumerate(algorithms):
            if not isinstance(algo, dict):
                issues.append({
                    "severity": "high",
                    "type": "invalid_algo_object",
                    "description": f"Algorithm at index {i} is not a dict: {type(algo).__name__}",
                })
                continue
            name = algo.get("name", f"algo_{i}")
            pros = algo.get("pros", [])
            cons = algo.get("cons", [])
            if len(pros) < 2:
                issues.append({"severity": "low", "type": "few_pros",
                               "description": f"算法 {name} 的优点不足 ({len(pros)} 条)"})
            if len(cons) < 1:
                issues.append({"severity": "low", "type": "no_cons",
                               "description": f"算法 {name} 没有列出缺点，缺乏客观性"})
            if not algo.get("description"):
                issues.append({"severity": "medium", "type": "missing_description",
                               "description": f"算法 {name} 缺少描述"})

        dimensions = output.get("dimensions", [])
        if len(dimensions) < 4:
            issues.append({"severity": "medium", "type": "too_few_dimensions",
                           "description": f"对比维度不足 ({len(dimensions)} 个)，建议至少 4 个"})

        table = output.get("comparison_table", [])
        if not isinstance(table, list):
            issues.append({"severity": "high", "type": "invalid_table",
                           "description": f"comparison_table 应为列表，实际为 {type(table).__name__}"})
            return issues
        algo_names = {a["id"]: a.get("name", a["id"]) for a in algorithms if isinstance(a, dict)}
        if len(algo_names) != len(algorithms):
            issues.append({"severity": "high", "type": "duplicate_comparison_id", "description": "比较对象ID必须唯一"})
        for row in table:
            if not isinstance(row, dict):
                continue
            for object_id, name in algo_names.items():
                if object_id not in row.get("values", {}):
                    issues.append({"severity": "high", "type": "missing_algo_in_row",
                                   "description": f"维度 '{row.get('dimension', '?')}' 缺少算法 {name} 的数据"})

        scenario = output.get("scenario_analysis", "")
        if len(scenario) < 30:
            issues.append({"severity": "low", "type": "short_analysis",
                           "description": "场景分析过短，建议给出具体的选型建议"})

        return issues


register_generator(ComparisonGenerator())
logger.info("ComparisonGenerator 已注册 (module_id=comparison)")
