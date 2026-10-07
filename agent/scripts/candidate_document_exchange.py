"""Offline-only, source/profile-bound exchange; not a business extraction.

Hashes verify a trusted handoff, not authorship or factual correctness.
The envelope deliberately has no top-level production parser_version.
"""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
from pathlib import Path

PROFILE = "pdf-reading-order-candidate-v1"
SCHEMA = "candidate-document-exchange-v1"


def implementation_hashes() -> dict[str, str]:
    from services import pdf_reading_order, unstructured_material, unstructured_pdf_fast

    return {module.__name__: hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
            for module in (pdf_reading_order, unstructured_material, unstructured_pdf_fast)}


def encode_exchange(document: dict, source_sha256: str, implementation: dict[str, str]) -> bytes:
    from scripts.verify_candidate_document_pipeline import check_pipeline

    if (not re.fullmatch(r"[a-f0-9]{64}", source_sha256) or not implementation
            or any(not re.fullmatch(r"[a-f0-9]{64}", digest) for digest in implementation.values())):
        raise ValueError("Invalid candidate provenance")
    checks = check_pipeline(document)
    envelope = {"schema": SCHEMA, "profile": PROFILE, "source_sha256": source_sha256,
                "implementation_sha256": implementation, "document_sha256": checks["extraction_sha256"],
                "document": document, "production_eligible": False}
    return json.dumps(envelope, ensure_ascii=False, sort_keys=True).encode("utf-8")


def decode_exchange(encoded: bytes, *, expected_sha256: str, source_sha256: str,
                    implementation: dict[str, str], max_bytes: int) -> dict:
    from scripts.verify_candidate_document_pipeline import check_pipeline

    if len(encoded) > max_bytes or hashlib.sha256(encoded).hexdigest() != expected_sha256:
        raise ValueError("Candidate exchange size/digest mismatch")
    envelope = json.loads(encoded)
    if (not isinstance(envelope, dict) or envelope.get("schema") != SCHEMA
            or envelope.get("profile") != PROFILE or envelope.get("production_eligible") is not False
            or envelope.get("source_sha256") != source_sha256
            or envelope.get("implementation_sha256") != implementation):
        raise ValueError("Candidate exchange source/profile mismatch")
    document = envelope.get("document")
    checks = check_pipeline(document)
    if envelope.get("document_sha256") != checks["extraction_sha256"]:
        raise ValueError("Candidate document digest mismatch")
    return document


async def load_exchange(store, key: str, *, expected_sha256: str, source_sha256: str,
                        implementation: dict[str, str], max_bytes: int) -> dict:
    from services.artifact_store import normalize_artifact_key

    if not normalize_artifact_key(key).startswith("candidate-exchanges/"):
        raise ValueError("Candidate-only artifact namespace required")
    with tempfile.TemporaryDirectory(prefix="eduflow-candidate-exchange-") as folder:
        path = Path(folder) / "exchange.json"
        await store.get_file(key, path)
        if path.stat().st_size > max_bytes:
            raise ValueError("Candidate exchange exceeds limit")
        encoded = path.read_bytes()
    return decode_exchange(encoded, expected_sha256=expected_sha256, source_sha256=source_sha256,
                           implementation=implementation, max_bytes=max_bytes)
