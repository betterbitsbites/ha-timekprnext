"""Play time on demand (spec 2026-12-23-play-session-design.md).

The placeholder is a copy of `sleep` under its own path: run as the kid, timekpr counts it like a game
(it matches PlayTime activities by process owner and `/proc/<pid>/exe` only; a symlink would resolve
to `sleep`). The add-on adds the activity `.*/tk-agent/tk-playtime[...]`. The placeholder ends by itself
after its seconds; timekpr ends it when play time is used up, like any game.

"Stop play time" also ends every game of the kid: each process owned by the kid whose executable
matches one of the kid's PlayTime activities (as the sensor "Playing" matches them).
"""

from __future__ import annotations

import filecmp
import logging
import os
import shutil
import signal
import subprocess
import time
from typing import Any, Callable

from .playing import Activity
from .screenshot import Account, _account

log = logging.getLogger(__name__)

PLACEHOLDER = "/usr/local/lib/tk-agent/tk-playtime"  # not the state dir: that one is root-only (0700)
SLEEP = "/usr/bin/sleep"
KILL_WAIT_S = 5.0


def _popen(argv: list[str]) -> Any:
    return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)


def _link_uid(link: str) -> int:
    return os.lstat(link).st_uid


class PlaySessions:
    def __init__(self, path: str = PLACEHOLDER, src: str = SLEEP, popen: Callable[[list[str]], Any] = _popen,
                 account_of: Callable[[str], Account] = _account, proc_root: str = "/proc",
                 kill: Callable[[int, int], None] = os.kill, sleep: Callable[[float], None] = time.sleep,
                 uid_of_link: Callable[[str], int] = _link_uid) -> None:
        self.path = path
        self._src = src
        self._popen = popen
        self._account_of = account_of
        self._proc = proc_root
        self._kill = kill
        self._sleep = sleep
        self._uid_of_link = uid_of_link
        self._running: dict[str, Any] = {}  # kid -> its placeholder process

    def install(self) -> None:
        """Copy `sleep` to the placeholder path (directory and file 755), unless it is already there."""
        d = os.path.dirname(self.path)
        os.makedirs(d, exist_ok=True)
        os.chmod(d, 0o755)
        if os.path.isfile(self.path) and filecmp.cmp(self._src, self.path, shallow=False):
            return
        tmp = self.path + ".new"
        shutil.copyfile(self._src, tmp)
        os.chmod(tmp, 0o755)
        os.replace(tmp, self.path)

    def running(self, kid: str) -> bool:
        p = self._running.get(kid)
        if p is not None and p.poll() is not None:
            del self._running[kid]
            return False
        return p is not None

    def start(self, kid: str, seconds: int) -> bool:
        """Run the placeholder as the kid for `seconds`; False if one runs already."""
        if self.running(kid):
            return False
        acct = self._account_of(kid)
        argv = ["setpriv", f"--reuid={acct.uid}", f"--regid={acct.gid}", "--init-groups", "env", "-i",
                f"HOME={acct.home}", f"USER={kid}", f"LOGNAME={kid}", self.path, str(max(1, int(seconds)))]
        self._running[kid] = self._popen(argv)
        return True

    def stop(self, kid: str) -> None:
        if self.running(kid):
            self._running.pop(kid).send_signal(signal.SIGTERM)

    def _start_time(self, pid: int) -> str | None:
        try:
            with open(os.path.join(self._proc, str(pid), "stat")) as f:
                return f.read().rsplit(")", 1)[1].split()[19]
        except (OSError, IndexError):
            return None

    def kill_games(self, kid: str, activities: list[Activity]) -> list[int]:
        """SIGTERM every process of the kid that matches an activity, SIGKILL after a wait the ones still
        there (same start time: not a reused pid). Blocks for the wait: call it off the MQTT thread."""
        uid = self._account_of(kid).uid
        found: dict[int, str] = {}
        for name in os.listdir(self._proc):
            if not name.isdecimal():
                continue
            link = os.path.join(self._proc, name, "exe")
            try:
                if self._uid_of_link(link) != uid:
                    continue
                exe = os.readlink(link)
            except OSError:
                continue
            if exe.endswith(" (deleted)"):
                exe = exe[: -len(" (deleted)")]
            start = self._start_time(int(name))
            if start is not None and any(a.pattern.search(exe) for a in activities):
                found[int(name)] = start
        for pid in found:
            try:
                self._kill(pid, signal.SIGTERM)
            except OSError:
                pass
        if found:
            self._sleep(KILL_WAIT_S)
        for pid, start in found.items():
            if self._start_time(pid) == start:
                try:
                    self._kill(pid, signal.SIGKILL)
                except OSError:
                    pass
        return sorted(found)
