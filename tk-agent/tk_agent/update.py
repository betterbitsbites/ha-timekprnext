"""Remote update of the agent (option experimental.remote_update of the add-on).

The add-on names a release tag of this repository; the agent downloads that tag's source archive
from GitHub over HTTPS, unpacks it below its state dir and starts the archive's `install.sh`
through `systemd-run`, outside the agent's own cgroup: `install.sh` restarts the agent at its end.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tarfile
import urllib.request
from typing import Any, Callable

from . import __file__ as _PKG_INIT

ARCHIVE_URL = "https://github.com/betterbitsbites/ha-timekprnext/archive/refs/tags/{tag}.tar.gz"
MAX_BYTES = 50 * 1024 * 1024
UNIT = "tk-agent-update"
TIMEOUT_S = 120


def _fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=TIMEOUT_S) as r:  # noqa: S310 (fixed https URL)
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f"download larger than {MAX_BYTES // (1024 * 1024)} MB")
    return data


def _run(argv: list[str]) -> Any:
    return subprocess.run(argv, capture_output=True, text=True, timeout=60)


class Updater:
    def __init__(self, workdir: str, fetch: Callable[[str], bytes] = _fetch,
                 run: Callable[[list[str]], Any] = _run, module_file: str = _PKG_INIT) -> None:
        self._dir = workdir
        self._fetch = fetch
        self._run = run
        self._module = module_file

    def packaged(self) -> bool:
        """True if installed by the pacman package (/usr/lib/tk-agent): pacman owns those files."""
        return os.path.abspath(self._module).startswith("/usr/lib/tk-agent/")

    def prepare(self, tag: str) -> str:
        """Download and unpack release `tag`; returns the path of its install.sh."""
        data = self._fetch(ARCHIVE_URL.format(tag=tag))
        shutil.rmtree(self._dir, ignore_errors=True)  # older downloads: install.sh copied them already
        target = os.path.join(self._dir, tag)
        os.makedirs(target, mode=0o700)
        _extract(data, target)
        found = [os.path.join(root, "install.sh") for root, _, files in os.walk(target)
                 if "install.sh" in files and root.endswith(os.path.join("tk-agent", "packaging"))]
        if len(found) != 1:
            raise ValueError(f"release {tag} has no tk-agent/packaging/install.sh")
        return found[0]

    def launch(self, install_sh: str) -> None:
        """Run install.sh as its own transient unit, so the agent's restart does not stop it."""
        r = self._run(["systemd-run", "--unit", UNIT, "--collect", "--quiet", "--", "/bin/sh", install_sh])
        if r.returncode != 0:
            raise RuntimeError(f"systemd-run failed: {(r.stderr or r.stdout or '').strip()[:200]}")


def _extract(data: bytes, target: str) -> None:
    """Unpack regular files and directories only, each strictly inside `target` (no links, no
    absolute or `..` paths, no setuid bits)."""
    root = os.path.realpath(target)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf.getmembers():
            dest = os.path.realpath(os.path.join(root, m.name))
            if os.path.isabs(m.name) or not dest.startswith(root + os.sep):
                raise ValueError(f"archive entry outside the target: {m.name!r}")
            if m.isdir():
                os.makedirs(dest, mode=0o755, exist_ok=True)
            elif m.isfile():
                os.makedirs(os.path.dirname(dest), mode=0o755, exist_ok=True)
                src = tf.extractfile(m)
                if src is None:
                    continue
                with src, open(dest, "wb") as f:
                    shutil.copyfileobj(src, f)
                os.chmod(dest, m.mode & 0o755)
            # links and devices are skipped: the agent's files need none
