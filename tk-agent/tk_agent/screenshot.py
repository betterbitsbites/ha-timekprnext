"""One screenshot of the kid's desktop, taken as the kid in the kid's session (never as root on the
kid's display), scaled to a small JPEG that comes back on stdout: root reads no file the kid controls.

The display to capture comes from logind (session type, X display, desktop) and the kid's runtime dir
(`/run/user/<uid>`: the compositor's Wayland socket, the session bus), never from the kid's processes:
a kid could start a process with a made-up environment pointing at a decoy display. Only when logind
has no Desktop (some login managers leave it empty) is the desktop taken from the name of the kid's
compositor process; a faked name can only pick the wrong capture tool, which then fails."""

from __future__ import annotations

import base64
import logging
import os
import pwd
import re
import secrets
import shutil
import signal
import stat
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass

from .sessions import GRAPHICAL, Session
from .window import KWIN_JS, KWIN_SH, XPROP_SH, parse_kwin, parse_xprop

log = logging.getLogger(__name__)

Runner = Callable[[list[str], float], tuple[int, bytes]]

TIMEOUT_S = 12  # capture + conversion; the add-on says "no answer" after 15 s
NOTIFY_TIMEOUT_S = 5
WINDOW_TIMEOUT_S = 5
JOURNAL_TRIES = 3
MAX_JPEG_BYTES = 5 * 1024 * 1024
RUNTIME_ROOT = "/run/user"
PROC_ROOT = "/proc"
# compositor process name (as in /proc/<pid>/comm) -> XDG_CURRENT_DESKTOP it stands for
_COMPOSITORS = {"kwin_wayland": "KDE", "kwin_x11": "KDE", "kwin_wayland_wr": "KDE", "sway": "sway",
                "Hyprland": "Hyprland", "river": "river", "labwc": "labwc", "wayfire": "wayfire",
                "gnome-shell": "GNOME"}
_WAYLAND_RE = re.compile(r"^wayland-(\d+)$")
_WHY = {-1: "timed out or could not run", 3: "cannot create a temp dir in the kid's runtime dir",
        4: "the capture tool wrote no picture"}
TOOL_ERROR_CHARS = 200
_WLROOTS = ("sway", "hyprland", "wlroots", "river", "labwc", "wayfire")

# Runs as the kid: $1 = converter (magick|convert), then the capture tool's argv with "{out}" for the
# picture. The temp dir lives in the kid's runtime dir (visible to an already running spectacle too)
# and goes on every exit; the JPEG goes to stdout. When the tool fails (exit 4), stdout carries the
# start of its error output instead, for the log.
CAPTURE_SH = r"""d=$(mktemp -d "$XDG_RUNTIME_DIR/tk-shot-XXXXXX") || exit 3
trap 'rm -rf "$d"' EXIT
out="$d/shot.png"
conv=$1
shift
n=$#
while [ "$n" -gt 0 ]; do
    a=$1
    shift
    [ "$a" = "{out}" ] && a=$out
    set -- "$@" "$a"
    n=$((n - 1))
done
"$@" </dev/null >/dev/null 2>"$d/err" || { head -c 400 "$d/err"; exit 4; }
[ -s "$out" ] || { head -c 400 "$d/err"; exit 4; }
"$conv" "$out" -resize '1280x>' -quality 70 jpg:- 2>/dev/null"""


@dataclass(frozen=True)
class Account:
    uid: int
    gid: int
    home: str


def _account(kid: str) -> Account:
    pw = pwd.getpwnam(kid)
    return Account(uid=pw.pw_uid, gid=pw.pw_gid, home=pw.pw_dir)


def subprocess_runner(argv: list[str], timeout: float) -> tuple[int, bytes]:
    """(exit code, stdout); -1 on timeout (the whole process group is killed) or if it cannot run."""
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        log.warning("cannot run %s: %s", argv[:1], e)
        return -1, b""
    try:
        out, _ = proc.communicate(timeout=timeout)
        return proc.returncode, out
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        proc.communicate()
        log.warning("screenshot helper timed out after %s s", timeout)
        return -1, b""


def _owned(path: str, uid: int, kind: Callable[[int], bool]) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return st.st_uid == uid and kind(st.st_mode)


def compositor_desktop(uid: int, proc_root: str = PROC_ROOT) -> str:
    """The desktop of the first known compositor process running as `uid`; "" if none is found."""
    try:
        pids = sorted(int(n) for n in os.listdir(proc_root) if n.isdigit())
    except OSError:
        return ""
    for pid in pids:
        try:
            with open(f"{proc_root}/{pid}/comm", encoding="utf-8", errors="replace") as f:
                desk = _COMPOSITORS.get(f.read().strip())
            if desk is None:
                continue
            with open(f"{proc_root}/{pid}/status", encoding="utf-8", errors="replace") as f:
                uid_line = next((line for line in f if line.startswith("Uid:")), "")
        except OSError:
            continue  # the process ended in between
        fields = uid_line.split()
        if len(fields) > 1 and fields[1] == str(uid):
            return desk
    return ""


def kid_env(uid: int, session: Session, runtime_root: str = RUNTIME_ROOT) -> dict[str, str] | None:
    """The display environment of the kid's graphical session; None if there is no display to use."""
    rt = f"{runtime_root}/{uid}"
    env = {"XDG_RUNTIME_DIR": rt, "DBUS_SESSION_BUS_ADDRESS": f"unix:path={rt}/bus",
           "XDG_SESSION_TYPE": session.type}
    if session.desktop:
        env["XDG_CURRENT_DESKTOP"] = session.desktop
    try:
        names = sorted(os.listdir(rt))
    except OSError:
        return None
    if session.type == "x11":
        if not session.display:
            return None
        env["DISPLAY"] = session.display
        xauth = next((n for n in names if n.startswith("xauth_") and _owned(f"{rt}/{n}", uid, stat.S_ISREG)), None)
        if xauth:  # SDDM keeps the cookie here; others use ~/.Xauthority, the default
            env["XAUTHORITY"] = f"{rt}/{xauth}"
        return env
    # the session's compositor started first and holds the lowest number; a nested one gets a higher one
    socks = sorted((int(m.group(1)), n) for n in names if (m := _WAYLAND_RE.match(n))
                   and _owned(f"{rt}/{n}", uid, stat.S_ISSOCK))
    if not socks:
        return None
    env["WAYLAND_DISPLAY"] = socks[0][1]
    return env


def choose_tool(env: dict[str, str], session_type: str,
                which: Callable[[str], str | None] = shutil.which) -> list[str] | str:
    """argv with `{out}` for the picture file, or a reason (`unsupported_desktop`, `tool_missing`)."""
    desk = env.get("XDG_CURRENT_DESKTOP", "").lower()
    if "kde" in desk or "plasma" in desk:  # logind says "KDE", or "plasma" (e.g. CachyOS)
        argv = ["spectacle", "-b", "-i", "-n", "-f", "-o", "{out}"]  # -i: not the kid's open spectacle
    elif session_type == "x11":
        argv = ["import", "-window", "root", "{out}"]
    elif any(w in desk for w in _WLROOTS):
        argv = ["grim", "{out}"]
    else:
        return "unsupported_desktop"  # e.g. GNOME on Wayland: only with a confirmation dialog
    return argv if which(argv[0]) else "tool_missing"


def tool_error(out: bytes) -> str:
    """The first line of the capture tool's error output, printable characters only and shortened:
    the kid's session writes it, so it must not forge log lines or flood the log."""
    line = next((ln for ln in out.decode("utf-8", "replace").splitlines() if ln.strip()), "")
    return "".join(c for c in line if c.isprintable()).strip()[:TOOL_ERROR_CHARS]


class Capturer:
    def __init__(self, runner: Runner = subprocess_runner, which: Callable[[str], str | None] = shutil.which,
                 account_of: Callable[[str], Account] = _account, runtime_root: str = RUNTIME_ROOT,
                 proc_root: str = PROC_ROOT, sleep: Callable[[float], None] = time.sleep,
                 now: Callable[[], float] = time.time) -> None:
        self._run = runner
        self._sleep = sleep
        self._now = now
        self._win_warned: set[tuple[str, str]] = set()
        self._which = which
        self._account_of = account_of
        self._rt_root = runtime_root
        self._proc_root = proc_root

    def _as_kid(self, kid: str, acct: Account, env: dict[str, str], argv: list[str]) -> list[str]:
        """setpriv, not runuser: no PAM, so no extra logind session that would show up as the kid's."""
        return ["setpriv", f"--reuid={acct.uid}", f"--regid={acct.gid}", "--init-groups", "env", "-i",
                f"HOME={acct.home}", f"USER={kid}", f"LOGNAME={kid}", "PATH=/usr/local/bin:/usr/bin:/bin",
                *[f"{k}={v}" for k, v in env.items()], *argv]

    def _target(self, kid: str, session: Session) -> tuple[Account, dict[str, str]] | None:
        try:
            acct = self._account_of(kid)
        except (KeyError, OSError):
            return None
        env = kid_env(acct.uid, session, self._rt_root)
        if env and "XDG_CURRENT_DESKTOP" not in env:  # logind has no Desktop: ask the compositor's name
            desk = compositor_desktop(acct.uid, self._proc_root)
            if desk:
                env["XDG_CURRENT_DESKTOP"] = desk
        return (acct, env) if env else None

    def capture(self, kid: str, session: Session | None) -> tuple[bool, str, str]:
        """(ok, reason, base64 JPEG)."""
        if session is None or session.type not in GRAPHICAL:
            return False, "no_session", ""
        if session.locked:
            return False, "locked", ""  # the picture would only show the lock screen
        if session.state != "active":
            return False, "no_session", ""  # switched away to another user
        found = self._target(kid, session)
        if found is None:
            return False, "no_session", ""
        acct, env = found
        tool = choose_tool(env, session.type, self._which)
        if isinstance(tool, str):
            return False, tool, ""
        conv = next((c for c in ("magick", "convert") if self._which(c)), None)
        if conv is None:
            return False, "tool_missing", ""
        rc, out = self._run(self._as_kid(kid, acct, env, ["sh", "-c", CAPTURE_SH, "tk-shot", conv, *tool]), TIMEOUT_S)
        if rc != 0 or not out.startswith(b"\xff\xd8") or len(out) > MAX_JPEG_BYTES:
            why = _WHY.get(rc, "the conversion to JPEG failed" if rc else "no JPEG came back")
            err = tool_error(out) if rc == 4 else ""
            log.warning("screenshot of %s failed (exit %s, %d bytes): %s", kid, rc, len(out),
                        f"{why}: {err}" if err else why)
            return False, "failed", ""
        return True, "", base64.b64encode(out).decode("ascii")

    def notify(self, kid: str, session: Session | None, text: str) -> None:
        """Tell the kid in the session that a screenshot was taken; failures are only logged."""
        if session is None:
            return
        if not self._which("notify-send"):
            log.warning("notify-send missing: %s was not told about the screenshot", kid)
            return
        found = self._target(kid, session)
        if found is None:
            return
        acct, env = found
        rc, _ = self._run(self._as_kid(kid, acct, env, ["notify-send", "-a", "Screen time", "Screen time", text]),
                          NOTIFY_TIMEOUT_S)
        if rc != 0:
            log.warning("notify-send for %s failed (exit %s)", kid, rc)

    def message(self, kid: str, session: Session | None, title: str, text: str) -> None:
        """A parent's message as a critical notification (stays until clicked away on most desktops);
        failures are only logged."""
        if session is None:
            return
        if not self._which("notify-send"):
            log.warning("notify-send missing: message for %s not shown", kid)
            return
        found = self._target(kid, session)
        if found is None:
            log.warning("message for %s not shown: no display found", kid)
            return
        acct, env = found
        argv = ["notify-send", "-u", "critical", "-a", "Screen time", "-i", "dialog-information", "--", title, text]
        rc, _ = self._run(self._as_kid(kid, acct, env, argv), NOTIFY_TIMEOUT_S)
        if rc != 0:
            log.warning("notify-send of a message for %s failed (exit %s)", kid, rc)

    def _win_failed(self, kid: str, why: str) -> tuple[str, str]:
        if (kid, why) not in self._win_warned:  # every tick would repeat it
            self._win_warned.add((kid, why))
            log.warning("cannot read the active window of %s: %s", kid, why)
        return "", ""

    def active_window(self, kid: str, session: Session | None) -> tuple[str, str]:
        """(title, app) of the kid's active window; ("", "") if it cannot be read or there is none.
        Read only in an active, unlocked graphical session."""
        if session is None or session.type not in GRAPHICAL or session.locked or session.state != "active":
            return "", ""
        found = self._target(kid, session)
        if found is None:
            return "", ""
        acct, env = found
        desk = env.get("XDG_CURRENT_DESKTOP", "").lower()
        if "kde" in desk or "plasma" in desk:
            if not self._which("dbus-send"):
                return self._win_failed(kid, "dbus-send missing")
            token = secrets.token_hex(8)
            since = int(self._now()) - 2
            rc, _ = self._run(self._as_kid(kid, acct, env, ["sh", "-c", KWIN_SH, "tk-win", KWIN_JS % token]),
                              WINDOW_TIMEOUT_S)
            if rc != 0:
                return self._win_failed(kid, f"KWin script failed (exit {rc})")
            for i in range(JOURNAL_TRIES):  # journald may write the line a moment later
                if i:
                    self._sleep(0.3)
                _, out = self._run(["journalctl", f"_UID={acct.uid}", f"--since=@{since}", "-o", "cat",
                                    "--no-pager", "-q"], WINDOW_TIMEOUT_S)
                got = parse_kwin(out.decode("utf-8", "replace"), token)
                if got is not None:
                    self._win_warned.discard((kid, "no answer from KWin"))
                    return got
            return self._win_failed(kid, "no answer from KWin")
        if session.type == "x11":
            if not self._which("xprop"):
                return self._win_failed(kid, "xprop missing")
            rc, out = self._run(self._as_kid(kid, acct, {**env, "LC_ALL": "C.UTF-8"}, ["sh", "-c", XPROP_SH]),
                                WINDOW_TIMEOUT_S)
            if rc != 0:
                return self._win_failed(kid, f"xprop failed (exit {rc})")
            return parse_xprop(out.decode("utf-8", "replace"))
        return "", ""  # e.g. GNOME on Wayland: no way without an extension
