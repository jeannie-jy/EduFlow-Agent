import json
import uuid
from contextlib import nullcontext
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from scripts import run_web_source_smoke as smoke
from services.web_query_generation import query_input


def ready(**changes):
    values = dict(total=Decimal("0.35"), accounting={"available": True,
                  "remaining_cny": {"development": .583464}},
                  key_present=True, cache_present=True, clean=True)
    values.update(changes)
    return smoke.smoke_readiness(**values)


def test_preflight_is_neither_authorization_nor_supplier_acceptance():
    result = ready()
    assert result["passed"]
    assert result["model_and_embedding_limit_cny"] == "0.19"
    assert result["provider_calls"] == 0
    assert not result["authorization_granted"]
    assert not result["full_agentic_acceptance"]
    assert not result["supplier_credentials_verified"]


@pytest.mark.parametrize("changes,issue", [
    ({"accounting": {}}, "existing_authorization_ledger_required"),
    ({"accounting": {"available": True, "remaining_cny": {"development": .349}}},
     "development_stage_balance_insufficient"),
    ({"key_present": False}, "tavily_credential_missing"),
    ({"cache_present": False}, "local_reranker_cache_missing"),
    ({"clean": False}, "clean_frozen_backend_required"),
])
def test_readiness_fails_closed(changes, issue):
    result = ready(**changes)
    assert not result["passed"] and issue in result["issues"]


def test_smoke_uses_one_public_query_without_unseen_acceptance_data():
    plan = smoke.smoke_plan()
    assert query_input(plan, ["g1"], ["g1.c1"])[0]["targets"]
    assert plan["goals"][0]["components"][0]["component_id"] == "g1.c1"


def test_smoke_proposal_does_not_generate_or_search(monkeypatch, tmp_path):
    from pathlib import Path
    from unittest.mock import patch

    monkeypatch.setattr(smoke, "shared_workspace", lambda root: tmp_path)
    monkeypatch.setattr(smoke, "audit_ledger", lambda ledger: {"available": False})
    monkeypatch.setattr(smoke.subprocess, "check_output",
                        lambda args, **kwargs: "frozen-revision" if "rev-parse" in args else "")
    with (patch("agents.llm_client.call_llm_structured", new=AsyncMock()) as model,
          patch("httpx.AsyncClient") as http):
        result = smoke.proposal(Path(__file__).resolve().parents[2], Decimal("0.35"))
    assert result["public_query"] is None and result["query_generation_pending"] is True
    assert result["query_generation_envelope"]["max_calls"] == 1
    assert result["query_generation_envelope"]["output_tokens_per_call"] == 1024
    assert not result["authorization_granted"]
    model.assert_not_awaited()
    http.assert_not_called()


def test_decimal_usage_keeps_unknown_reservation_and_settled_amount():
    requests = [{"upper_cny": .15, "confirmed_upper_cny": .010000001}, {"upper_cny": .02}]
    assert smoke.usage_upper(requests, [{}, {}]) == Decimal(".190000001")


def test_isolated_user_satisfies_required_identity_without_login():
    user = smoke.isolated_user(uuid.uuid4())
    assert user.password_hash.startswith("!")
    assert not user.is_active
    assert user.email.endswith("@isolated.invalid")
    assert user.id and user.nickname


@pytest.mark.asyncio
async def test_reference_read_projects_owner_and_never_autoflushes(monkeypatch):
    owner = uuid.uuid4()
    session = SimpleNamespace(no_autoflush=nullcontext(), execute=AsyncMock(),
                              scalar=AsyncMock(return_value=owner), get=AsyncMock(return_value=None),
                              rollback=AsyncMock())

    async def credentials(actual_session, actual_owner):
        assert actual_session is session and actual_owner == owner
        assert session.execute.await_args.args[0].text == "SET TRANSACTION READ ONLY"
        return "generation", "embedding"

    monkeypatch.setattr("services.provider_credentials.resolve_user_credentials", credentials)
    monkeypatch.setattr("services.quota.resolve_user_llm_limits", AsyncMock(return_value=(8192, .2)))
    result = await smoke.read_credential_context(session, str(uuid.uuid4()))
    sql = str(session.scalar.await_args.args[0])
    assert "materials.owner_id" in sql and "extraction_history" not in sql
    assert result == (owner, "generation", "embedding", (8192, .2), None)
    session.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_invalid_reference_always_rolls_back():
    session = SimpleNamespace(no_autoflush=nullcontext(), execute=AsyncMock(),
                              scalar=AsyncMock(return_value=None), rollback=AsyncMock())
    with pytest.raises(ValueError, match="owned_credential_reference_required"):
        await smoke.read_credential_context(session, str(uuid.uuid4()))
    session.rollback.assert_awaited_once()


def main_setup(monkeypatch, arguments, bound=None):
    run = Mock(side_effect=AssertionError("provider execution forbidden"))
    monkeypatch.setattr(smoke, "run", run)
    monkeypatch.setattr(smoke, "proposal", lambda *args: bound or {"readiness": ready()})
    monkeypatch.setattr("sys.argv", ["smoke", *arguments])
    return run


def test_default_cli_never_executes(monkeypatch):
    run = main_setup(monkeypatch, [])
    assert smoke.main() == 0
    run.assert_not_called()


def test_prepare_writes_reviewable_proposal_without_execution(monkeypatch, tmp_path):
    target = tmp_path / "proposal.json"
    run = main_setup(monkeypatch, ["--prepare", str(target)])
    assert smoke.main() == 0
    assert json.loads(target.read_text())["readiness"]["provider_calls"] == 0
    with pytest.raises(FileExistsError):
        smoke.main()
    run.assert_not_called()


def test_execute_cannot_bypass_frozen_proposal(monkeypatch, tmp_path):
    target = tmp_path / "proposal.json"
    target.write_text('{}')
    run = main_setup(monkeypatch, ["--execute", "--proposal", str(target),
        "--output-dir", str(tmp_path / "output"), "--credential-material-id", "ref",
        "--pricing-checked", smoke.datetime.now(smoke.UTC).date().isoformat()])
    with pytest.raises(SystemExit) as error:
        smoke.main()
    assert error.value.code == 2
    run.assert_not_called()


def test_prepare_cannot_implicitly_execute(monkeypatch, tmp_path):
    target = tmp_path / "proposal.json"
    run = main_setup(monkeypatch, ["--execute", "--prepare", str(target)])
    with pytest.raises(SystemExit):
        smoke.main()
    assert not target.exists()
    run.assert_not_called()


def test_early_local_failure_has_sanitized_zero_provider_receipt(monkeypatch, tmp_path):
    target, output = tmp_path / "proposal.json", tmp_path / "output"
    bound = {"readiness": ready(), "revision": "test-only"}
    target.write_text(json.dumps(bound))
    main_setup(monkeypatch, ["--execute", "--proposal", str(target), "--output-dir", str(output),
        "--credential-material-id", "ref", "--pricing-checked", smoke.datetime.now(smoke.UTC).date().isoformat()], bound)
    monkeypatch.setattr(smoke, "run", AsyncMock(side_effect=RuntimeError("sensitive exception payload")))
    assert smoke.main() == 2
    text = (output / "report.json").read_text()
    result = json.loads(text)
    assert result["provider_calls"] == 0 and result["failure_phase"] == "local_preflight"
    assert "sensitive exception payload" not in text
    assert not result["supplier_source_chain_verified"]
