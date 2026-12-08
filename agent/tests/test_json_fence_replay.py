"""Real saved JSON payloads; no supplier calls or semantic acceptance claims."""

import json
from pathlib import Path

import pytest

from agents.llm_client import _extract_and_parse_json


@pytest.mark.parametrize("number", [137, 138, 160, 161])
def test_valid_recorded_frame_json_keeps_embedded_code_fences(number):
    folder = Path(__file__).parents[1] / "evals/datasets/evidence_json_fence_20261110"
    text = (folder / f"frames-{number}.json").read_text(encoding="utf-8")
    assert "```" in text
    assert _extract_and_parse_json(text) == json.loads(text)


def test_valid_json_preserves_literal_bom_and_nul_string_values():
    value = {"code": "literal \ufeff marker", "text": "literal \x00 marker"}
    assert _extract_and_parse_json(json.dumps(value, ensure_ascii=False)) == value


def test_outer_markdown_wrapper_still_accepts_json_with_embedded_fences():
    value = {"code": "```julia\nx = 1\n```"}
    assert _extract_and_parse_json("```json\n" + json.dumps(value) + "\n```") == value
