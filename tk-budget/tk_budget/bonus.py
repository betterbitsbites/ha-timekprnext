"""Bonus account math (no I/O): offered amounts, rollover, nightly return, learning credit, callbacks.

See docs/superpowers/specs/2026-12-05-bonus-design.md.
"""

from __future__ import annotations

import re

TEXTS = {
    "en": {
        "rollover": "{kid}: {minutes} min from {week} onto the bonus account, balance {balance} min",
    },
    "de": {
        "rollover": "{kid}: {minutes} min aus {week} aufs Bonuskonto, Stand {balance} min",
    },
}

CALLBACK_PREFIX = "/tkb"
_CALLBACK_RE = re.compile(r"^/tkb (\d+) (\d+|no)$")


def offered_amounts(minutes: int) -> list[int]:
    """Full, 3/4, 1/2, 1/4 of `minutes`, rounded to 5 (half up), at least 5, duplicates dropped."""
    out: list[int] = []
    for quarters in (4, 3, 2, 1):
        m = max(5, (2 * minutes * quarters + 20) // 40 * 5)
        if m not in out:
            out.append(m)
    return out


def rollover_s(play_allowance_s: int, play_used_s: int, total_allowance_s: int | None) -> int:
    """Last week's play rest, capped by the room the total limit left for play (None = no total limit)."""
    room = play_allowance_s if total_allowance_s is None else min(play_allowance_s, total_allowance_s)
    return max(0, room - play_used_s)


def return_s(redeemed_s: int, play_rest_s: int | None) -> int:
    """Unused part of a day's redeemed bonus; None = no play limit active (all of it is unused)."""
    if play_rest_s is None:
        return redeemed_s
    return min(redeemed_s, max(0, play_rest_s))


def learn_credit_s(grants: dict[str, int], used: dict[str, int], today: str) -> int:
    """Extra weekly total allowance on `today`: today's learning grant plus learning used on earlier days."""
    earlier = sum(min(g, used.get(d, 0)) for d, g in grants.items() if d < today)
    return grants.get(today, 0) + earlier


def callback_data(request_id: int, minutes: int | None) -> str:
    return f"{CALLBACK_PREFIX} {request_id} {'no' if minutes is None else minutes}"


def parse_callback(data: object) -> tuple[int, int | None] | None:
    m = _CALLBACK_RE.match(data) if isinstance(data, str) else None
    if not m:
        return None
    return int(m.group(1)), None if m.group(2) == "no" else int(m.group(2))


def text(lang: str, key: str, **kw: object) -> str:
    return TEXTS.get(lang, TEXTS["en"])[key].format(**kw)
