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
