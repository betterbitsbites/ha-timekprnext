"""Game-like processes of a kid, for "played without play time" (spec 2026-12-22-unmatched-games-design.md).

A process looks like a game while its CPU time grows by at least CPU_SHARE of one core per tick, or its
DRM render engine time (`/proc/<pid>/fdinfo/*`, drm-engine-gfx/render) grows. It becomes a candidate after
SUSTAIN_S seconds of such signs on consecutive ticks. Read-only, from /proc only."""

from __future__ import annotations

import os
import pwd
import re
from collections.abc import Callable
from dataclasses import dataclass, field

SUSTAIN_S = 180
CPU_SHARE = 0.2
GPU_SHARE = 0.02  # render engine busy at least this share of the time: idle UIs stay far below
DELETED = " (deleted)"  # /proc/<pid>/exe of a program replaced by an update since it started
MAX_CMDLINE = 4096
# lower case; compared with the lower-cased basename
NOT_GAMES = frozenset({
    # browsers
    "firefox", "firefox-bin", "librewolf", "chrome", "chromium", "brave", "vivaldi-bin", "opera", "msedge",
    "zen", "zen-bin", "thunderbird",
    # desktops, compositors, X servers
    "plasmashell", "kwin_wayland", "kwin_x11", "xwayland", "xorg", "xorg.bin", "gnome-shell", "sway", "hyprland",
    "labwc", "wayfire", "niri", "cosmic-comp", "river", "weston", "kded6", "krunner", "baloo_file",
    "plasma-systemmonitor", "plasma-discover", "gnome-software", "spectacle",
    # video players, terminals, chat, editors
    "mpv", "vlc", "haruna", "celluloid", "totem", "kitty", "alacritty", "wezterm-gui", "foot", "konsole",
    "discord", "electron", "code", "obs",
    # Steam client, shells, build tools
    "steam", "steamwebhelper", "bash", "zsh", "fish", "sh", "cc1", "cc1plus", "rustc", "cargo", "make",
    "ninja", "ld",
})
_WINE = frozenset({"wine", "wine64", "wine-preloader", "wine64-preloader"})
_ENGINE_KEYS = ("drm-engine-gfx", "drm-engine-render")
_APPID_RE = re.compile(r"AppId=(\d+)")


def _uid(user: str) -> int:
    return pwd.getpwnam(user).pw_uid


def program_name(exe: str, args: list[str]) -> str:
    """A readable name: the .exe for Wine, the jar for java, the app id for Steam's reaper, else the basename."""
    base = os.path.basename(exe)
    if base in _WINE:
        exe_arg = next((a for a in args if a.lower().endswith(".exe")), None)
        if exe_arg:
            return re.split(r"[/\\]", exe_arg)[-1]
    elif base == "java":
        if "-jar" in args and args.index("-jar") + 1 < len(args):
            return os.path.basename(args[args.index("-jar") + 1])
    elif base == "reaper":
        m = _APPID_RE.search(" ".join(args))
        if m:
            return f"Steam app {m.group(1)}"
    return base


@dataclass
class _Proc:
    exe: str
    name: str
    cpu: int
    gpu: dict[str, int] = field(default_factory=dict)
    since: float | None = None


class GameDetector:
    def __init__(self, proc_root: str = "/proc", uid_of: Callable[[str], int] = _uid,
                 clk_tck: int | None = None) -> None:
        self._root = proc_root
        self._uid_of = uid_of
        self._tck = clk_tck or os.sysconf("SC_CLK_TCK")
        self._procs: dict[str, dict[tuple[int, int], _Proc]] = {}
        self._last: dict[str, float] = {}

    def reset(self, user: str) -> None:
        self._procs.pop(user, None)
        self._last.pop(user, None)

    def observe(self, user: str, now: float) -> list[tuple[str, str]]:
        """Sorted (exe, name) of the user's candidates, one per exe."""
        uid = self._uid_of(user)
        prev = self._procs.get(user, {})
        last = self._last.get(user)
        dt = now - last if last is not None else 0.0
        cur: dict[tuple[int, int], _Proc] = {}
        for name in os.listdir(self._root):
            if not name.isdecimal():
                continue
            got = self._read(int(name), uid)
            if got is None:
                continue
            key, p = got
            old = prev.get(key)
            if old is not None and dt > 0:
                cpu_sign = p.cpu - old.cpu >= CPU_SHARE * dt * self._tck
                gpu_ns = sum(max(0, v - old.gpu[c]) for c, v in p.gpu.items() if c in old.gpu)
                gpu_sign = gpu_ns >= GPU_SHARE * dt * 1e9
                if cpu_sign or gpu_sign:
                    p.since = old.since if old.since is not None else now
            cur[key] = p
        self._procs[user] = cur
        self._last[user] = now
        found = {p.exe: p.name for p in cur.values() if p.since is not None and now - p.since >= SUSTAIN_S}
        return sorted(found.items())

    def _read(self, pid: int, uid: int) -> tuple[tuple[int, int], _Proc] | None:
        d = os.path.join(self._root, str(pid))
        try:
            link = os.path.join(d, "exe")
            if os.lstat(link).st_uid != uid:
                return None
            exe = os.readlink(link)
            if exe.endswith(DELETED):
                exe = exe[: -len(DELETED)]
            if os.path.basename(exe).lower() in NOT_GAMES:
                return None
            with open(os.path.join(d, "stat"), encoding="utf-8", errors="replace") as f:
                fields = f.read().rpartition(")")[2].split()
            cpu, start = int(fields[11]) + int(fields[12]), int(fields[19])
            with open(os.path.join(d, "cmdline"), "rb") as f:
                args = [a.decode("utf-8", "replace") for a in f.read(MAX_CMDLINE).split(b"\x00") if a]
        except (OSError, ValueError, IndexError):
            return None  # gone meanwhile, a kernel thread, or unreadable
        return (pid, start), _Proc(exe, program_name(exe, args), cpu, self._gpu(d))

    @staticmethod
    def _gpu(d: str) -> dict[str, int]:
        """Render engine time in ns per DRM client of the process."""
        out: dict[str, int] = {}
        try:
            names = os.listdir(os.path.join(d, "fdinfo"))
        except OSError:
            return out
        for n in names:
            client, total = None, 0
            try:
                with open(os.path.join(d, "fdinfo", n), encoding="utf-8", errors="replace") as f:
                    for line in f:
                        key, _, value = line.partition(":")
                        if key == "drm-client-id":
                            client = value.strip()
                        elif key in _ENGINE_KEYS:
                            total += int(value.split()[0])
            except (OSError, ValueError, IndexError):
                continue
            if client is not None:
                out[client] = max(out.get(client, 0), total)
        return out
