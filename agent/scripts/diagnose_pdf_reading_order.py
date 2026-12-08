"""Compare position-only text order locally; never publish or call models.

The input manifest supplies _meta.source_sha256. Outputs are deliberately
not extraction receipts and cannot be used as approved indexed documents.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from pathlib import Path

from pdfminer.high_level import extract_pages

from services.pdf_reading_order import ordered_segments, page_glyphs


def diagnose(manifest: dict, source_dir: Path) -> dict:
    sources = manifest.get("_meta", {}).get("source_sha256")
    if not isinstance(sources, dict) or not 1 <= len(sources) <= 32:
        raise ValueError("Expected 1–32 source hashes")
    results = []
    for filename, digest in sources.items():
        if (not isinstance(filename, str) or Path(filename).name != filename
                or Path(filename).suffix.lower() != ".pdf"
                or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)):
            raise ValueError("Invalid PDF source binding")
        path = (source_dir / filename).resolve()
        if not path.is_relative_to(source_dir.resolve()):
            raise ValueError("Source outside specified directory")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Source changed: {filename}")
        started = time.perf_counter()
        pages = []
        for number, layout in enumerate(extract_pages(str(path)), 1):
            try:
                glyphs = page_glyphs(layout)
                segments = ordered_segments(glyphs)
                pages.append({"page": number, "glyph_count": len(glyphs), "segments": segments,
                              "inventory_checked": True})
            except ValueError as exc:
                pages.append({"page": number, "inventory_checked": False, "error": str(exc)})
        results.append({"filename": filename, "source_sha256": digest,
                        "elapsed_seconds": round(time.perf_counter() - started, 3), "pages": pages})
    return {"candidate": "position-only-experimental", "model_calls": 0,
            "published_parser_changed": False, "semantic_accuracy_measured": False,
            "documents": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    # Reserve exclusively before a potentially long parse, never overwrite
    # previous evidence. A failure leaves an empty, visibly incomplete file.
    with args.output.open("x", encoding="utf-8") as stream:
        result = diagnose(json.loads(args.manifest.read_text(encoding="utf-8")), args.source_dir)
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps({"documents": len(result["documents"]),
                      "pages": sum(len(row["pages"]) for row in result["documents"]),
                      "rejected_pages": sum(not page["inventory_checked"]
                                            for row in result["documents"] for page in row["pages"])},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
