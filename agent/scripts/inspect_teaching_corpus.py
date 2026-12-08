"""Read-only PDF inventory; topic hits are not semantic or independence certification."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path


def inspect(root: Path, files: list[str]) -> dict:
    from pypdf import PdfReader

    results = []
    patterns = {"bubble_sort": r"bubble\s*sort|冒泡", "bfs": r"\bBFS\b|breadth[ -]first|广度优先",
                "dijkstra": r"dijkstra|迪杰斯特拉"}
    for name in files:
        path = (root / name).resolve()
        if path.parent != root.resolve() or path.suffix.lower() != ".pdf":
            raise ValueError("Only explicitly named PDFs in the source directory are accepted")
        pages = [page.extract_text() or "" for page in PdfReader(path).pages]
        results.append({"filename": name, "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "page_count": len(pages), "topic_pages": {
                            topic: [i for i, text in enumerate(pages, 1) if re.search(pattern, text, re.I)]
                            for topic, pattern in patterns.items()},
                        "independence_certified": False, "semantic_accuracy_measured": False})
    return {"schema_version": "teaching-corpus-inventory-v1", "model_calls": 0, "sources": results}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--file", action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output already exists; preserve the previous inspection")
    report = inspect(args.source_dir, args.file)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
