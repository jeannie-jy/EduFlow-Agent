"""Fail-closed structural citation checks for selected teaching materials.

This verifies that every narration sentence points to an actual retrieved
chunk, that claimed page numbers agree with that chunk, and that concrete
numbers do not appear out of thin air. It is not an entailment or factuality
judge; only a source-aware review can certify paraphrased claims.
"""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

_TAG = re.compile(r"【E([1-9][0-9]*)】")
_SENTENCE_END = re.compile(r"(?<=[。！？!?；;])|\n+")
_PAGE_CLAIM = re.compile(r"第\s*([1-9][0-9]*)\s*页|\bpage\s*([1-9][0-9]*)\b", re.I)
_NUMBER = re.compile(r"(?<![A-Za-z0-9])\d+(?:\.\d+)?(?![A-Za-z0-9])")
_INDEX_FORMULA = re.compile(r"(?<![A-Za-z0-9])\d+\s*[A-Za-z](?:\s*[+\-]\s*\d+)?(?![A-Za-z0-9])")
_THETA_CLAIM = re.compile(r"(?<![A-Za-z])(?:Θ|theta)\s*\(", re.I)
_LOCATOR = re.compile(r"^(page|slide):([1-9][0-9]*)(?:;|$)")
_NUMBER_WORDS = {
    "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four",
    "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
    "10": "ten",
}


def _source_label(source: dict[str, Any]) -> str:
    title = str(source.get("title") or "资料").strip()[:80]
    match = _LOCATOR.match(str(source.get("locator") or ""))
    if not match:
        return f"《{title}》片段 {str(source.get('chunk_id'))[:8]}"
    unit = "页" if match.group(1) == "page" else "张幻灯片"
    return f"《{title}》第{match.group(2)}{unit}"


def _unsupported_numbers(claim: str, sources: list[dict[str, Any]]) -> set[str]:
    # Page labels are checked separately against the exact chunk locator.
    without_pages = _PAGE_CLAIM.sub("", claim)
    evidence = " ".join(str(source.get("content") or "") for source in sources)
    evidence_numbers = set(_NUMBER.findall(evidence))
    for digit, word in _NUMBER_WORDS.items():
        if re.search(rf"(?<![A-Za-z]){word}(?![A-Za-z])", evidence, re.I):
            evidence_numbers.add(digit)
    return set(_NUMBER.findall(without_pages)) - evidence_numbers


def _unsupported_index_formulas(claim: str, source: dict[str, Any]) -> set[str]:
    """Keep diagram node values from masquerading as an index formula."""
    without_pages = _PAGE_CLAIM.sub("", claim)
    evidence = re.sub(r"\s+", "", str(source.get("content") or "")).casefold()
    formulas = {re.sub(r"\s+", "", match).casefold()
                for match in _INDEX_FORMULA.findall(without_pages)}
    return {formula for formula in formulas if formula not in evidence}


def check_material_citations(
    dsl: dict[str, Any], sources: list[dict[str, Any]], *, render: bool = False,
    frame_ids: set[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Return a copied DSL and bounded failure reasons; never invent a citation.

    `【E1】` refers to the first retrieved chunk, not to a source as a whole.
    A page claim and the citation must agree within the *same sentence*.
    """
    result = deepcopy(dsl)
    issues: list[str] = []
    frames = result.get("frames")
    if not isinstance(frames, list) or not frames:
        return result, ["no_frames"]
    for frame_index, frame in enumerate(frames):
        if not isinstance(frame, dict):
            issues.append(f"frame_{frame_index}:invalid_frame")
            continue
        if frame_ids is not None and str(frame.get("frame_id")) not in frame_ids:
            continue
        narration = str(frame.get("narration") or "").strip()
        segments = [part.strip() for part in _SENTENCE_END.split(narration) if part.strip()]
        if not segments:
            issues.append(f"frame_{frame_index}:empty_narration")
            continue
        cited: list[dict[str, Any]] = []
        rendered: list[str] = []
        for sentence_index, sentence in enumerate(segments):
            tags = [int(value) for value in _TAG.findall(sentence)]
            if not tags or any(index > len(sources) for index in tags):
                issues.append(f"frame_{frame_index}:sentence_{sentence_index}:missing_or_unknown_chunk")
                continue
            if len(tags) != 1:
                issues.append(f"frame_{frame_index}:sentence_{sentence_index}:ambiguous_multiple_chunks")
                continue
            referenced = [sources[index - 1] for index in dict.fromkeys(tags)]
            if any(not source.get("chunk_id") or not _LOCATOR.match(str(source.get("locator") or ""))
                   for source in referenced):
                issues.append(f"frame_{frame_index}:sentence_{sentence_index}:unlocatable_chunk")
                continue
            claim = _TAG.sub("", sentence).strip()
            if not claim:
                issues.append(f"frame_{frame_index}:sentence_{sentence_index}:empty_claim")
                continue
            claims = {match.group(1) or match.group(2) for match in _PAGE_CLAIM.finditer(claim)}
            locators = {str(source["locator"]).split(";", 1)[0].split(":", 1)[1]
                        for source in referenced}
            if claims and not claims.issubset(locators):
                issues.append(f"frame_{frame_index}:sentence_{sentence_index}:wrong_page")
            if _unsupported_numbers(claim, referenced):
                issues.append(f"frame_{frame_index}:sentence_{sentence_index}:unsupported_number")
            if _unsupported_index_formulas(claim, referenced[0]):
                issues.append(f"frame_{frame_index}:sentence_{sentence_index}:unsupported_formula")
            if (_THETA_CLAIM.search(claim)
                    and not _THETA_CLAIM.search(str(referenced[0].get("content") or ""))):
                issues.append(f"frame_{frame_index}:sentence_{sentence_index}:unsupported_asymptotic_bound")
            cited.extend(referenced)
            for index in tags:
                sentence = sentence.replace(f"【E{index}】", f"（{_source_label(sources[index - 1])}）")
            rendered.append(sentence)
        if cited and _unsupported_numbers(str(frame.get("title") or ""), cited):
            issues.append(f"frame_{frame_index}:unsupported_title_number")
        frame["citation_refs"] = [
            {"chunk_id": str(source["chunk_id"]), "source_id": source.get("source_id"),
             "version": source.get("version"), "locator": source.get("locator")}
            for source in {str(item["chunk_id"]): item for item in cited}.values()
        ]
        if render:
            frame["narration"] = "".join(rendered)
    if issues:
        return result, issues[:30]
    result["citation_audit"] = {
        "status": "locator_checked_not_semantically_verified",
        "rendered": render,
        "frame_count": len(frames) if frame_ids is None else len(frame_ids),
    }
    return result, []
