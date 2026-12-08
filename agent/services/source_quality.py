"""Bind final quality findings to the material shown in a reviewed frame."""

import re

SOURCE_REVIEW_RULE = (
    "这些帧按教师问题解释指定资料。以 source_evidence 中该帧绑定的原文为准，"
    "保留源码的变量取值、分支方向和必要前提。通用算法惯例和题目范围外的扩展只可作为建议。"
    "帧摘要的省略不是成品缺陷，removed_state_keys 表示状态键已移除。"
    "若要阻断源码事实错误，令 finding=source_conflict，返回同一帧的 frame_id、"
    "fact_id、逐字 observed_text（完整 claim）和逐字 source_quote（与断言冲突的原文）。"
    "若要阻断实际旁白错误，令 finding=narration，逐字引用摘要或 claim 中的出错文字 observed_text，"
    "并解释问题。其他建议用 finding=advice。结构、状态和渲染门禁另由确定性检查与画面复核执行。"
)

SOURCE_ISSUE_FIELDS = {
    "finding": {"type": "string", "enum": ["source_conflict", "narration", "advice"]},
    "fact_id": {"type": "string", "maxLength": 80},
    "observed_text": {"type": "string", "maxLength": 1800},
    "source_quote": {"type": "string", "maxLength": 1200},
}


def narration_excerpt(text: str, limit: int = 400) -> tuple[str, bool]:
    """Use complete sentences from a long narration and disclose omission separately."""
    if len(text) <= limit:
        return text, False
    last_sentence_end = max(
        (match.end() for match in re.finditer(r"[。！？\n]|[.!?](?=\s|$)", text) if match.end() <= limit),
        default=0,
    )
    return text[:last_sentence_end].rstrip(), True


def frame_fact_evidence(frames: list[dict]) -> dict:
    """Expose only the previously checked facts attached to reviewed frames."""
    facts = {}
    for frame in frames:
        for proof in frame.get("sentence_citation_refs", []):
            evidence = [{key: ref[key] for key in ("title", "locator", "quote")}
                        for ref in proof["evidence_refs"]]
            facts[proof["fact_id"]] = {"claim": proof["claim"], "evidence": evidence}
    return facts


def source_issue(issue: dict, frames: dict, facts: dict) -> dict:
    """A model finding can block only when its actual review input contains its anchors."""
    if issue.get("severity") != "high":
        return issue
    frame_id = issue.get("frame_id")
    frame = frames.get(frame_id, {}) if isinstance(frame_id, str) else {}
    observed = issue.get("observed_text")
    if isinstance(observed, str) and observed.strip():
        frame_facts = {fid: facts[fid] for fid in frame.get("fact_ids", []) if fid in facts}
        if issue.get("finding") == "source_conflict":
            fact_id = issue.get("fact_id")
            fact = frame_facts.get(fact_id, {}) if isinstance(fact_id, str) else {}
            quote = issue.get("source_quote")
            if (observed == fact.get("claim") and isinstance(quote, str) and quote.strip()
                    and any(quote in ref["quote"] for ref in fact["evidence"])):
                return {**issue, "repairable": False}
        if (issue.get("finding") == "narration" and issue.get("type") in {"narration_error", "incomplete_narration"}
                and (observed in frame.get("narration", "")
                     or any(observed in fact["claim"] for fact in frame_facts.values()))):
            return issue
    return {**issue, "severity": "medium", "advisory_reason": "finding_not_bound_to_reviewed_frame"}
