from copy import deepcopy

import pytest

from services.comparison_artifact import normalize_comparison
from services.draft_delivery import WATERMARK, build_draft_snapshot
from services.module_quality import _field_paths
from services.teaching_evidence import ensure_exportable


def test_stable_ids_survive_renames_and_legacy_columns_migrate():
    original = {"algorithms": [{"name": "CSMA/CD（协议）"}, {"name": "CSMA/CA（协议）"}],
                "comparison_table": [{"dimension": "场景", "CSMA/CD": "有线", "CSMA/CA": "无线"}]}
    migrated = normalize_comparison(original)
    assert migrated["comparison_table"][0]["values"] == {"object_1": "有线", "object_2": "无线"}
    migrated["algorithms"][0]["name"] = "新显示名称"
    assert normalize_comparison(migrated)["comparison_table"][0]["values"]["object_1"] == "有线"
    assert "id" not in original["algorithms"][0]


def test_dynamic_table_cells_are_reviewable_without_exposing_ids():
    from generators.comparison_generator import COMPARISON_OUTPUT_SCHEMA

    paths = _field_paths({"algorithms": [{"id": "a", "name": "A"}],
                         "comparison_table": [{"dimension": "cost", "values": {"a": "low"}}]}, COMPARISON_OUTPUT_SCHEMA)
    assert '["comparison_table", 0, "values", "a"]' in paths
    assert '["algorithms", 0, "id"]' not in paths


@pytest.mark.parametrize("strict", [False, True])
def test_draft_export_preserves_formal_evidence_and_marks_every_frame(strict):
    source = {"topic": "draft", "constraints": {"knowledge_scope": "selected_materials" if strict else "open"},
              "generation_stop_reason": "visual_evidence_unverified", "frames": [
                  {"frame_id": "f1", "title": "已清理画面", "narration": "事实", "visual_objects": []}],
              "visual_draft_frames": [{"frame_id": "f1", "title": "补充示意", "narration": "待核对", "visual_objects": []}]}
    original = deepcopy(source)
    result = build_draft_snapshot({"module_diagnostics": {"frames": source}})
    assert result["frames"][0]["title"] == "草稿 · " + ("已清理画面" if strict else "补充示意")
    assert result["delivery_status"] == "draft_pending_review"
    assert all(frame["narration"].startswith(WATERMARK) for frame in result["frames"])
    assert result["frames"][0]["visual_objects"][-1]["id"] == "draft_watermark"
    ensure_exportable(result, allow_draft=True)
    with pytest.raises(ValueError, match="草稿"):
        ensure_exportable(result)
    altered = deepcopy(result)
    altered["frames"][0]["visual_objects"] = []
    with pytest.raises(ValueError, match="标识"):
        ensure_exportable(altered, allow_draft=True)
    with pytest.raises(ValueError):
        ensure_exportable(source)
    assert source == original


async def test_saving_draft_does_not_replace_project():
    import uuid
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from api.versions import save_version
    from db.models import Project

    p = Project(id=uuid.uuid4(), title="formal", dsl_snapshot={"input_content": "original"})
    session = SimpleNamespace(get=AsyncMock(return_value=p),
        execute=AsyncMock(return_value=MagicMock(scalar=lambda: 0)), add=MagicMock(), flush=AsyncMock())
    result = await save_version(str(p.id), {"delivery_status": "draft_pending_review"}, "draft", session, update_current=False)
    assert result["id"]
    assert p.current_version_id is None
    assert p.dsl_snapshot == {"input_content": "original"}
