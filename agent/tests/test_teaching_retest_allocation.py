from decimal import Decimal

import pytest

from evals.cny_budget import CNYAuthorization
from scripts.prepare_teaching_retest import allocation_proposal, apply_authorized_proposal


def test_proposal_is_read_only_and_stays_inside_original_authorization(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    authorization = CNYAuthorization(path)
    authorization.reserve("development", 1, "historical-unknown")
    before = path.read_bytes()
    proposal = allocation_proposal(path)
    assert path.read_bytes() == before
    assert proposal["authorization_granted"] is False and proposal["provider_calls"] == 0
    assert proposal["new_total_authorization_cny"] == "0"
    assert sum(Decimal(value) for value in proposal["proposed_remaining_cny"].values()) == Decimal(49)
    assert proposal["proposed_remaining_cny"]["development"] == "3"
    snapshot = apply_authorized_proposal(proposal, path)
    assert snapshot["stage_remaining_cny"]["development"] == 3
    assert snapshot["reserved_upper_cny"] == 1
    assert snapshot["confirmed_usage_settlement_count"] == 0


def test_changed_ledger_or_proposal_cannot_silently_reallocate_new_amounts(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    authorization = CNYAuthorization(path)
    proposal = allocation_proposal(path)
    proposal["proposed_remaining_cny"]["development"] = "4"
    with pytest.raises(ValueError, match="allocation_proposal_changed"):
        apply_authorized_proposal(proposal, path)
    proposal = allocation_proposal(path)
    authorization.reserve("development", .01, "later-request")
    with pytest.raises(ValueError, match="allocation_proposal_or_ledger_changed"):
        apply_authorized_proposal(proposal, path)
    assert authorization.snapshot()["allocation_policy"] == "original-50cny"
