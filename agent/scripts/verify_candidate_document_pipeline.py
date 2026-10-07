"""Offline candidate through the real adapter, preview and chunk pipeline.

This creates only a diagnostic report, never a publishable extraction/receipt.
Run inside the credential-free material sandbox, not a business worker.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from pathlib import Path

from services.unstructured_material import (
    chunks_from_document,
    extract_document,
    preview_from_document,
    validate_document,
)
from services.unstructured_pdf_fast import preserve_pdf_elements


def check_pipeline(document: dict) -> dict:
    """Reject broken page boundaries/offsets, not merely count chunks."""
    encoded = json.dumps(document, ensure_ascii=False, sort_keys=True).encode("utf-8")
    restored = validate_document(json.loads(encoded))
    if restored != document:
        raise ValueError("Extraction round-trip changed")
    preview = preview_from_document(restored)
    expected_preview = "\n".join(s["content"] for s in restored["sections"])[:100_000]
    if preview["raw_text"] != expected_preview:
        raise ValueError("Preview diverges from complete extraction")
    sections = {s["locator"]: s for s in restored["sections"]}
    if not sections or len(sections) != len(restored["sections"]) or any(
        not re.fullmatch(r"page:[1-9][0-9]*", locator) for locator in sections
    ):
        raise ValueError("Candidate requires unique physical PDF pages")
    chunks = chunks_from_document(restored)["chunks"]
    spans: dict[str, list[tuple[int, int]]] = {locator: [] for locator in sections}
    normalized = {locator: "\n".join(line.rstrip() for line in s["content"].splitlines()).strip()
                  for locator, s in sections.items()}
    for chunk in chunks:
        match = re.fullmatch(r"(page:[1-9][0-9]*);char:([0-9]+)-([0-9]+)", chunk["locator"])
        if match is None or match[1] not in sections:
            raise ValueError("Chunk lost its physical page")
        locator, start, end = match[1], int(match[2]), int(match[3])
        content = normalized[locator]
        if (not 0 <= start < end <= len(content) or chunk["content"] != content[start:end].strip()
                or chunk["section"] != sections[locator]["section"][:500]):
            raise ValueError("Chunk offsets/content diverge from source page")
        spans[locator].append((start, end))
    for locator, ranges in spans.items():
        cursor = 0
        for start, end in sorted(ranges):
            if normalized[locator][cursor:start].strip():
                raise ValueError("Chunk coverage omitted page text")
            cursor = max(cursor, end)
        if normalized[locator][cursor:].strip():
            raise ValueError("Chunk coverage omitted page tail")
    return {"extraction_sha256": hashlib.sha256(encoded).hexdigest(),
            "pages": len(sections), "chunks": len(chunks), "total_chars": restored["total_chars"],
            "preview_chars": len(preview["raw_text"]), "warnings": restored["warnings"],
            "page_boundary_and_offset_checks": True, "artifact_round_trip": True}


def verify(source: Path, expected_sha256: str, *, exchange_output: Path | None = None) -> dict:
    from scripts.candidate_document_exchange import encode_exchange, implementation_hashes

    if (source.suffix.lower() != ".pdf" or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256)
            or source.stat().st_size > 50 * 1024 * 1024):
        raise ValueError("Invalid bounded PDF source")
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected_sha256:
            raise ValueError("Source changed")
    import unstructured.partition.pdf as pdf_module

    implementation = implementation_hashes()
    if exchange_output is not None and (exchange_output.exists() or exchange_output.resolve() == source.resolve()):
        raise ValueError("Candidate exchange must be a distinct new file")
    original_generator = pdf_module.open_pdfminer_pages_generator
    original_combiner = pdf_module._combine_list_elements
    started = time.perf_counter()
    # The adapter's inner non-experimental shim shares the RLock and preserves
    # this outer wrapper. Swallowed candidate errors still fail at outer exit.
    with preserve_pdf_elements(pdf_module, experimental_reading_order=True):
        document = extract_document(source)
    if (pdf_module.open_pdfminer_pages_generator is not original_generator
            or pdf_module._combine_list_elements is not original_combiner):
        raise ValueError("Candidate hooks leaked into the next parse")
    result = check_pipeline(document)
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected_sha256:
            raise ValueError("Source changed during extraction")
    if implementation_hashes() != implementation:
        raise ValueError("Candidate implementation changed during extraction")
    exchange_sha256 = None
    if exchange_output is not None:
        encoded = encode_exchange(document, expected_sha256, implementation)
        with exchange_output.open("xb") as stream:
            stream.write(encoded)
        exchange_sha256 = hashlib.sha256(encoded).hexdigest()
    return {**result, "schema": "candidate-pipeline-diagnostic-v1", "source_sha256": expected_sha256,
            "candidate_exchange_sha256": exchange_sha256, "implementation_sha256": implementation,
            "adapter_contract_version": document["parser_version"], "candidate_enabled": True,
            "published_parser_changed": False, "model_calls": 0, "semantic_accuracy_measured": False,
            "hooks_restored": True, "elapsed_seconds": round(time.perf_counter() - started, 3)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--exchange-output", type=Path,
                        help="Optional offline-only envelope, NOT a production extraction/receipt")
    args = parser.parse_args()
    if args.output.exists() or args.output.resolve() == args.source.resolve():
        raise ValueError("Diagnostic output must be new and distinct from the source")
    if args.exchange_output is not None and args.exchange_output.resolve() == args.output.resolve():
        raise ValueError("Diagnostic and candidate exchange outputs must differ")
    result = verify(args.source, args.expected_sha256, exchange_output=args.exchange_output)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
