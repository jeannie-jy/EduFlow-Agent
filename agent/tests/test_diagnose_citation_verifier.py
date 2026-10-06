import hashlib
import json

import pytest

from scripts.diagnose_citation_verifier import build_items, compare_judgments


def test_verifier_reports_precision_separately_and_never_passes_formal_gate():
    items = [{"id": str(i), "expected": label} for i, label in enumerate(["P", "P", "W", "W"])]
    result = compare_judgments(items, {"judgments": [
        {"id": "0", "supported": True}, {"id": "1", "supported": False},
        {"id": "2", "supported": True}, {"id": "3", "supported": False}]})
    assert result["confusion"] == dict(true_positive=1, true_negative=1, false_positive=1, false_negative=1)
    assert result["accepted_precision"] == 0.5
    assert result["matches_human"] == 2
    assert result["formal_acceptance_passed"] is False


@pytest.mark.parametrize("rows", [
    [{"id": "a", "supported": True}, {"id": "a", "supported": True}, {"id": "b", "supported": False}],
    [{"id": "a", "supported": True}, {"id": "a", "supported": False}],
    [{"id": "a", "supported": True}, {"id": "unknown", "supported": False}],
    [{"id": "a", "supported": "true"}, {"id": "b", "supported": False}],
    [{"id": "a", "supported": 1}, {"id": "b", "supported": False}],
    [None, {"id": "b", "supported": False}],
])
def test_verifier_rejects_duplicate_missing_unknown_and_nonboolean_decisions(rows):
    with pytest.raises(ValueError):
        compare_judgments([{"id": "a", "expected": "P"}, {"id": "b", "expected": "W"}],
                          {"judgments": rows})


def test_no_accepted_sentences_is_not_perfect_precision():
    result = compare_judgments([{"id": "a", "expected": "W"}],
                              {"judgments": [{"id": "a", "supported": False}]})
    assert result["accepted_precision"] is None
    assert result["formal_acceptance_passed"] is False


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
