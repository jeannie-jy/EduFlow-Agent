import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from schema.algorithm_trace import validate_algorithm_snapshot
from services.teaching_evidence import apply_pack, build_pack, ensure_exportable
from tools.finalize_dsl import _safe_frame, finalize_dsl


def fixture():
    return json.loads((Path(__file__).parent / "fixtures/algorithm_replays/bubble_fact_delivery_development.json").read_text(encoding="utf-8"))


def test_actual_development_frames_keep_fact_selection_through_finalization():
    data = fixture()
    pack = build_pack(data["raw_facts"], data["sources"], data["plan"])
    dsl = finalize_dsl({"project_id": "replay", "topic": data["topic"], "frames": data["raw_frames"],
                        "assets": [], "parameters": [], "knowledge_graph": {"sources": data["sources"]}})
    assert len(dsl["frames"]) == 6 and all(f.get("fact_ids") for f in dsl["frames"])
    delivered = apply_pack(dsl, pack, data["sources"])
    assert delivered["citation_audit"]["status"] == "structure_checked"
    assert delivered["citation_audit"]["missing_component_ids"] == []
    assert not delivered["citation_audit"]["semantic_entailment_verified"]
    ensure_exportable(delivered)


def test_generic_material_snapshot_is_not_an_algorithm_version_error():
    assert validate_algorithm_snapshot({"schema_version": "material-locate-v1", "step": "locate"}) == []
    assert validate_algorithm_snapshot({"schema_version": "bad-algorithm-version", "algorithm": "bfs"})


def test_visual_fallback_retains_untrusted_ids_but_never_authorizes_unknown_facts():
    data = fixture()
    frame = deepcopy(data["raw_frames"][0])
    frame["visual_objects"] = [{"id": "bad", "type": "unsupported_visual"}]
    frame["state_snapshot"] = {"schema_version": "bad-algorithm-version", "algorithm": "bfs"}
    frame["fact_ids"] = ["F" + "0" * 64]
    fallback = _safe_frame(frame, index=0, frame_id=frame["frame_id"])
    dsl = finalize_dsl({"project_id": "replay", "topic": data["topic"], "frames": [fallback]})
    assert dsl["frames"][0]["fact_ids"] == frame["fact_ids"]
    assert not dsl["frames"][0]["visual_objects"]
    pack = build_pack(data["raw_facts"], data["sources"], data["plan"])
    checked = apply_pack(dsl, pack, data["sources"])
    assert checked["citation_audit"]["rejected_frame_ids"] == [frame["frame_id"]]
    assert checked["frames"]  # Explicit evidence-gap notices remain deliverable.
    assert all((item.get("state_snapshot") or {}).get("evidence_status") == "missing_evidence"
               and not item.get("fact_ids") and not item.get("visual_objects")
               for item in checked["frames"])
    assert frame["frame_id"] not in {item["frame_id"] for item in checked["frames"]}
    again = apply_pack(checked, pack, data["sources"])
    assert again["citation_audit"]["rejected_frame_ids"] == [frame["frame_id"]]
    with pytest.raises(ValueError):
        ensure_exportable(again)
    again["frames"] = [data["raw_frames"][0]]
    repaired = apply_pack(again, pack, data["sources"])
    assert repaired["citation_audit"]["rejected_frame_ids"] == []


@pytest.mark.asyncio
async def test_frames_module_replays_real_coder_output_without_losing_required_facts():
    from generators.frames_generator import FramesGenerator

    data = fixture()
    pack = build_pack(data["raw_facts"], data["sources"], data["plan"])
    with (patch("agents.nodes._generate_coder_batches", new=AsyncMock(return_value={"frames": data["raw_frames"], "parameters": []})),
          patch("agents.nodes._review_material_visuals", new=AsyncMock(side_effect=lambda dsl, state: dsl))):
        result = await FramesGenerator().generate(teaching_plan=data["plan"],
            knowledge_graph={"sources": data["sources"], "teaching_evidence_pack": pack},
            user_input=data["topic"], constraints={"knowledge_scope": "selected_materials"}, project_id="replay")
    assert len(result["frames"]) == 6
    assert result["citation_audit"]["status"] == "structure_checked"
    ensure_exportable(result)
