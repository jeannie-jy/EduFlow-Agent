"""Controller process lifecycle, never run Docker in these tests."""

import subprocess
from unittest.mock import MagicMock, patch

import pytest

from scripts import test_evidence_runtime as runtime


@pytest.mark.parametrize("code", [0, 1])
def test_logged_process_preserves_exit_status(tmp_path, code):
    process = MagicMock()
    process.__enter__.return_value = process
    process.wait.return_value = code
    with patch.object(runtime.subprocess, "Popen", return_value=process):
        if code:
            with pytest.raises(subprocess.CalledProcessError):
                runtime.run_logged(["fixture"], tmp_path / "log", cwd=tmp_path, timeout=1)
        else:
            runtime.run_logged(["fixture"], tmp_path / "log", cwd=tmp_path, timeout=1)


@pytest.mark.parametrize("windows", [True, False])
def test_timeout_terminates_owned_child_tree_before_returning_failure(tmp_path, monkeypatch, windows):
    process = MagicMock()
    process.__enter__.return_value = process
    process.wait.side_effect = [subprocess.TimeoutExpired("fixture", 1), 0]
    process.poll.return_value = None
    process.pid = 123456
    monkeypatch.setattr(runtime, "WINDOWS", windows)
    with patch.object(runtime.subprocess, "Popen", return_value=process), patch.object(runtime.subprocess, "run") as kill:
        with pytest.raises(subprocess.TimeoutExpired):
            runtime.run_logged(["fixture"], tmp_path / "log", cwd=tmp_path, timeout=1)
    if windows:
        assert kill.call_args.args[0] == ["taskkill", "/PID", "123456", "/T", "/F"]
    else:
        process.kill.assert_called_once()
    assert process.wait.call_count >= 2
