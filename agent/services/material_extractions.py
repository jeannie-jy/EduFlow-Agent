"""Immutable extraction registry owned by the material, never by uploaded text."""

from __future__ import annotations

import re


def extraction_keys(material) -> list[str]:
    """Include the current legacy key while migrating older material rows."""
    keys = [getattr(material, "extraction_key", None)]
    for entry in getattr(material, "extraction_history", None) or []:
        if isinstance(entry, dict):
            keys.append(entry.get("storage_key"))
    return list(dict.fromkeys(key for key in keys if isinstance(key, str) and key))


def register_extraction(material, *, key: str, digest: str, parser_version: str) -> None:
    """Assign a new JSON value; do not mutate SQLAlchemy JSON in place."""
    from services.unstructured_material import READABLE_PARSER_VERSIONS

    if parser_version not in READABLE_PARSER_VERSIONS or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid extraction identity")
    expected = f"material-extractions/{material.id}/{parser_version}-{digest}.json"
    if key != expected:
        raise ValueError("Extraction key does not belong to material")
    history = list(getattr(material, "extraction_history", None) or [])
    current = getattr(material, "extraction_key", None)
    if current and not any(entry.get("storage_key") == current for entry in history):
        history.append({
            "storage_key": current,
            "sha256": getattr(material, "extraction_sha256", None),
            "parser_version": getattr(material, "parser_version", None),
        })
    entry = {"storage_key": key, "sha256": digest, "parser_version": parser_version}
    existing = next((item for item in history if item.get("storage_key") == key), None)
    if existing is not None and existing != entry:
        raise ValueError("Extraction identity cannot be overwritten")
    if existing is None:
        history.append(entry)
    material.extraction_history = history
