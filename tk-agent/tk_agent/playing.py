"""Which PlayTime activities run now: timekpr's activity masks matched against the kid's processes.

Mirrors timekpr-nExT 0.5.x (`server/user/playtime.py`): an activity is `mask[description]`; the
mask is used as a full-match regex (`^mask$`; escaped if it is not a valid regex) after removing
all `[` and `]`; it is matched against the real executable path (`readlink /proc/<pid>/exe`), and
with timekpr's "enhanced activity monitor" also against the command line (first 512 chars).
A process belongs to the user who owns its `/proc/<pid>/exe` link. Read-only: timekpr itself is
only touched through `timekpra` (the masks come from `timekpra --getuserinfo`).
"""

from __future__ import annotations

import os
import pwd
import re
from dataclasses import dataclass
from typing import Callable

MAX_CMDLINE = 512  # timekpr's TK_MAX_CMD_SRCH


@dataclass(frozen=True)
class Activity:
    pattern: re.Pattern[str]
    label: str  # the description from timekpr, "" if none
    core: str  # the mask without leading/trailing ".*", a readable fallback name


def parse_activities(field: str) -> list[Activity]:
    """Parse the `PLAYTIME_ACTIVITIES` value of `timekpra --getuserinfo` (`;`-separated)."""
    out = []
    for entry in field.split(";"):
        entry = entry.strip()
        if not entry:
            continue
        mask, label = entry, ""
        if entry.endswith("]") and "[" in entry:
            i = entry.rindex("[")
            mask, label = entry[:i], entry[i + 1:-1]
        try:
            re.compile(f"^{mask}$")
            flt = mask
        except re.error:
            flt = re.escape(mask)
        flt = flt.replace("[", "").replace("]", "")
        try:
            pattern = re.compile(f"^{flt}$")
        except re.error:
            continue  # cannot happen in timekpr's own data; skip rather than fail the report
        core = re.sub(r"^(\.\*)+|(\.\*)+$", "", mask) or mask
        out.append(Activity(pattern, label.strip(), core))
    return out


def find_playing(activities: list[Activity], procs: list[tuple[str, str]]) -> list[str]:
    """Sorted names of the activities that match (exe path first; the command line only if no
    executable matched, as with timekpr's enhanced monitor)."""
    by_exe, by_cmd = set(), set()
    for exe, cmdline in procs:
        for a in activities:
            if a.pattern.search(exe):
                by_exe.add(a.label or os.path.basename(exe) or a.core)
            elif cmdline and a.pattern.search(cmdline[:MAX_CMDLINE]):
                by_cmd.add(a.label or a.core)
    return sorted(by_exe or by_cmd)


def _uid(user: str) -> int:
    return pwd.getpwnam(user).pw_uid


class ProcScanner:
    """Lists (exe path, command line) of a user's processes from /proc."""

    def __init__(self, root: str = "/proc", uid_of: Callable[[str], int] = _uid) -> None:
        self._root = root
        self._uid_of = uid_of

    def processes(self, user: str) -> list[tuple[str, str]]:
        uid = self._uid_of(user)  # KeyError for an unknown user
        out = []
        for name in sorted(os.listdir(self._root)):
            if not name.isdecimal():
                continue
            d = os.path.join(self._root, name)
            try:
                link = os.path.join(d, "exe")
                if os.lstat(link).st_uid != uid:
                    continue
                exe = os.readlink(link)
                with open(os.path.join(d, "cmdline"), "rb") as f:
                    raw = f.read(MAX_CMDLINE * 4)
            except OSError:
                continue  # gone meanwhile, or a kernel thread without exe
            cmdline = raw.replace(b"\x00", b" ").decode("utf-8", "replace").strip()[:MAX_CMDLINE]
            out.append((exe, cmdline))
        return out
