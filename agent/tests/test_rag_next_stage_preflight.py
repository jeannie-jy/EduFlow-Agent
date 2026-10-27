import sqlite3

import pytest

from scripts.rag_next_stage_preflight import audit_ledger, envelope_cost


def test_missing_ledger_is_never_created(tmp_path):
    path = tmp_path / "missing.sqlite3"
    assert audit_ledger(path)["available"] is False
    assert not path.exists()


def test_audit_preserves_unknown_reservations_and_database_bytes(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    with sqlite3.connect(path) as db:
        db.executescript('''CREATE TABLE budget_policies(name TEXT,caps_json TEXT,id INTEGER);
            INSERT INTO budget_policies VALUES ('test','{"candidate":6500000000}',1);
            CREATE TABLE reservations(stage TEXT,request_id TEXT,upper_nano INTEGER);
            INSERT INTO reservations VALUES ('candidate','unknown',1200000000);
            CREATE TABLE usage_settlements(request_id TEXT,upper_nano INTEGER);''')
    before = path.read_bytes()
    assert audit_ledger(path)["remaining_cny"] == {"candidate": 5.3}
    assert path.read_bytes() == before


def test_envelope_includes_tokens_and_search_without_authorizing():
    result = envelope_cost({"requests": [
        {"count": 2, "input_tokens": 1000, "input_cny_per_million": "3", "output_tokens": 1000, "output_cny_per_million": "12"},
        {"count": 4, "fixed_cny_per_request": "0.08"}], "all_attempts_and_batches_included": True})
    assert result["upper_cny"] == "0.350000000"
    assert result["authorization_granted"] is False
    with pytest.raises(ValueError):
        envelope_cost({"requests": [{"count": True}]})
