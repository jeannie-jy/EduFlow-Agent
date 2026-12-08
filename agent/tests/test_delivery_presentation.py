from copy import deepcopy

from services.delivery_presentation import delivery_view
from services.project_persistence import module_delivery_status


def test_missing_evidence_is_a_reviewable_draft_and_keeps_original_receipt():
    source = {"module_outputs": {"quiz": {}}, "module_errors": {"frames": "failed", "video": "依赖模块未成功: frames"},
              "module_quality": {"frames": {"issues": [{"type": "incomplete_material_evidence"}, {"type": "frame_quality"}]}},
              "module_diagnostics": {"frames": {"frames": [{"frame_id": "f1"}], "constraints": {"knowledge_scope": "open"}}}}
    original = deepcopy(source)
    view = delivery_view(source)
    assert view["module_errors"] == {}
    assert set(view["module_drafts"]) == {"frames", "video"}
    assert source == original
    assert module_delivery_status(source) == "review_pending"


def test_execution_and_content_failures_are_not_disguised_as_drafts():
    snapshot = {"module_errors": {"frames": "failed"}, "module_diagnostics": {"frames": {"frames": [{}]}},
                "module_quality": {"frames": {"issues": [{"type": "incomplete_material_evidence"}, {"type": "state_inconsistency"}]}}}
    assert delivery_view(snapshot)["module_errors"] == snapshot["module_errors"]
    assert module_delivery_status(snapshot) == "failed"
