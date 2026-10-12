import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from evals.cny_budget import CNYAuthorization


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
