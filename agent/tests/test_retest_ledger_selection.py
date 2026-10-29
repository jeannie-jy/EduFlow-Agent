import pytest

from scripts.run_teaching_retest import resolve_retest_ledger


def test_original_authorization_remains_default(tmp_path):
    assert resolve_retest_ledger(tmp_path, None) == tmp_path / "tmp/rag-teaching-20261012/authorization-50cny.sqlite3"


def test_missing_or_outside_ledger_is_not_created(tmp_path):
    missing = tmp_path / "tmp/new.sqlite3"
    with pytest.raises(ValueError):
        resolve_retest_ledger(tmp_path, missing)
    assert not missing.exists()
    outside = tmp_path / "outside.sqlite3"
    outside.write_bytes(b"existing")
    with pytest.raises(ValueError):
        resolve_retest_ledger(tmp_path, outside)


def test_selecting_existing_ledger_is_read_only(tmp_path):
    path = tmp_path / "tmp/additional.sqlite3"
    path.parent.mkdir()
    path.write_bytes(b"immutable marker")
    assert resolve_retest_ledger(tmp_path, path) == path.resolve()
    assert path.read_bytes() == b"immutable marker"
