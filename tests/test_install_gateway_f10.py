"""F10: install restarts the Hermes gateway only when one is already running."""

import io
import subprocess
from unittest.mock import patch

from hermes_librarian import install_cli

NOT_RUNNING = "\u2717 Gateway is not running\n\nTo start:\n  hermes gateway run\n"
RUNNING = "\u2713 Gateway is running (PID 4242)\n"


def _run_with_status(status_text, status_code=0):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        if cmd[1:] == ["gateway", "status"]:
            return subprocess.CompletedProcess(cmd, status_code, stdout=status_text, stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    out = io.StringIO()
    with patch.object(install_cli.shutil, "which", return_value="/usr/bin/hermes"), \
         patch.object(install_cli.subprocess, "run", side_effect=fake_run), \
         patch("sys.stdout", out):
        install_cli.restart_hermes_gateway("hermes")
    return calls, out.getvalue()


def test_install_does_not_restart_a_gateway_that_is_not_running():
    calls, out = _run_with_status(NOT_RUNNING)
    assert ["/usr/bin/hermes", "gateway", "restart"] not in calls
    assert "gateway restart" in out  # tells the user how to load the plugin later


def test_install_restarts_a_running_gateway():
    calls, out = _run_with_status(RUNNING)
    assert calls == [["/usr/bin/hermes", "gateway", "status"],
                     ["/usr/bin/hermes", "gateway", "restart"]]
    assert "Hermes gateway restarted." in out


def test_install_does_not_restart_when_status_is_unclear():
    calls, _ = _run_with_status("", status_code=2)
    assert ["/usr/bin/hermes", "gateway", "restart"] not in calls
