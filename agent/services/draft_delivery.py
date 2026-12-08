"""Explicit watermarked exports, isolated from evidence-certified delivery."""
from copy import deepcopy

from services.teaching_evidence import digest

WATERMARK = "草稿 · 待核对 · 非资料核验通过成果"


def verify_draft_snapshot(dsl: dict) -> None:
    if (dsl.get("delivery_status") != "draft_pending_review" or not dsl.get("draft_provenance")
            or not dsl.get("frames")):
        raise ValueError("草稿缺少来源或标识")
    for frame in dsl["frames"]:
        if not str(frame.get("narration", "")).startswith(WATERMARK) or not any(
            obj.get("id") == "draft_watermark" and obj.get("content") == WATERMARK
            for obj in frame.get("visual_objects", [])
        ):
            raise ValueError("草稿标识已丢失，不能导出")


def build_draft_snapshot(snapshot: dict) -> dict:
    source = (snapshot.get("module_diagnostics") or {}).get("frames") or (snapshot.get("module_outputs") or {}).get("frames")
    if not isinstance(source, dict):
        raise ValueError("没有可预览的推演草稿")
    strict = (source.get("constraints") or snapshot.get("constraints") or {}).get("knowledge_scope") == "selected_materials"
    frames = source.get("frames", []) if strict else source.get("visual_draft_frames", source.get("frames", []))
    if not frames:
        raise ValueError("没有可预览的推演草稿")
    # Build a new render artifact. The original evidence and failure receipt
    # remain in project diagnostics and are never edited or marked passed.
    result = {key: deepcopy(source[key]) for key in ("schema_version", "project_id", "topic", "teaching_plan", "parameters") if key in source}
    result.update(frames=deepcopy(frames), assets=[], constraints={"knowledge_scope": "open"},
                  delivery_status="draft_pending_review",
                  draft_provenance={"source_sha256": digest(source), "source_scope": "selected_materials" if strict else "open",
                                    "evidence_status": (source.get("visual_evidence_audit") or {}).get("status", "pending"),
                                    "source_stop_reason": source.get("generation_stop_reason")})
    for frame in result["frames"]:
        frame["title"] = "草稿 · " + str(frame.get("title", ""))
        frame["narration"] = WATERMARK + "。" + str(frame.get("narration", ""))
        frame.setdefault("visual_objects", []).append({"id": "draft_watermark", "type": "card",
            "title": "草稿 · 待核对", "content": WATERMARK})
    result["artifact_version"] = digest(result)[:16]
    return result
