"""Local experimental fast-parser comparison; no index, receipt or model call.

Run in the credential-free, network-disabled material-sandbox image. Normal
application parsing never enables this experimental switch.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from collections import Counter
from pathlib import Path


def compare(source: Path, expected_sha256: str) -> dict:
    if (source.suffix.lower() != ".pdf" or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256)
            or source.stat().st_size > 50 * 1024 * 1024):
        raise ValueError("Invalid bounded PDF source")
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected_sha256:
            raise ValueError("Source changed")
    import unstructured.partition.pdf as pdf_module
    from pypdf import PdfReader

    from services.unstructured_pdf_fast import preserve_pdf_elements

    page_count = len(PdfReader(source).pages)
    if not 1 <= page_count <= 128:
        raise ValueError("Candidate requires 1–128 PDF pages")
    results = []
    for enabled in (False, True):
        started = time.perf_counter()
        with preserve_pdf_elements(pdf_module, experimental_reading_order=enabled):
            elements = pdf_module.partition_pdf(filename=str(source), strategy="fast", languages=["chi_sim", "eng"])
        pages: dict[int, list[dict]] = {number: [] for number in range(1, page_count + 1)}
        for element in elements:
            page = element.metadata.page_number
            if not isinstance(page, int) or page not in pages:
                raise ValueError("Unreliable candidate page")
            coordinates = element.metadata.coordinates
            pages[page].append({"text": element.text,
                                "coordinates": coordinates.to_dict() if coordinates else None})
        results.append({"candidate_enabled": enabled, "elapsed_seconds": time.perf_counter() - started,
                        "pages": pages})
    checks = []
    for page in range(1, page_count + 1):
        inventories = [Counter(char for row in result["pages"][page] for char in row["text"]
                               if not char.isspace()) for result in results]
        before, after = inventories
        checks.append({"page": page, "same_nonwhitespace_inventory": before == after,
                       "base_only": dict(before - after), "candidate_only": dict(after - before)})
    return {"source_sha256": expected_sha256, "published_parser_changed": False, "model_calls": 0,
            "semantic_accuracy_measured": False, "results": results, "page_inventory_checks": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with args.output.open("x", encoding="utf-8") as stream:
        result = compare(args.source, args.expected_sha256)
        encoded = json.dumps(result, ensure_ascii=False, indent=2)
        if len(encoded.encode("utf-8")) > 2 * 1024 * 1024:
            raise ValueError("Diagnostic output exceeds bounded exchange")
        stream.write(encoded)
    print(json.dumps({"pages": len(result["page_inventory_checks"]),
                      "inventory_equal_pages": sum(row["same_nonwhitespace_inventory"]
                                                   for row in result["page_inventory_checks"])}))


if __name__ == "__main__":
    main()
