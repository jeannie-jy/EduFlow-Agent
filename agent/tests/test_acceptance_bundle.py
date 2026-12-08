import hashlib
import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from evals.acceptance_bundle import (
    bundle_preflight,
    case_constraints,
    case_sources,
    load_bundle,
    local_file,
    model_configuration,
    pin_served_model,
    shared_workspace,
)
from services.structured_material import from_text
from services.teaching_evidence import digest
from tests.test_teaching_rag_v2 import fixture


def bundle(tmp_path):
    manifest, documents, _, _ = fixture()
    for source in manifest["sources"]:
        sid = source["source_id"]
        raw = (sid + " canonical teaching evidence.").encode()
        parsed = from_text(raw.decode(), format="txt")
        parsed["source_sha256"] = hashlib.sha256(raw).hexdigest()
        canonical = {"parser_version": parsed["parser_version"], "sections": {
            section["locator"]: section["content"] for section in parsed["sections"]}}
        documents[sid] = canonical
        source.update(path=f"{sid}.txt", parsed_path=f"{sid}.parsed.json", canonical_path=f"{sid}.canonical.json",
            sha256=parsed["source_sha256"], document_sha256=digest(canonical), parsed_document_sha256=digest(parsed))
        (tmp_path / source["path"]).write_bytes(raw)
        (tmp_path / source["parsed_path"]).write_text(json.dumps(parsed), encoding="utf-8")
        (tmp_path / source["canonical_path"]).write_text(json.dumps(canonical), encoding="utf-8")
        for case in manifest["cases"]:
            if sid in case["source_ids"]:
                for fact in case.get("required_facts", []):
                    fact["evidence_groups"] = [[{"source_id": sid, "locator": "section:1", "start": 0,
                        "end": len(raw), "quote": raw.decode()}]]
    manifest["evaluation_profile"] = {"modules": ["frames"], "generation": "production_defaults", "network": False}
    envelope = {"manifest_sha256": digest(manifest), "stage": "candidate", "revision": "b" * 40,
        "case_ids": [case["case_id"] for case in manifest["cases"]], "all_attempts_and_batches_included": True,
        "requests": [{"count": 200, "input_tokens": 10000, "input_cny_per_million": "3",
                      "output_tokens": 8192, "output_cny_per_million": "12"}]}
    return manifest, documents, envelope


def test_source_bundle_and_formal_preflight_do_not_authorize_calls(tmp_path):
    manifest, docs, envelope = bundle(tmp_path)
    assert load_bundle(manifest, tmp_path)[0] == docs
    result = bundle_preflight(manifest, tmp_path, stage="candidate", revision="b" * 40, envelope=envelope)
    assert result["passed"], result["issues"]
    assert result["provider_calls"] == 0 and result["budget_authorized"] is False
    assert result["cost_envelope"]["upper_cny"] == "25.660800000"


def test_hard_cap_trial_only_relaxes_full_envelope_and_keeps_frozen_gates(tmp_path):
    manifest, _, _ = bundle(tmp_path)
    default = bundle_preflight(manifest, tmp_path, stage="candidate", revision="b" * 40)
    assert "complete_cost_envelope_required" in default["issues"]
    trial = bundle_preflight(manifest, tmp_path, stage="candidate", revision="b" * 40,
                             budget_policy="hard-cap-trial")
    assert trial["passed"] and trial["cost_envelope"] is None
    assert trial["budget_authorized"] is False and trial["partial_run_is_not_acceptance"] is True
    wrong_revision = bundle_preflight(manifest, tmp_path, stage="candidate", revision="c" * 40,
                                      budget_policy="hard-cap-trial")
    assert "execution_revision_not_frozen" in wrong_revision["issues"]


@pytest.mark.parametrize("limits,passed", [({"max_tokens": 200000, "max_cost_usd": 10}, True),
                                         (None, False), ({"max_tokens": True, "max_cost_usd": 1}, False),
                                         ({"max_tokens": 100, "max_cost_usd": float("inf")}, False)])
def test_module_bundle_accepts_only_valid_frozen_workflow_profile(tmp_path, limits, passed):
    manifest, _, _ = bundle(tmp_path)
    manifest["module_acceptance_protocol"] = "evidence-module-v1"
    manifest["evaluation_profile"]["workflow_budget"] = limits
    # Nonfinite values cannot be digested in a manifest either; test validation
    # directly rather than constructing an invalid manifest digest.
    if limits and limits.get("max_cost_usd") == float("inf"):
        from evals.production_workflow import frozen_workflow_limits

        with pytest.raises(ValueError):
            frozen_workflow_limits(manifest["evaluation_profile"])
        return
    result = bundle_preflight(manifest, tmp_path, stage="candidate", revision="b" * 40,
                             budget_policy="hard-cap-trial")
    assert result["passed"] is passed, result["issues"]
    assert result["budget_authorized"] is False


def test_new_module_protocol_cannot_start_a_baseline_pair(tmp_path):
    manifest, _, _ = bundle(tmp_path)
    manifest["module_acceptance_protocol"] = "evidence-module-v1"
    manifest["evaluation_profile"]["workflow_budget"] = {"max_tokens": 200000, "max_cost_usd": 10}
    result = bundle_preflight(manifest, tmp_path, stage="baseline", revision=manifest["baseline_revision"],
                             budget_policy="hard-cap-trial")
    assert "module_acceptance_candidate_only" in result["issues"]


@pytest.mark.parametrize("change", ["raw", "parsed", "canonical"])
def test_any_source_or_extraction_change_is_rejected(tmp_path, change):
    manifest, _, _ = bundle(tmp_path)
    source = manifest["sources"][0]
    key = {"raw": "path", "parsed": "parsed_path", "canonical": "canonical_path"}[change]
    path = tmp_path / source[key]
    if change == "raw":
        path.write_bytes(b"changed source")
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["unexpected_change"] = True
        path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_bundle(manifest, tmp_path)


def test_revision_partial_envelope_and_gold_in_prompt_are_rejected(tmp_path):
    manifest, _, envelope = bundle(tmp_path)
    changed = deepcopy(envelope)
    changed["case_ids"].pop()
    result = bundle_preflight(manifest, tmp_path, stage="candidate", revision="c" * 40, envelope=changed)
    assert "execution_revision_not_frozen" in result["issues"]
    assert "cost_envelope_not_bound_to_complete_run" in result["issues"]
    with pytest.raises(ValueError, match="unreviewed_case_constraint"):
        case_constraints({"constraints": {"required_facts": ["gold must not enter prompt"]}})
    assert case_sources({"source_ids": ["s1", "s2"]}) == ["s1", "s2"]
    assert case_constraints({})["allow_web_search"] is False


def test_paths_and_secret_free_model_binding(tmp_path):
    with pytest.raises(ValueError):
        local_file(tmp_path, "../outside.json")
    credential = SimpleNamespace(provider="test", model="fixture", endpoint="https://example.com/v1/", api_key="secret")
    config = model_configuration(credential, credential)
    assert "secret" not in json.dumps(config) and config["generation"]["endpoint"] == "https://example.com/v1"


def test_frozen_worktrees_reuse_authorization_in_original_workspace(tmp_path):
    checkout = tmp_path / "isolated"
    with patch("evals.acceptance_bundle.subprocess.check_output", return_value=str(tmp_path / "original" / ".git") + "\n"):
        assert shared_workspace(checkout) == tmp_path / "original"


def test_served_model_drift_stops_the_formal_run():
    from services.model_budget import ModelBudgetExceeded

    report = {}
    pin_served_model(report, "frozen-served-model")
    pin_served_model(report, "frozen-served-model")
    assert report["served_models"] == ["frozen-served-model"]
    with pytest.raises(ModelBudgetExceeded):
        pin_served_model(report, "different-model")
    assert report["model_identity_failed"] is True
