import json
import sys
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest

from scripts import run_teaching_acceptance as cli


@pytest.mark.parametrize("execute,remaining", [(False, 20), (True, 20), (True, 0)])
def test_selected_ledger_is_audited_and_used_without_falling_back(tmp_path, execute, remaining):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({}), encoding="utf-8")
    ledger = tmp_path / "tmp/additional.sqlite3"
    ledger.parent.mkdir()
    ledger.write_bytes(b"existing approved ledger marker")
    argv = ["acceptance", "--manifest", str(manifest), "--source-dir", str(tmp_path),
            "--stage", "candidate", "--budget-policy", "hard-cap-trial", "--authorization-ledger", str(ledger)]
    if execute:
        argv += ["--execute", "--budget-cny", "1", "--credential-material-id", "owned-reference",
                 "--output-dir", str(tmp_path / "new-run"), "--pricing-checked", datetime.now(UTC).date().isoformat()]
    runner = AsyncMock(return_value={"run_complete": True})
    with (patch.object(sys, "argv", argv),
          patch.object(cli, "shared_workspace", return_value=tmp_path),
          patch.object(cli.subprocess, "check_output", side_effect=["a" * 40, ""]),
          patch.object(cli, "bundle_preflight", return_value={"passed": True, "cost_envelope": None}),
          patch.object(cli, "audit_ledger", return_value={"available": True, "remaining_cny": {"candidate": remaining}}) as audit,
          patch("scripts.run_public_teaching_bench.run", runner)):
        if execute and not remaining:
            with pytest.raises(SystemExit):
                cli.main()
        else:
            assert cli.main() == 0
        audit.assert_called_once_with(ledger.resolve())
    assert ledger.read_bytes() == b"existing approved ledger marker"
    if execute and remaining:
        runner.assert_awaited_once()
        assert runner.call_args.args[0].authorization_ledger == ledger.resolve()
    else:
        runner.assert_not_called()
