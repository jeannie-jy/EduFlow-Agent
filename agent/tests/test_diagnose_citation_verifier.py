import hashlib
import json

import pytest

from scripts.diagnose_citation_verifier import build_items


def test_verifier_diagnostic_uses_exact_reviewed_artifact_and_chunk(tmp_path):
    source = {"title": "slides.pdf", "chunk_id": "c1", "locator": "page:3;char:0-20",
              "content": "Only this exact page supports the sentence."}
    artifact = {"frames": [{"narration": "这句事实（《slides.pdf》第3页）。",
                            "citation_refs": [{"chunk_id": "c1", "locator": "page:3;char:0-20"}]}]}
    data = json.dumps(artifact, ensure_ascii=False).encode("utf-8")
    path = tmp_path / "inside-artifact.json"
    path.write_bytes(data)
    review = {"cases": {"inside": {"artifact_sha256": hashlib.sha256(data).hexdigest(),
                                   "ratings": [[{"verdict": "P"}]]}}}
    reports = [{"cases": [{"name": "inside", "retrieved": [source]}]}]
    items = build_items(review, tmp_path, reports)
    assert len(items) == 1
    assert items[0]["source_text"] == source["content"]
    path.write_bytes(data + b" ")
    with pytest.raises(ValueError, match="human-reviewed"):
        build_items(review, tmp_path, reports)
