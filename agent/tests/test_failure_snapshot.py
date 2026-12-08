import json

import pytest

from evals.failure_snapshot import write_citation_failure_snapshot


def test_gate_failure_captures_replay_state_but_excludes_credential_context(tmp_path):
    state = {"dsl": {"teaching_evidence_pack": {"catalog_binding": "old"}},
             "retrieval": {"sources": []}, "knowledge_graph": {"sources": []},
             "api_key": "secret", "actor_id": "private-owner", "provider_credentials": {"key": "secret"}}
    path = write_citation_failure_snapshot(tmp_path, "case_1", state, ValueError("stale_evidence_catalog"))
    text = path.read_text(encoding="utf-8")
    record = json.loads(text)
    assert "secret" not in text and "private-owner" not in text
    assert record["error_code"] == "stale_evidence_catalog"
    assert record["state"]["dsl"] == state["dsl"]
    assert record["bindings"]["retrieval"] == record["bindings"]["knowledge_graph"]
    with pytest.raises(FileExistsError):
        write_citation_failure_snapshot(tmp_path, "case_1", state, ValueError("changed"))


def test_snapshot_path_cannot_escape_and_provider_error_text_is_not_saved(tmp_path):
    with pytest.raises(ValueError):
        write_citation_failure_snapshot(tmp_path, "../escape", {}, ValueError("secret"))
    path = write_citation_failure_snapshot(tmp_path, "case_2", {}, ValueError("secret"))
    assert "secret" not in path.read_text(encoding="utf-8")
