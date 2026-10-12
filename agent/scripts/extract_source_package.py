"""Reproduce approved offline source extraction into a new artifact directory."""

import argparse
import json
from pathlib import Path

from services.source_package import extract_source_package
from services.structured_material import chunks_from_structure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-dir", type=Path, required=True)
    parser.add_argument("--approved-manifest-sha256", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    repository = Path(__file__).resolve().parents[2]
    output = args.output_dir.resolve()
    if output.exists() or not output.is_relative_to(repository):
        parser.error("New output directory inside repository required")
    documents, receipt = extract_source_package(args.package_dir, args.approved_manifest_sha256)
    output.mkdir(parents=True)
    receipt["roots"] = {}
    for root, document in documents.items():
        chunks = chunks_from_structure(document)
        (output / f"{root}.document.json").write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        (output / f"{root}.chunks.json").write_text(json.dumps(chunks, ensure_ascii=False, indent=2), encoding="utf-8")
        receipt["roots"][root] = {"sections": len(document["sections"]), "chunks": len(chunks["chunks"]),
                                 "warnings": document["warnings"], "source_sha256": document["source_sha256"]}
    (output / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
