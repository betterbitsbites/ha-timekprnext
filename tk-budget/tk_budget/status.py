"""Ready-made status texts in the card language, so cards can show them without templates.

The kid's card must not use templates (ha-rbac refuses them for restricted users), so tk-budget
publishes what the parents' cards compute in Jinja: which limit binds, where the kid is logged in and
the status line ("96 min left today" / "limited by PC + phone · Play unlimited").
"""

from __future__ import annotations

from typing import Iterable

from .cards import T
from .engine import Limit

KIND_LABELS = {"wayland": "Wayland", "x11": "X11", "tty": "Text"}
_LIMIT_NAMES = {"week": "week", "day": "daily_limit", "combined": "combined"}  # Limit.key -> T key


def _t(lang: str) -> dict:
    return T.get(lang, T["en"])


def _min(s: int) -> int:
    return int(round(s / 60))  # as the minute sensors round


def limited_by(limits: Iterable[Limit], lang: str, locked: bool = False) -> str:
    """Name of the active total limit with the least time left (first on a tie); "unlimited" if none;
    "Day unlock" while the day waits for the parents' unlock."""
    t = _t(lang)
    if locked:
        return t["day_unlock"]
    low: Limit | None = None
    for lim in limits:
        if lim.active and (low is None or lim.remaining_s < low.remaining_s):
            low = lim
    return t[_LIMIT_NAMES[low.key]] if low else t["unlimited"]


def presence_text(where: list[dict], lang: str) -> str:
    """E.g. "pc1: aktiv (Wayland) · pc2: gesperrt (X11)"; "nirgends angemeldet" if nowhere."""
    t = _t(lang)
    parts = []
    for w in where:
        text = f"{w['host']}: {t['states'].get(w['state'], w['state'])}"
        if w.get("kind") in KIND_LABELS:
            text += f" ({KIND_LABELS[w['kind']]})"
        parts.append(text)
    return " · ".join(parts) or t["nowhere"]


def status(limits: list[Limit], play_limited: bool, play_s: int, lang: str,
           locked: bool = False, playing: str = "none") -> dict[str, str]:
    """The parents' status line as state keys: `status` (time left), `status_bound` ("limited by …",
    "" without a limit), `status_play` (whether play time runs now, and what is left of it) and
    `status_detail` (bound plus play). `playing` is the sensor "Playing": group names or "none"."""
    t = _t(lang)
    running = not locked and playing not in ("", "none")
    run = f"🎮 {t['play_running']} ({playing})" if running else t["play_idle"]
    if locked:
        bound = f"{t['bound_by']} {t['day_unlock']}"
        play = f"{run} · 0 min"
        return {"status": t["waiting_unlock"], "status_bound": bound, "status_play": play,
                "status_detail": f"{bound} · {play}"}
    active = [lim for lim in limits if lim.active]
    if active:
        rest = min(lim.remaining_s for lim in active)
        head = f"{_min(rest)} {t['left_today']}"
        bound = f"{t['bound_by']} {limited_by(limits, lang)}"
    else:
        head, bound = t["unlimited"], ""
    play = f"{run} · {_min(play_s)} min" if play_limited else f"{run} · {t['unlimited']}"
    return {"status": head, "status_bound": bound, "status_play": play,
            "status_detail": f"{bound} · {play}" if bound else play}
