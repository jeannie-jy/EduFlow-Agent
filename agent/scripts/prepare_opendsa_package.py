"""Explicitly download a closed, licensed development corpus; no uploaded URLs."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

REVISION = "feb6de5daf2bce46cab38ab84877eff97f8ad3a1"
ROOTS = {
    "BubbleSort": "RST/en/Sorting/BubbleSort.rst",
    "GraphTraversal": "RST/en/Graph/GraphTraversal.rst",
    "GraphShortest": "RST/en/Graph/GraphShortest.rst",
}
BINDINGS = [
    {"root": "BubbleSort", "kind": "codeinclude", "target": "Sorting/Bubblesort", "tag": "Bubblesort",
     "file": "SourceCode/Java/Sorting/Bubblesort.java", "mode": "tagged_code"},
    {"root": "GraphTraversal", "kind": "codeinclude", "target": "Graphs/GraphTrav", "tag": "GraphTrav",
     "file": "SourceCode/Java/Graphs/GraphTrav.java", "mode": "tagged_code"},
    {"root": "GraphTraversal", "kind": "codeinclude", "target": "Graphs/BFS", "tag": "BFS",
     "file": "SourceCode/Java/Graphs/BFS.java", "mode": "tagged_code"},
    {"root": "GraphShortest", "kind": "codeinclude", "target": "Graphs/Dijkstra", "tag": "GraphDijk1",
     "file": "SourceCode/Java/Graphs/Dijkstra.java", "mode": "tagged_code"},
    {"root": "GraphShortest", "kind": "codeinclude", "target": "Graphs/Dijkstra", "tag": "MinVertex",
     "file": "SourceCode/Java/Graphs/Dijkstra.java", "mode": "tagged_code"},
    {"root": "GraphShortest", "kind": "codeinclude", "target": "Graphs/DijkstraPQ", "tag": "DijkstraPQ",
     "file": "SourceCode/Java/Graphs/DijkstraPQ.java", "mode": "tagged_code"},
    {"root": "BubbleSort", "kind": "inlineav", "target": "BubbleSortAnalysisCON ss",
     "file": "AV/Sorting/BubbleSortAnalysisCON.js", "strings": "AV/Sorting/BubbleSortAnalysisCON.json", "mode": "static_messages"},
    {"root": "GraphTraversal", "kind": "inlineav", "target": "BFSCON ss",
     "file": "AV/Graph/BFSCON.js", "mode": "static_messages"},
    {"root": "GraphShortest", "kind": "inlineav", "target": "DijkstraCON ss",
     "file": "AV/Graph/DijkstraCON.js", "mode": "static_messages"},
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    repository = Path(__file__).resolve().parents[2]
    target = args.output_dir.resolve()
    if not args.download or target.exists() or not target.is_relative_to(repository):
        parser.error("Explicit --download and a new output directory inside the repository required")
    import requests

    paths = ["MIT-license.txt", *ROOTS.values()]
    paths.extend(binding[key] for binding in BINDINGS for key in ("file", "strings") if key in binding)
    paths = list(dict.fromkeys(paths))
    manifest = {"schema_version": "approved-source-package-v1", "repository": "OpenDSA/OpenDSA", "revision": REVISION,
                "license": "MIT", "license_file": "MIT-license.txt", "purpose": "development_regression",
                "independence_certified": False, "roots": ROOTS, "bindings": BINDINGS, "files": []}
    target.mkdir(parents=True)
    try:
        for path in paths:
            url = f"https://raw.githubusercontent.com/OpenDSA/OpenDSA/{REVISION}/{path}"
            payload = bytearray()
            with requests.get(url, timeout=(10, 30), stream=True) as response:
                response.raise_for_status()
                for part in response.iter_content(64 * 1024):
                    payload.extend(part)
                    if len(payload) > 2_000_000:
                        raise ValueError("Source file exceeds package budget")
            local = target / path
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_bytes(payload)
            manifest["files"].append({"path": path, "sha256": hashlib.sha256(payload).hexdigest(),
                                      "bytes": len(payload), "source_url": url})
        archived = repository / "agent/evals/datasets/teaching_public_20261012/sources"
        for name, path in ROOTS.items():
            if (target / path).read_bytes() != (archived / f"{name}.rst").read_bytes():
                raise ValueError("Pinned upstream lesson differs from frozen development source")
        if (target / "MIT-license.txt").read_bytes() != (archived / "MIT-license.txt").read_bytes():
            raise ValueError("Pinned upstream license differs from reviewed source")
        manifest["frozen_root_bytes_verified"] = True
        manifest["download_complete"] = True
    except Exception as error:
        manifest.update({"download_complete": False, "error_type": type(error).__name__})
        raise
    finally:
        (target / "package.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"files": len(paths), "revision": REVISION, "output": str(target), "provider_model_calls": 0}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
