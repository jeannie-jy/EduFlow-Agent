"""Validation and chunk projection for local material indexing.

This module creates candidate chunks only. It never writes an index or makes
embedding calls; the owner must explicitly request those later.
"""

from __future__ import annotations

from pathlib import Path

MAX_INDEX_CHARS = 40_000_000
MAX_INDEX_CHUNKS = 100_000


def validate_index_result(value: object) -> dict:
    """Validate untrusted sandbox output before privileged DB insertion."""
    if not isinstance(value, dict):
        raise ValueError("index result must be an object")
    chunks = value.get("chunks")
    warnings = value.get("warnings")
    total_chars = value.get("total_chars")
    if not isinstance(chunks, list) or len(chunks) > MAX_INDEX_CHUNKS:
        raise ValueError("index chunk count exceeds the limit")
    if not isinstance(total_chars, int) or not 0 <= total_chars <= MAX_INDEX_CHARS:
        raise ValueError("index text length exceeds the limit")
    if not isinstance(warnings, list) or len(warnings) > 10_000 or any(
        not isinstance(item, str) or len(item) > 200 for item in warnings
    ):
        raise ValueError("index warnings exceed the schema boundary")
    if any(
        not isinstance(chunk, dict)
        or not isinstance(chunk.get("section"), str)
        or len(chunk["section"]) > 500
        or not isinstance(chunk.get("locator"), str)
        or len(chunk["locator"]) > 100
        or not isinstance(chunk.get("content"), str)
        or not chunk["content"].strip()
        or len(chunk["content"]) > 1200
        for chunk in chunks
    ):
        raise ValueError("index chunk exceeds the schema boundary")
    return {"chunks": chunks, "warnings": warnings, "total_chars": total_chars}


def extract_index_chunks(path: Path, *, parser_version: str | None = None) -> dict:
    """Return all text chunks with stable parent location and OCR warnings."""
    from services.unstructured_material import chunks_from_document, extract_document

    return chunks_from_document(extract_document(path, parser_version=parser_version))
