"""Validated canonical positions; never synthesize missing source text."""

from services.material_indexing import validate_chunk_structure


def canonical_position(source: dict, start: int, end: int) -> dict | None:
    """Only structured, exact-range chunks support section-local text ordering."""
    if not source.get("parent_key") or not source.get("block_id"):
        return None
    try:
        validate_chunk_structure(source)
    except (ValueError, TypeError):
        return None
    content = source.get("content", "")
    if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(content)
            or not source.get("source_id") or not source.get("version")):
        return None
    section, bounds = source["locator"].split(";char:")
    base = int(bounds.split("-")[0])
    return {"source_id": source["source_id"], "version": source["version"],
            "section_locator": section, "start": base + start, "end": base + end,
            "use": "textual_order_only"}


def bound_position(source: dict | None, ref: dict) -> dict | None:
    """Resolve a position only for the exact excerpt in the bound source."""
    if not source or source.get("locator") != ref["locator"]:
        return None
    start, end = ref["start"], ref["end"]
    if source.get("content", "")[start:end] != ref["quote"]:
        return None
    return canonical_position(source, start, end)
