"""Validation and chunk projection for local material indexing.

This module creates candidate chunks only. It never writes an index or makes
embedding calls; the owner must explicitly request those later.
"""

from __future__ import annotations

import re
from pathlib import Path

MAX_INDEX_CHARS = 40_000_000
MAX_INDEX_CHUNKS = 100_000


def validate_chunk_structure(chunk: dict) -> None:
    keys = {"content_kind", "parent_key", "block_id", "heading_path"}
    if not keys.intersection(chunk):
        return  # Historical chunks keep their existing representation/checksum.
    if (not keys.issubset(chunk) or not isinstance(chunk["content_kind"], str)
            or chunk["content_kind"] not in {"paragraph", "code", "formula", "table", "caption"}
            or any(not isinstance(chunk[key], str) or not re.fullmatch(r"[0-9a-f]{64}", chunk[key]) for key in ("parent_key", "block_id"))
            or not isinstance(chunk["heading_path"], list) or len(chunk["heading_path"]) > 8
            or any(not isinstance(name, str) or not name or len(name) > 200 for name in chunk["heading_path"])):
        raise ValueError("Invalid chunk structure")
    match = re.fullmatch(r"(?:page|slide|section):[1-9][0-9]*;char:([0-9]+)-([0-9]+)", chunk.get("locator", ""))
    if not match or int(match[2]) - int(match[1]) != len(chunk.get("content", "")):
        raise ValueError("Structured chunk content does not match its canonical range")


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
    for chunk in chunks:
        validate_chunk_structure(chunk)
    return {"chunks": chunks, "warnings": warnings, "total_chars": total_chars}


def extract_index_chunks(path: Path, *, parser_version: str | None = None) -> dict:
    """Return all text chunks with stable parent location and OCR warnings."""
    from services.unstructured_material import chunks_from_document, extract_document

    return chunks_from_document(extract_document(path, parser_version=parser_version))
