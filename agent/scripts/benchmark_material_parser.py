"""Measure local material parsing on a representative upload before rollout.

Run from agent/: python -m scripts.benchmark_material_parser /path/to/lecture.pdf
"""

from __future__ import annotations

import argparse
import contextlib
import json
import threading
import time
from pathlib import Path

import psutil

from services.unstructured_material import INDEXABLE, chunks_from_document, extract_document


def measure(path: Path) -> dict:
    if not path.is_file() or path.suffix.lower() not in INDEXABLE:
        raise ValueError("Provide an existing PDF/PPTX/DOCX/Markdown/TXT file")
    process = psutil.Process()

    def tree_rss() -> int:
        processes = [process, *process.children(recursive=True)]
        total = 0
        for item in processes:
            with contextlib.suppress(psutil.Error):
                total += item.memory_info().rss
        return total

    peak_rss = tree_rss()
    stop = threading.Event()

    def sample() -> None:
        nonlocal peak_rss
        while not stop.wait(0.05):
            peak_rss = max(peak_rss, tree_rss())

    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    start = time.perf_counter()
    try:
        document = extract_document(path)
        chunks = chunks_from_document(document)
    finally:
        stop.set()
        sampler.join(timeout=1)
        peak_rss = max(peak_rss, tree_rss())
    page_count = None
    extractable_pages = None
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        page_count = len(PdfReader(str(path)).pages)
        extractable_pages = len({
            section["locator"] for section in document["sections"]
            if section["locator"].startswith("page:")
        })
    return {
        "filename": path.name, "size_bytes": path.stat().st_size,
        "parser_version": document["parser_version"],
        "elapsed_seconds": round(time.perf_counter() - start, 3),
        "peak_rss_bytes": peak_rss, "page_count": page_count,
        "extractable_pages": extractable_pages,
        "extractable_page_ratio": (
            round(extractable_pages / page_count, 4) if page_count else None
        ),
        "total_chars": document["total_chars"],
        "chunk_count": len(chunks["chunks"]), "warnings": document["warnings"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    print(json.dumps(measure(args.path), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
