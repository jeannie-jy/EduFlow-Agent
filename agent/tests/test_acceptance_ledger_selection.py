import json
import sys
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest

from scripts import run_teaching_acceptance as cli


@pytest.mark.parametrize("execute,remaining,budget,ceiling,accepted", [
    (False, 20, "1", None, True), (True, 20, "1", None, True), (True, 0, "1", None, False),
    (True, 20, "15", None, False), (True, 20, "15", "15", True),
    (True, 14, "15", "15", False), (True, 20, "15", "NaN", False),
    (True, 20, "15", "16", False)])
def test_selected_ledger_is_audited_and_used_without_falling_back(tmp_path, execute, remaining, budget, ceiling, accepted):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({}), encoding="utf-8")
    ledger = tmp_path / "tmp/additional.sqlite3"
    ledger.parent.mkdir()
    ledger.write_bytes(b"existing approved ledger marker")
    argv = ["acceptance", "--manifest", str(manifest), "--source-dir", str(tmp_path),
            "--stage", "candidate", "--budget-policy", "hard-cap-trial", "--authorization-ledger", str(ledger)]
    if execute:
        argv += ["--execute", "--budget-cny", budget, "--credential-material-id", "owned-reference",
                 "--output-dir", str(tmp_path / "new-run"), "--pricing-checked", datetime.now(UTC).date().isoformat()]
        if ceiling is not None:
            argv += ["--hard-cap-trial-ceiling-cny", ceiling]
    runner = AsyncMock(return_value={"run_complete": True})
    with (patch.object(sys, "argv", argv),
          patch.object(cli, "shared_workspace", return_value=tmp_path),
          patch.object(cli.subprocess, "check_output", side_effect=["a" * 40, ""]),
          patch.object(cli, "bundle_preflight", return_value={"passed": True, "cost_envelope": None}),
          patch.object(cli, "audit_ledger", return_value={"available": True, "remaining_cny": {"candidate": remaining}}) as audit,
          patch("scripts.run_public_teaching_bench.run", runner)):
        if execute and not accepted:
            with pytest.raises(SystemExit):
                cli.main()
        else:
            assert cli.main() == 0
        audit.assert_called_once_with(ledger.resolve())
    assert ledger.read_bytes() == b"existing approved ledger marker"
    if execute and accepted:
        runner.assert_awaited_once()
        assert runner.call_args.args[0].authorization_ledger == ledger.resolve()
    else:
        runner.assert_not_called()


@pytest.mark.parametrize("available", [False, True])
def test_formal_module_runtime_uses_shared_reranker_before_paid_runner(tmp_path, monkeypatch, available, capsys):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"module_acceptance_protocol": "evidence-module-v1"}), encoding="utf-8")
    monkeypatch.delenv("RERANKER_MODEL_DIR", raising=False)
    monkeypatch.setenv("RERANKER_DEVICE", "cpu")
    argv = ["acceptance", "--manifest", str(manifest), "--source-dir", str(tmp_path), "--stage", "candidate",
            "--budget-policy", "hard-cap-trial", "--execute", "--budget-cny", "1",
            "--credential-material-id", "owned-reference", "--output-dir", str(tmp_path / "run"),
            "--pricing-checked", datetime.now(UTC).date().isoformat()]
    model_dir = tmp_path / "agent/.cache/models/bge-reranker-v2-m3"
    runner = AsyncMock(return_value={"run_complete": True})
    with (patch.object(sys, "argv", argv),
          patch.object(cli, "shared_workspace", return_value=tmp_path),
          patch.object(cli.subprocess, "check_output", side_effect=["a" * 40, ""]),
          patch.object(cli, "bundle_preflight", return_value={"passed": True, "cost_envelope": None, "issues": []}),
          patch.object(cli, "audit_ledger", return_value={"remaining_cny": {"candidate": 2}}),
          patch("services.local_reranker.check_reranker_runtime",
                return_value={"device": "cpu"}, side_effect=None if available else FileNotFoundError) as probe,
          patch("scripts.run_public_teaching_bench.run", runner)):
        if available:
            assert cli.main() == 0
            runner.assert_awaited_once()
            args = runner.call_args.args[0]
            assert args.reranker_model_dir == model_dir.resolve()
            assert args.reranker_device == "cpu"
        else:
            with pytest.raises(SystemExit, match="2"):
                cli.main()
            runner.assert_not_awaited()
    probe.assert_called_once_with(model_dir.resolve(), "cpu")
    readiness = json.loads(capsys.readouterr().out)
    assert readiness["passed"] is available
    assert readiness["reranker_runtime"]["passed"] is available
