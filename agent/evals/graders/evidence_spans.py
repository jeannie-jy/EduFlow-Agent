"""Offline recall against frozen, source-qualified evidence ranges.

Gold annotations define the necessary evidence, not this grader. Matching exact
canonical ranges does not independently certify the annotation's semantics.
"""

from __future__ import annotations

import re

from services.teaching_evidence import digest

PROTOCOL = "case_round_robin_top5_before_expansion_v1"
LOCATOR = re.compile(r"(.+);char:(\d+)-(\d+)\Z")


def validate_gold(facts: list[dict], documents: dict) -> None:
    ids = set()
    for fact in facts:
        fid = fact.get("gold_fact_id")
        if not isinstance(fid, str) or not fid or fid in ids or not fact.get("statement"):
            raise ValueError("invalid_gold_identity")
        ids.add(fid)
        groups = fact.get("evidence_groups")
        if not isinstance(groups, list) or not groups:
            raise ValueError("missing_joint_evidence_groups")
        for group in groups:
            if not isinstance(group, list) or not group:
                raise ValueError("missing_equivalent_evidence_ranges")
            for span in group:
                try:
                    text = documents[span["source_id"]]["sections"][span["locator"]]
                    start, end = span["start"], span["end"]
                    valid = (type(start) is int and type(end) is int and 0 <= start < end <= len(text)
                             and span["quote"] == text[start:end])
                except (KeyError, TypeError):
                    valid = False
                if not valid:
                    raise ValueError("gold_range_not_exact_canonical_text")


def _ranges(chunks: list[dict], bindings: list[dict], documents: dict) -> list[tuple]:
    """Validate each envelope against the extraction pinned by the run receipt."""
    lookup = {}
    for binding in bindings:
        key = (binding["source_key"], str(binding["version"]))
        document = documents[binding["source_id"]]
        if (key in lookup or not all(key) or binding["document_sha256"] != digest(document)):
            raise ValueError("invalid_or_changed_source_binding")
        lookup[key] = binding["source_id"]
    ranges = []
    for chunk in chunks:
        match = LOCATOR.fullmatch(str(chunk.get("locator", "")))
        source = lookup.get((chunk.get("source_key"), str(chunk.get("version", ""))))
        if match is None or source is None:
            raise ValueError("unqualified_chunk_range")
        locator, start, end = match[1], int(match[2]), int(match[3])
        text = documents[source]["sections"].get(locator)
        if not isinstance(text, str) or not 0 <= start < end <= len(text) or chunk.get("content") != text[start:end]:
            raise ValueError("chunk_range_not_exact_canonical_text")
        ranges.append((source, locator, start, end))
    return ranges


def _covered(span: dict, ranges: list[tuple]) -> bool:
    # Multiple adjacent chunks may supply a continuous required range. A gap
    # cannot be filled by a same-page hit or an unrelated overlapping excerpt.
    cursor = span["start"]
    for source, locator, start, end in sorted(ranges, key=lambda row: row[2]):
        if source != span["source_id"] or locator != span["locator"] or end <= cursor:
            continue
        if start > cursor:
            continue
        cursor = max(cursor, end)
        if cursor >= span["end"]:
            return True
    return False


def measure(facts: list[dict], chunks: list[dict] | None, bindings: list[dict], documents: dict) -> dict:
    validate_gold(facts, documents)
    if chunks is None:
        return {"recall": None, "hits": None, "required": len(facts), "reason": "stage_not_observed"}
    try:
        ranges = _ranges(chunks, bindings, documents)
    except (KeyError, TypeError, ValueError) as error:
        return {"recall": None, "hits": None, "required": len(facts), "reason": str(error)}
    matched = [fact["gold_fact_id"] for fact in facts
               if all(any(_covered(span, ranges) for span in group) for group in fact["evidence_groups"])]
    return {"recall": len(matched) / len(facts) if facts else None,
            "hits": len(matched), "required": len(facts), "matched_fact_ids": matched, "reason": None}


def diagnose(facts: list[dict], retrieval: dict, bindings: list[dict], documents: dict) -> dict:
    trace = retrieval.get("trace", {})
    ranked = trace.get("case_ranked_chunks") if trace.get("case_ranking_protocol") == PROTOCOL else None
    initial_context = trace.get("initial_expanded_context", trace.get("expanded_context"))
    stages = {
        "initial_candidate": measure(facts, trace.get("candidate_chunks"), bindings, documents),
        "initial_top5": measure(facts, ranked[:5] if isinstance(ranked, list) else None, bindings, documents),
        "initial_context": measure(facts, initial_context, bindings, documents),
        "final_context": measure(facts, trace.get("expanded_context"), bindings, documents),
    }
    rounds = []
    for event in retrieval.get("fact_revision", {}).get("retrievals", []):
        round_trace = event.get("trace") or {}
        rows = round_trace.get("case_ranked_chunks") if round_trace.get("case_ranking_protocol") == PROTOCOL else None
        rounds.append({"round": event["round"], "focus_goal_ids": event.get("focus_goal_ids"),
                       "candidate": measure(facts, round_trace.get("candidate_chunks"), bindings, documents),
                       "top5": measure(facts, rows[:5] if isinstance(rows, list) else None, bindings, documents),
                       "context": measure(facts, round_trace.get("expanded_context"), bindings, documents)})
    return {"schema_version": "source-span-recall-v1", "ranking_protocol": PROTOCOL,
            "measurement": "frozen_gold_exact_source_ranges", "stages": stages, "repair_rounds": rounds,
            "semantic_annotation_verified_by_grader": False, "formal_acceptance_passed": False,
            "model_calls": 0}
