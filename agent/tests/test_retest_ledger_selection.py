import pytest

from evals.acceptance_bundle import resolve_authorization_ledger
from scripts.run_teaching_retest import resolve_retest_ledger


@pytest.mark.parametrize("resolve", [resolve_retest_ledger, resolve_authorization_ledger])
def test_original_authorization_remains_default(tmp_path, resolve):
    assert resolve(tmp_path, None) == tmp_path / "tmp/rag-teaching-20261012/authorization-50cny.sqlite3"


@pytest.mark.parametrize("resolve", [resolve_retest_ledger, resolve_authorization_ledger])
def test_missing_or_outside_ledger_is_not_created(tmp_path, resolve):
    missing = tmp_path / "tmp/new.sqlite3"
    with pytest.raises(ValueError):
        resolve(tmp_path, missing)
    assert not missing.exists()
    outside = tmp_path / "outside.sqlite3"
    outside.write_bytes(b"existing")
    with pytest.raises(ValueError):
        resolve(tmp_path, outside)


@pytest.mark.parametrize("resolve", [resolve_retest_ledger, resolve_authorization_ledger])
def test_selecting_existing_ledger_is_read_only(tmp_path, resolve):
    path = tmp_path / "tmp/additional.sqlite3"
    path.parent.mkdir()
    path.write_bytes(b"immutable marker")
    assert resolve(tmp_path, path) == path.resolve()
    assert path.read_bytes() == b"immutable marker"
