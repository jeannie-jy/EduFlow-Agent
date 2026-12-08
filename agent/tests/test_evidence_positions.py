import json
from copy import deepcopy
from pathlib import Path

import pytest

from services.evidence_positions import canonical_position
from services.evidence_review import review_input
from services.fact_presentation import presentation_evidence
from services.fact_selectors import choices
from services.visual_evidence import _payload


def recorded_sources():
    path = Path(__file__).parents[1] / "evals/datasets/evidence_text_order_20261110/regression.json"
    return json.loads(path.read_text(encoding="utf-8"))["sources"]


def test_recorded_spans_keep_exact_quotes_and_expose_text_positions_only():
    sources = recorded_sources()
    refs = [{key: source[key] for key in ("source_id", "version", "chunk_id", "locator")}
            | {"quote": source["content"], "start": 0, "end": len(source["content"])}
            for source in sources]
    pack = {"goals": [], "facts": [{"fact_id": "f", "statement": "Text order",
            "premises": [], "component_ids": [], "evidence_refs": refs}]}
    payload = review_input(pack, sources)
    positions = [span["canonical_position"] for span in payload["spans"]]
    assert positions[0]["end"] <= positions[1]["start"]
    assert all(pos["use"] == "textual_order_only" for pos in positions)
    assert [span["quote"] for span in payload["spans"]] == [ref["quote"] for ref in refs]
    assert all("canonical_position" not in ref for ref in refs)
    # Without the authoritative catalog, locator strings alone grant no position evidence.
    assert all("canonical_position" not in span for span in review_input(pack)["spans"])
    changed = deepcopy(sources)
    changed[0]["content"] = "x" * len(changed[0]["content"])
    assert "canonical_position" not in review_input(pack, changed)["spans"][0]


@pytest.mark.parametrize("change", ["legacy", "length", "parent", "source", "version", "bounds", "bool"])
def test_unvalidated_positions_are_not_exposed(change):
    source = deepcopy(recorded_sources()[0])
    start, end = 0, len(source["content"])
    if change == "legacy":
        source.pop("block_id")
    elif change == "length":
        source["content"] += "x"
    elif change == "parent":
        source["parent_key"] = "untrusted"
    elif change in {"source", "version"}:
        source["source_id" if change == "source" else "version"] = ""
    elif change == "bounds":
        end += 1
    else:
        start = False
    assert canonical_position(source, start, end) is None


def test_positions_preserve_source_version_section_and_quote_offsets():
    source = recorded_sources()[0]
    pos = canonical_position(source, 2, 9)
    assert pos == {"source_id": source["source_id"], "version": source["version"],
                   "section_locator": "section:1", "start": 1010, "end": 1017,
                   "use": "textual_order_only"}


def test_recorded_order_references_are_available_when_selecting_and_reviewing_visuals():
    sources = recorded_sources()
    refs = [
        {key: source[key] for key in ("source_id", "version", "chunk_id", "locator")}
        | {"tag": f"E{i}", "title": "bfs.jl", "quote": source["content"], "start": 0,
           "end": len(source["content"])}
        for i, source in enumerate(sources, 1)
    ]
    pack = {"facts": [{"fact_id": "f", "statement": "Text order", "premises": [], "goal_ids": ["g1"],
                      "evidence_refs": refs}]}
    dsl = {"frames": [{"frame_id": "f_001", "fact_ids": ["f"]}]}
    payload = _payload(dsl, pack, "test", sources)
    first, second = payload["quoted_spans"]
    assert first["canonical_position"]["end"] <= second["canonical_position"]["start"]
    excerpts = presentation_evidence(pack, sources)["facts"][0]["excerpts"]
    assert [excerpt["quote"] for excerpt in excerpts] == [first["quote"], second["quote"]]
    assert [excerpt["canonical_position"] for excerpt in excerpts] == [
        first["canonical_position"], second["canonical_position"]]
    for source, span in zip(sources, payload["quoted_spans"], strict=True):
        assert span["quote"] == source["content"]
        options = choices(source)
        assert options
        assert all(option["canonical_position"]["use"] == "textual_order_only" for option in options)
    changed = deepcopy(sources)
    changed[0]["content"] = "x" * len(changed[0]["content"])
    assert "canonical_position" not in _payload(dsl, pack, "test", changed)["quoted_spans"][0]
    assert "canonical_position" not in presentation_evidence(pack, changed)["facts"][0]["excerpts"][0]
