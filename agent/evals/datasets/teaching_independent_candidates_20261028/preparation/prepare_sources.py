"""Offline source/license/history checks; never run the acquired algorithms."""

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from services.structured_material import from_text
from services.teaching_evidence import digest
from services.unstructured_material import chunks_from_document

BASE = Path(__file__).resolve().parents[1]


def prepare():
    acquisition = json.loads((BASE / "acquisition.json").read_text(encoding="utf-8"))
    datasets = BASE.parent
    history = set()
    history_manifests = []
    prior = ["teaching_public_20261012/public-manifest.json", "teaching_independent_20261027/manifest.json",
             "teaching_independent_20261028/manifest.json", "teaching_independent_20261028_trial/manifest.json"]
    for relative in prior:
        path = datasets / relative
        manifest = json.loads(path.read_text(encoding="utf-8"))
        history.update(source["sha256"] for source in manifest.get("sources", []) if source.get("sha256"))
        history.update(manifest.get("development_source_sha256", []))
        history_manifests.append({"path": path.relative_to(datasets).as_posix(), "manifest_sha256": digest(manifest)})
    sources, documents, parsed, counts = [], {}, {}, {}
    for original in acquisition["sources"]:
        raw = (BASE / original["path"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == original["sha256"], "raw source changed"
        if original["role"] == "license":
            continue
        assert original["sha256"] not in history, "source already exposed"
        sid = original["source_id"]
        source = dict(original)
        source.update(license_review_complete=True, model_processing_authorized=True,
            usage_basis=("MIT; TheAlgorithms and contributors; original copyright and LICENSE.md retained"
                if source["collection_id"] == "thealgorithms-python" else
                "GPL-3.0-or-later; Sedgewick, Wayne and file authors; source notices and full GPL retained; evaluation data"),
            parsed_path=f"canonical/{sid}.parsed.json", canonical_path=f"canonical/{sid}.document.json",
            filename=Path(source["path"]).name)
        # Keep source comments, code and doctests byte-for-byte as decoded text;
        # no algorithm execution, docstring correction or dependency fetching.
        doc = from_text(raw.decode("utf-8"), format="txt", source_sha256=source["sha256"])
        canonical = {"parser_version": doc["parser_version"],
                     "sections": {section["locator"]: section["content"] for section in doc["sections"]}}
        source.update(document_sha256=digest(canonical), parsed_document_sha256=digest(doc), parser_version=doc["parser_version"])
        sources.append(source)
        documents[sid], parsed[sid] = canonical, doc
        counts[sid] = len(chunks_from_document(doc)["chunks"])
    return sources, documents, parsed, {"history": sorted(history), "manifests": history_manifests, "index_chunks": counts}


def main():
    sources, documents, parsed, history = prepare()
    folder = BASE / "canonical"
    folder.mkdir(exist_ok=False)
    for source in sources:
        sid = source["source_id"]
        for key, data in (("parsed_path", parsed[sid]), ("canonical_path", documents[sid])):
            (BASE / source[key]).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (BASE / "inventory.json").write_text(json.dumps({"status": "source_review_not_model_acceptance",
        "sources": sources, "exposure_history": history, "provider_calls": 0}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"sources": len(sources), "chunks": history["index_chunks"], "historical_source_hashes": len(history["history"]), "provider_calls": 0}))


if __name__ == "__main__":
    main()
