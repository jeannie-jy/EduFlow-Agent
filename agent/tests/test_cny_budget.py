import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest

from evals.cny_budget import CNYAuthorization


def test_explicit_ten_yuan_authorization_survives_reopen_and_cannot_expand(tmp_path):
    path = tmp_path / "ten.sqlite3"
    caps = {"embedding": 1, "development": 1.5, "baseline": 2, "candidate": 5.5, "reserve": 0}
    budget = CNYAuthorization(path, total_cny=10, initial_caps=caps)
    assert budget.snapshot()["authorization_cny"] == 10
    budget.reserve("candidate", 5.5, "candidate-1")
    reopened = CNYAuthorization(path)
    assert reopened.snapshot()["authorization_cny"] == 10
    with pytest.raises(ValueError):
        reopened.reserve("candidate", .01, "over-stage")
    with pytest.raises(ValueError, match="cannot be changed"):
        CNYAuthorization(path, total_cny=20, initial_caps={**caps, "candidate": 15.5})
    with pytest.raises(ValueError, match="exceeds"):
        reopened.reallocate_remaining({**caps, "candidate": 6}, policy="unauthorized-expansion")
    assert reopened.snapshot()["authorization_cny"] == 10


def test_invalid_explicit_allocation_does_not_create_ledger(tmp_path):
    path = tmp_path / "invalid.sqlite3"
    with pytest.raises(ValueError):
        CNYAuthorization(path, total_cny=10, initial_caps={"candidate": 10})
    assert not path.exists()


def test_failed_or_ambiguous_requests_keep_reservations_and_stage_cap(tmp_path):
    ledger = CNYAuthorization(tmp_path / "new-authorization.sqlite3")
    ledger.reserve("development", 8, "request1")
    with pytest.raises(ValueError):
        ledger.reserve("development", 3, "request2")
    assert ledger.snapshot()["reserved_upper_cny"] == 8
    with pytest.raises(sqlite3.IntegrityError):
        ledger.reserve("development", 1, "request1")
    assert ledger.snapshot()["reserved_upper_cny"] == 8


def test_concurrent_reservations_cannot_exceed_budget(tmp_path):
    path = tmp_path / "new-authorization.sqlite3"
    ledger = CNYAuthorization(path)

    def reserve(index):
        try:
            CNYAuthorization(path).reserve("candidate", 2, str(index))
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=4) as executor:
        accepted = list(executor.map(reserve, range(12)))
    assert sum(accepted) == 7
    assert ledger.snapshot()["reserved_upper_cny"] == 14


def test_reallocation_preserves_history_and_is_idempotent_after_spending(tmp_path):
    ledger = CNYAuthorization(tmp_path / "budget.sqlite3")
    ledger.reserve("candidate", 12, "old")
    allocations = {"embedding": 1.5, "development": 3, "baseline": 6.5, "candidate": 6.5, "reserve": 2.54}
    ledger.reallocate_remaining(allocations, policy="agentic-v3")
    ledger.reserve("candidate", 1, "new")
    snapshot = ledger.reallocate_remaining(allocations, policy="agentic-v3")
    assert snapshot["reserved_upper_cny"] == 13
    assert snapshot["stage_caps_cny"]["candidate"] == 18.5
    assert snapshot["stage_remaining_cny"]["candidate"] == 5.5
    changed = {**allocations, "candidate": 7}
    with pytest.raises(ValueError):
        ledger.reallocate_remaining(changed, policy="agentic-v3")


def test_old_ledger_migrates_without_changing_receipts_and_overallocation_fails(tmp_path):
    path = tmp_path / "old.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE reservations (stage TEXT,amount REAL,request_id TEXT UNIQUE)")
        connection.execute("INSERT INTO reservations VALUES ('candidate',14.99,'historical')")
    ledger = CNYAuthorization(path)
    with pytest.raises(ValueError):
        ledger.reallocate_remaining(dict.fromkeys(["embedding", "development", "baseline", "candidate", "reserve"], 10), policy="too-much")
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT amount,request_id FROM reservations").fetchone() == (14.99, "historical")
    assert ledger.snapshot()["allocation_policy"] == "original-50cny"


def test_fractional_requests_cannot_exploit_floating_point_rounding(tmp_path):
    ledger = CNYAuthorization(tmp_path / "fractional.sqlite3")
    ledger.reserve("candidate", 14.9999999995, "almost-full")
    assert ledger.snapshot()["stage_reserved_cny"]["candidate"] == 15
    with pytest.raises(ValueError):
        ledger.reserve("candidate", 0.0000000001, "overflow")


def confirmed(**changes):
    return {"operation": "generation", "requested_model": "deepseek-v4-flash", "served_model": "deepseek-flash",
            "prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100,
            "usage_complete": True, "pricing_checked": datetime.now(UTC).date().isoformat(), **changes}


def test_only_future_opt_in_usage_can_reduce_charge_and_history_is_preserved(tmp_path):
    ledger = CNYAuthorization(tmp_path / "usage.sqlite3")
    ledger.reserve("development", 1, "old")
    with pytest.raises(ValueError, match="future"):
        ledger.settle_confirmed_usage("old", confirmed())
    ledger.reserve("development", 1, "new", allow_usage_settlement=True)
    assert ledger.settle_confirmed_usage("new", confirmed()) == .0042
    assert ledger.settle_confirmed_usage("new", confirmed()) == .0042
    snapshot = ledger.snapshot()
    assert snapshot["original_reserved_upper_cny"] == 2
    assert snapshot["reserved_upper_cny"] == 1.0042
    assert snapshot["confirmed_usage_settlement_count"] == 1
    assert not snapshot["provider_invoice_checked"]
    with sqlite3.connect(ledger.path) as connection:
        assert connection.execute("SELECT amount FROM reservations WHERE request_id='new'").fetchone()[0] == 1


@pytest.mark.parametrize("change", [{"usage_complete": False}, {"total_tokens": 9}, {"prompt_tokens": 0},
                                    {"prompt_tokens": True}, {"served_model": "unpriced"},
                                    {"pricing_checked": "2020-01-01"}])
def test_incomplete_changed_or_unpriced_usage_keeps_full_upper(tmp_path, change):
    ledger = CNYAuthorization(tmp_path / "unknown.sqlite3")
    ledger.reserve("development", 1, "request", allow_usage_settlement=True)
    with pytest.raises(ValueError):
        ledger.settle_confirmed_usage("request", confirmed(**change))
    assert ledger.snapshot()["reserved_upper_cny"] == 1


def test_usage_over_original_bound_and_changed_receipts_fail_closed(tmp_path):
    ledger = CNYAuthorization(tmp_path / "over.sqlite3")
    ledger.reserve("development", .001, "small", allow_usage_settlement=True)
    with pytest.raises(ValueError, match="worst-case"):
        ledger.settle_confirmed_usage("small", confirmed())
    ledger.reserve("development", 1, "good", allow_usage_settlement=True)
    ledger.settle_confirmed_usage("good", confirmed())
    with pytest.raises(ValueError, match="cannot be changed"):
        ledger.settle_confirmed_usage("good", confirmed(completion_tokens=101, total_tokens=1101))


def test_concurrent_settlement_is_idempotent_and_new_reservations_use_effective_charge(tmp_path):
    path = tmp_path / "parallel.sqlite3"
    ledger = CNYAuthorization(path)
    ledger.reserve("candidate", 15, "new", allow_usage_settlement=True)
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(lambda _: CNYAuthorization(path).settle_confirmed_usage("new", confirmed()), range(8)))
    assert ledger.snapshot()["confirmed_usage_settlement_count"] == 1
    ledger.reserve("candidate", 14.99, "next-unknown")
    assert ledger.snapshot()["reserved_upper_cny"] == 14.9942
