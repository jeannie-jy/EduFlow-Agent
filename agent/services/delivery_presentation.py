"""Separate reviewable evidence drafts from execution/content failures."""
from copy import deepcopy


def delivery_view(snapshot: dict) -> dict:
    result = deepcopy(snapshot)
    errors = dict(result.get("module_errors") or {})
    frames = (result.get("module_diagnostics") or {}).get("frames")
    report = (result.get("module_quality") or {}).get("frames") or {}
    issues = report.get("issues") or []
    allowed = {"empty_visuals", "incomplete_material_evidence", "missing_material_component", "frame_quality", "frame_score"}
    evidence_only = (any(issue.get("type") in {"incomplete_material_evidence", "missing_material_component"} for issue in issues)
                     and all(issue.get("type") in allowed for issue in issues))
    drafts = dict(result.get("module_drafts") or {})
    if isinstance(frames, dict) and frames.get("frames") and evidence_only:
        if "frames" in errors:
            drafts["frames"] = "草稿已生成，资料支持尚待核对"
            errors.pop("frames")
        if errors.get("video", "").startswith("依赖模块未成功: frames"):
            drafts["video"] = "可使用带标识的推演草稿预览并制作草稿视频"
            errors.pop("video")
    result["module_errors"] = errors
    result["module_drafts"] = drafts
    return result
