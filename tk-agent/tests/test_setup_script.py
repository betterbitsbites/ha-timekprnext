"""setup-kid-pc.sh: run with a scratch root (TK_ROOT) and stub commands that log their arguments."""
import os
import subprocess
from pathlib import Path

import pytest

from test_install import FAMILY, OS_RELEASE

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "setup-kid-pc.sh"


def stub(tmp_path, name, body=""):
    """A command in tmp_path/bin that logs `name args` to calls.log, then runs `body` (bash)."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    f = bindir / name
    f.write_text(f'#!/bin/bash\necho "{name} $*" >> "{tmp_path}/calls.log"\n{body}\n')
    f.chmod(0o755)


def calls(tmp_path):
    log = tmp_path / "calls.log"
    return log.read_text().splitlines() if log.exists() else []


def _env(tmp_path, os_release, extra):
    rel = tmp_path / "os-release"
    rel.write_text(os_release)
    (tmp_path / "root").mkdir(exist_ok=True)
    (tmp_path / "bin").mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TK_", "SUDO_"))}
    env.update(TK_ROOT=str(tmp_path / "root"), TK_OS_RELEASE=str(rel),
               PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}", NO_COLOR="1")
    env.update(extra or {})
    return env


def run(tmp_path, *args, os_release="ID=debian\n", env=None, stdin="", root=True):
    e = _env(tmp_path, os_release, env)
    if not root:
        e.pop("TK_ROOT")
    return subprocess.run(["bash", str(SCRIPT), *args], env=e, input=stdin, capture_output=True, text=True)


def call(tmp_path, code, os_release="ID=debian\n", env=None, stdin=""):
    """Source the script (main does not run) and run `code` in the same shell."""
    e = _env(tmp_path, os_release, env)
    return subprocess.run(["bash", "-c", f'source "{SCRIPT}"\n{code}'], env=e, input=stdin,
                          capture_output=True, text=True)


# --- Task 1: skeleton ---------------------------------------------------------------------------

def test_help_lists_options(tmp_path):
    p = run(tmp_path, "--help")
    assert p.returncode == 0
    for opt in ("--kid", "--create-kid", "--allow-admin-kid", "--minecraft", "--no-minecraft", "--broker",
                "--port", "--user", "--yes", "--ref", "--no-test", "TK_MQTT_PASSWORD", "TK_KID_PASSWORD"):
        assert opt in p.stdout, opt


def test_yes_without_kid_fails(tmp_path):
    p = run(tmp_path, "--yes")
    assert p.returncode != 0 and "--kid" in p.stderr


def test_password_options_do_not_exist(tmp_path):
    p = run(tmp_path, "--password", "secret")
    assert p.returncode != 0 and "unknown option" in p.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="needs a non-root user")
def test_refuses_without_root(tmp_path):
    p = run(tmp_path, "--yes", "--kid", "kid-a", root=False)
    assert p.returncode != 0 and "root" in p.stderr


@pytest.mark.parametrize("distro", sorted(OS_RELEASE))
def test_family(tmp_path, distro):
    assert call(tmp_path, "family", os_release=OS_RELEASE[distro]).stdout.strip() == FAMILY[distro]


def test_source_is_checkout(tmp_path):
    p = call(tmp_path, "resolve_source; echo \"$SRC\"")
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip().splitlines()[-1] == str(REPO)


def test_parse_args_collects_kids(tmp_path):
    p = call(tmp_path, 'parse_args --kid kid-a --kid kid_b --broker ha.lan --port 1884 --user u --yes '
                       '--minecraft --create-kid --allow-admin-kid --no-test --ref v1\n'
                       'echo "${KIDS[*]}|$BROKER|$PORT|$MQTT_USER|$YES|$MINECRAFT|$CREATE_KID|$ALLOW_ADMIN|$NO_TEST|$REF"')
    assert p.stdout.strip() == "kid-a kid_b|ha.lan|1884|u|1|yes|1|1|1|v1"
