"""Thin wrapper around the `timekpra` CLI (the only way this project touches timekpr).

Formats verified in spike/RESULTS.md (timekpr-next 0.5.10): `--settimeleft <user> = <seconds>`,
time left is `ACTUAL_TIME_LEFT_DAY` (seconds) in `--getuserinfort`; play time uses
`--setplaytimeleft` and `ACTUAL_PLAYTIME_LEFT_DAY` the same way (RESULTS.md (f), (h)).
timekpra exits 0 even for values it ignores, so callers read the value back instead of
trusting the exit code.
For a user without a session there is no real-time info and writes are ignored.
"""

from __future__ import annotations

import os
import re
import subprocess
from typing import Callable

LOCKOUT_TYPES = ("lock", "shutdown", "terminate", "suspend")
_TIME_LEFT_RE = re.compile(r"^ACTUAL_TIME_LEFT_DAY:\s*(\S+)\s*$", re.MULTILINE)
_PLAY_LEFT_RE = re.compile(r"^ACTUAL_PLAYTIME_LEFT_DAY:\s*(\S+)\s*$", re.MULTILINE)
_PLAY_COUNT_RE = re.compile(r"^ACTUAL_ACTIVE_PLAYTIME_ACTIVITY_COUNT:\s*(\S+)\s*$", re.MULTILINE)
_PLAY_ACTIVITIES_RE = re.compile(r"^PLAYTIME_ACTIVITIES:[ \t]*(.*?)[ \t]*$", re.MULTILINE)
_USERLIST_HEADER_RE =re.compile(r"^\d+ users? in total:$")

Runner = Callable[[list[str]], str]


class TimekpraError(RuntimeError):
    pass


def english_env() -> dict[str, str]:
    """The environment with untranslated output: timekpra (gettext) and loginctl follow the system
    language, which systemd passes to the service, and the agent parses the English texts."""
    return {**os.environ, "LANGUAGE": "C", "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8"}


def subprocess_runner(argv: list[str]) -> str:
    try:
        proc = subprocess.run(["timekpra", *argv], capture_output=True, text=True, timeout=20, check=False,
                              env=english_env())
    except (OSError, subprocess.TimeoutExpired) as e:
        raise TimekpraError(f"timekpra {argv[0]} failed: {e}") from e
    if proc.returncode != 0:
        raise TimekpraError(f"timekpra {argv[0]} exited {proc.returncode}: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout


class Timekpra:
    def __init__(self, runner: Runner = subprocess_runner) -> None:
        self._run = runner

    def users(self) -> list[str]:
        """timekpr's users: a header `N users in total:`, then one name per line."""
        lines = [line.strip() for line in self._run(["--userlist"]).splitlines() if line.strip()]
        if not lines or not _USERLIST_HEADER_RE.match(lines[0]):
            raise TimekpraError("unexpected timekpra --userlist output")
        return lines[1:]

    def time_left_s(self, user: str) -> int | None:
        """Seconds left today, or None if the user has no session (timekpra prints only the
        header then, and `--settimeleft` has no effect: verified in Task 9)."""
        out = self._realtime(user)
        return None if out is None else _int_field(out, user, _TIME_LEFT_RE, "ACTUAL_TIME_LEFT_DAY")

    def play_left_s(self, user: str) -> int | None:
        """PlayTime seconds left today (`ACTUAL_PLAYTIME_LEFT_DAY`; 0 while PlayTime is off),
        or None if the user has no session (same header-only rule as `time_left_s`)."""
        out = self._realtime(user)
        return None if out is None else _int_field(out, user, _PLAY_LEFT_RE, "ACTUAL_PLAYTIME_LEFT_DAY")

    def play_rt(self, user: str) -> tuple[int, int] | None:
        """(play left, number of running PlayTime activities) from one `--getuserinfort`
        call, or None if the user has no session."""
        out = self._realtime(user)
        if out is None:
            return None
        return (_int_field(out, user, _PLAY_LEFT_RE, "ACTUAL_PLAYTIME_LEFT_DAY"),
                _int_field(out, user, _PLAY_COUNT_RE, "ACTUAL_ACTIVE_PLAYTIME_ACTIVITY_COUNT"))

    def play_activities(self, user: str) -> str:
        """The raw `PLAYTIME_ACTIVITIES` value (`mask[description];...`, "" if none set)."""
        m = _PLAY_ACTIVITIES_RE.search(self._run(["--getuserinfo", _user(user)]))
        if not m:
            raise TimekpraError(f"PLAYTIME_ACTIVITIES missing in timekpra output for {user}")
        return m.group(1)

    def _realtime(self, user: str) -> str | None:
        out = self._run(["--getuserinfort", _user(user)])
        if [line for line in out.splitlines() if line.strip()] == [f"# Configuration for user {user}:"]:
            return None
        return out

    def set_time_left_s(self, user: str, seconds: int) -> None:
        self._run(["--settimeleft", _user(user), "=", str(max(0, int(seconds)))])

    def set_play_left_s(self, user: str, seconds: int) -> None:
        self._run(["--setplaytimeleft", _user(user), "=", str(max(0, int(seconds)))])

    def set_play_activities(self, user: str, value: str) -> None:
        """Replace the user's PlayTime activities (`mask[name];...`, empty = none)."""
        self._run(["--setplaytimeactivities", _user(user), value])

    def set_lockout_type(self, user: str, value: str) -> None:
        if value not in LOCKOUT_TYPES:
            raise ValueError(f"unsupported lockout type {value!r}")
        self._run(["--setlockouttype", _user(user), value])


def _int_field(out: str, user: str, pattern: re.Pattern[str], name: str) -> int:
    m = pattern.search(out)
    if not m:
        raise TimekpraError(f"{name} missing in timekpra output for {user}")
    try:
        return int(m.group(1))
    except ValueError:
        raise TimekpraError(f"{name} not an integer: {m.group(1)!r}") from None


def _user(user: str) -> str:
    if not user or user.startswith("-") or any(c.isspace() for c in user):
        raise ValueError(f"invalid user name {user!r}")
    return user
