"""One screenshot of the kid's desktop, taken as the kid in the kid's session (never as root on the
kid's display), scaled to a small JPEG. Nothing is kept: the temp directory goes in every case."""

from __future__ import annotations

import base64
import logging
import os
import pwd
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Callable

from .sessions import GRAPHICAL, Session
from .timekpra import english_env

log = logging.getLogger(__name__)

Runner = Callable[[list[str], float], int]

TIMEOUT_S = 10
MAX_JPEG_BYTES = 5 * 1024 * 1024
ENV_KEYS = ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY", "DISPLAY", "XAUTHORITY",
            "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE")
_WLROOTS = ("sway", "hyprland", "wlroots", "river", "labwc", "wayfire")


def subprocess_runner(argv: list[str], timeout: float) -> int:
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=timeout, env=english_env()).returncode
    except subprocess.TimeoutExpired:
        log.warning("%s timed out after %s s", argv[4:5] or argv[:1], timeout)
        return -1
    except OSError as e:
        log.warning("cannot run %s: %s", argv[:1], e)
        return -1


def _environ(path: str) -> dict[str, str]:
    try:
        raw = open(path, "rb").read()
    except OSError:
        return {}
    out = {}
    for item in raw.split(b"\0"):
        k, sep, v = item.decode("utf-8", "replace").partition("=")
        if sep:
            out[k] = v
    return out


def session_env(uid: int, session_id: str, proc_root: str = "/proc") -> dict[str, str] | None:
    """The display environment of the user's graphical session `session_id`, from one of the user's
    processes: one that names the session, else one without a session id (Plasma 6 starts its shell
    from the user's systemd manager, which has none). None if no process has a display."""
    fallback = None
    try:
        pids = sorted((p for p in os.listdir(proc_root) if p.isdigit()), key=int)
    except OSError:
        return None
    for pid in pids:
        d = os.path.join(proc_root, pid)
        try:
            if os.stat(d).st_uid != uid:
                continue
        except OSError:
            continue
        env = _environ(os.path.join(d, "environ"))
        if not (env.get("WAYLAND_DISPLAY") or env.get("DISPLAY")):
            continue
        picked = {k: env[k] for k in ENV_KEYS if k in env}
        if env.get("XDG_SESSION_ID") == session_id:
            return picked
        if fallback is None and "XDG_SESSION_ID" not in env:
            fallback = picked
    return fallback


def choose_tool(env: dict[str, str], session_type: str,
                which: Callable[[str], str | None] = shutil.which) -> list[str] | str:
    """argv with `{out}` for the picture file, or a reason (`unsupported_desktop`, `tool_missing`)."""
    desk = env.get("XDG_CURRENT_DESKTOP", "").lower()
    if "kde" in desk:
        argv = ["spectacle", "-b", "-n", "-f", "-o", "{out}"]
    elif session_type == "x11":
        argv = ["import", "-window", "root", "{out}"]
    elif any(w in desk for w in _WLROOTS):
        argv = ["grim", "{out}"]
    else:
        return "unsupported_desktop"  # e.g. GNOME on Wayland: only with a confirmation dialog
    return argv if which(argv[0]) else "tool_missing"


def _uid(kid: str) -> int:
    return pwd.getpwnam(kid).pw_uid


def _read_regular(path: str) -> bytes | None:
    """The file's bytes if it is a regular, non-empty file of sane size (never through a symlink:
    the kid owns the directory)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= MAX_JPEG_BYTES:
            return None
        with os.fdopen(fd, "rb") as f:
            fd = -1
            return f.read()
    finally:
        if fd >= 0:
            os.close(fd)


def _nonempty(path: str) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_size > 0


class Capturer:
    def __init__(self, runner: Runner = subprocess_runner, which: Callable[[str], str | None] = shutil.which,
                 uid_of: Callable[[str], int] = _uid, proc_root: str = "/proc",
                 chown: Callable[[str, int, int], None] = os.chown, tmp_dir: str | None = None) -> None:
        self._run = runner
        self._which = which
        self._uid_of = uid_of
        self._proc = proc_root
        self._chown = chown
        self._tmp = tmp_dir

    def _as_kid(self, kid: str, env: dict[str, str], argv: list[str]) -> list[str]:
        return ["runuser", "-u", kid, "--", "env", *[f"{k}={v}" for k, v in env.items()], *argv]

    def _env(self, kid: str, session: Session) -> tuple[int, dict[str, str]] | None:
        try:
            uid = self._uid_of(kid)
        except (KeyError, OSError):
            return None
        env = session_env(uid, session.id, self._proc)
        return (uid, env) if env else None

    def capture(self, kid: str, session: Session | None) -> tuple[bool, str, str]:
        """(ok, reason, base64 JPEG)."""
        if session is None or session.type not in GRAPHICAL:
            return False, "no_session", ""
        if session.locked:
            return False, "locked", ""  # the picture would only show the lock screen
        if session.state != "active":
            return False, "no_session", ""  # switched away to another user
        found = self._env(kid, session)
        if found is None:
            return False, "no_session", ""
        uid, env = found
        tool = choose_tool(env, session.type, self._which)
        if isinstance(tool, str):
            return False, tool, ""
        conv = next((c for c in ("magick", "convert") if self._which(c)), None)
        if conv is None:
            return False, "tool_missing", ""
        d = tempfile.mkdtemp(prefix="tk-shot-", dir=self._tmp)
        try:
            os.chmod(d, 0o700)
            self._chown(d, uid, -1)
            png, jpg = os.path.join(d, "shot.png"), os.path.join(d, "shot.jpg")
            if self._run(self._as_kid(kid, env, [a.replace("{out}", png) for a in tool]), TIMEOUT_S) != 0 \
                    or not _nonempty(png):
                return False, "failed", ""
            # converted as the kid too: root never parses a file the kid controls
            if self._run(["runuser", "-u", kid, "--", conv, png, "-resize", "1280x>", "-quality", "70", jpg],
                         TIMEOUT_S) != 0:
                return False, "failed", ""
            data = _read_regular(jpg)
            if data is None:
                return False, "failed", ""
            return True, "", base64.b64encode(data).decode("ascii")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def notify(self, kid: str, session: Session | None, text: str) -> None:
        """Tell the kid in the session that a screenshot was taken; failures are only logged."""
        if session is None or not self._which("notify-send"):
            if session is not None:
                log.warning("notify-send missing: %s was not told about the screenshot", kid)
            return
        found = self._env(kid, session)
        if found is None:
            return
        rc = self._run(self._as_kid(kid, found[1], ["notify-send", "-a", "Screen time", "Screen time", text]),
                       TIMEOUT_S)
        if rc != 0:
            log.warning("notify-send for %s failed (exit %s)", kid, rc)
