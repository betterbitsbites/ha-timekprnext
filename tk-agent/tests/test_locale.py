"""timekpra (gettext) and loginctl translate their output; the agent parses the English one."""
import subprocess

import pytest

from tk_agent import sessions, timekpra


class Done:
    returncode, stdout, stderr = 0, "2 users in total:\nkid-a\n", ""


@pytest.mark.parametrize("runner", [timekpra.subprocess_runner, sessions.subprocess_runner])
def test_runner_forces_english_output(monkeypatch, runner):
    monkeypatch.setenv("LANG", "de_DE.UTF-8")
    monkeypatch.setenv("LANGUAGE", "de")
    monkeypatch.setenv("LC_ALL", "de_DE.UTF-8")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    seen = {}

    def fake_run(argv, **kw):
        seen.update(kw)
        return Done()

    monkeypatch.setattr(subprocess, "run", fake_run)
    runner(["--userlist"])
    env = seen["env"]
    assert env["LANGUAGE"] == "C" and env["LC_ALL"] == "C.UTF-8" and env["LANG"] == "C.UTF-8"
    assert env["PATH"] == "/usr/bin:/bin"  # the rest of the environment is kept
