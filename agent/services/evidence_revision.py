"""Preserve immutable facts while adding bounded, independently located evidence."""

from __future__ import annotations

import hashlib

from services.teaching_evidence import validate_pack


def source_identity(source: dict) -> tuple[str, str, str]:
    return (str(source.get("source_id") or source.get("source_key")),
            str(source.get("chunk_id")), str(source.get("version")))


def raw_facts_for_catalog(pack: dict, sources: list[dict]) -> list[dict]:
    """Rebind only display tags; v2 fact identity excludes mutable E numbering."""
    positions = {source_identity(source): index for index, source in enumerate(sources, 1)}
    raw = []
    for fact in pack["facts"]:
        refs = []
        for ref in fact["evidence_refs"]:
            key = (str(ref["source_id"]), str(ref["chunk_id"]), str(ref["version"]))
            position = positions.get(key)
            if position is None:
                raise ValueError("protected_fact_evidence_missing")
            source = sources[position - 1]
            if (source.get("locator") != ref["locator"]
                    or hashlib.sha256(source["content"].encode()).hexdigest() != ref["content_sha256"]
                    or source["content"][ref["start"]:ref["end"]] != ref["quote"]):
                raise ValueError("protected_fact_evidence_changed")
            resolved = {"tag": f"E{position}", "quote": ref["quote"]}
            if pack.get("schema_version") in {"teaching_evidence_v2", "teaching_evidence_v3"}:
                resolved.update(quote_start=ref["start"], quote_end=ref["end"])
            refs.append(resolved)
        raw.append({"statement": fact["base_statement"], "premises": fact["premises"],
                    "goal_ids": fact["goal_ids"], "evidence_refs": refs,
                    **({"component_ids": fact["component_ids"]} if "component_ids" in fact else {})})
    return raw


def merge_evidence_catalog(pack: dict, old_sources: list[dict], new_sources: list[dict], *, max_chars: int) -> tuple[list[dict], dict]:
    validate_pack(pack, old_sources)
    protected = {(str(ref["source_id"]), str(ref["chunk_id"]), str(ref["version"]))
                 for fact in pack["facts"] for ref in fact["evidence_refs"]}
    old = {source_identity(source): source for source in old_sources}
    if len(old) != len(old_sources):
        raise ValueError("duplicate_evidence_identity")
    for source in new_sources:
        prior = old.get(source_identity(source))
        if prior is not None and (prior["content"] != source["content"] or prior.get("locator") != source.get("locator")):
            raise ValueError("changed_evidence_identity")
    selected = [source for source in old_sources if source_identity(source) in protected]
    used = sum(len(source["content"]) for source in selected)
    if used > max_chars:
        return old_sources, {"status": "protected_context_exceeds_budget", "new_evidence_count": 0}
    seen = {source_identity(source) for source in selected}
    added, excluded = 0, []
    for source in [*new_sources, *old_sources]:
        key = source_identity(source)
        if key in seen:
            continue
        if used + len(source["content"]) > max_chars:
            excluded.append({"source_id": key[0], "chunk_id": key[1], "version": key[2], "reason": "context_budget"})
            continue
        selected.append(source)
        seen.add(key)
        used += len(source["content"])
        added += key not in old
    raw_facts_for_catalog(pack, selected)  # Fail before a consumer loses protected evidence.
    return selected, {"status": "ok", "new_evidence_count": added, "context_chars": used,
                      "protected_source_count": len(protected), "excluded_sources": excluded}
