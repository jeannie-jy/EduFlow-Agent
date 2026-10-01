"""Sentence audit fails closed on missing ratings or changed private outputs."""

import hashlib
import json

import pytest

from evals.runners.audit_real_material_sentences import audit, sentences


def test_sentences_keep_semicolons_inside_a_cited_claim():
    assert sentences("第3页说明甲；乙。\n下一句。") == ["第3页说明甲；乙。", "下一句。"]


def test_audit_requires_exact_artifact_and_every_sentence(tmp_path):
    raw = json.dumps({"frames": [{"narration": "甲。乙。"}]}, ensure_ascii=False).encode()
    (tmp_path / "one-artifact.json").write_bytes(raw)
    item = {"artifact_sha256": hashlib.sha256(raw).hexdigest(), "ratings": [["P", "W"]]}
    result = audit(tmp_path, {"cases": {"one": item}})
    assert result["factual_sentences"] == 2
    assert result["strict_sentence_citation_accuracy"] == 0.5
    item["ratings"] = [["P"]]
    with pytest.raises(ValueError, match="incomplete"):
        audit(tmp_path, {"cases": {"one": item}})
    item["ratings"] = [["P", "W"]]
    item["artifact_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="changed"):
        audit(tmp_path, {"cases": {"one": item}})
