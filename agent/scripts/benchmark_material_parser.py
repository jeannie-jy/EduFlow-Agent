"""Measure local material parsing on a representative upload before rollout.

Run from agent/: python -m scripts.benchmark_material_parser /path/to/lecture.pdf
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import threading
import time
import unicodedata
from pathlib import Path

import psutil

from services.unstructured_material import INDEXABLE, chunks_from_document, extract_document


def measure(path: Path, *, expected_page_text: dict[int, list[str]] | None = None,
            document_output: Path | None = None, receipt_output: Path | None = None) -> dict:
    if not path.is_file() or path.suffix.lower() not in INDEXABLE:
        raise ValueError("Provide an existing PDF/PPTX/DOCX/Markdown/TXT file")
    if (document_output is None) != (receipt_output is None):
        raise ValueError("Document and receipt outputs must be supplied together")
    if document_output is not None:
        targets = [document_output.resolve(), receipt_output.resolve()]
        if len(set(targets)) != 2 or path.resolve() in targets or any(p.exists() for p in targets):
            raise ValueError("Outputs must be distinct new files, never the source")
    with path.open("rb") as source:
        original_digest = hashlib.file_digest(source, "sha256").hexdigest()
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
    def normalized(value: str) -> str:
        return "".join(unicodedata.normalize("NFKC", value).casefold().split())

    page_checks = []
    for page, phrases in (expected_page_text or {}).items():
        content = next((section["content"] for section in document["sections"]
                        if section["locator"] == f"page:{page}"), "")
        page_checks.append({"page": page, "checks": [
            {"phrase": phrase, "present": bool(phrase.strip()) and normalized(phrase) in normalized(content)}
            for phrase in phrases
        ]})
    with path.open("rb") as source:
        source_digest = hashlib.file_digest(source, "sha256").hexdigest()
    if source_digest != original_digest:
        raise ValueError("Source changed during parsing")
    payload = json.dumps(document, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    result = {
        "filename": path.name, "size_bytes": path.stat().st_size,
        "source_sha256": source_digest,
        "extraction_sha256": hashlib.sha256(payload).hexdigest(),
        "page_text_checks": page_checks,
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
    if document_output is not None:
        # Generated private evaluation artifacts only; exclusive creation
        # prevents replay/overwrite. A missing receipt makes a partial pair unusable.
        with document_output.open("xb") as stream:
            stream.write(payload)
        with receipt_output.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--document-output", type=Path)
    parser.add_argument("--receipt-output", type=Path)
    parser.add_argument("--expect", action="append", default=[], metavar="PAGE:TEXT",
                        help="Local diagnostic phrase retention, not semantic citation acceptance")
    args = parser.parse_args()
    expected = {}
    for entry in args.expect:
        page, separator, phrase = entry.partition(":")
        if not separator or not page.isdigit() or int(page) < 1 or not phrase.strip():
            parser.error("--expect requires a positive PAGE and nonempty TEXT")
        expected.setdefault(int(page), []).append(phrase)
    result = measure(args.path, expected_page_text=expected,
                     document_output=args.document_output, receipt_output=args.receipt_output)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if any(not check["present"] for page in result["page_text_checks"] for check in page["checks"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
