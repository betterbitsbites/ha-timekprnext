"""Bonus account math (no I/O): offered amounts, rollover, nightly return, learning credit, callbacks.

See docs/superpowers/specs/2026-12-05-bonus-design.md.
"""

from __future__ import annotations

import re

TEXTS = {
    "en": {
        "rollover": "{kid}: {minutes} min from {week} onto the bonus account, balance {balance} min",
        "kind_credit": "a bonus credit of", "kind_redeem": "to redeem bonus:", "kind_learn": "learning time:",
        "ask": "{kid} would like {kind} {minutes} min (bonus account: {balance} min)",
        "none": "none",
        "pending": "pending: {kind} {minutes} min",
        "approved": "approved: {minutes} min by {by}",
        "rejected": "rejected by {by}",
        "no_balance": "rejected: no bonus left",
        "expired": "expired",
        "withdrawn": "withdrawn",
        "refused_open": "refused: a request is already open",
        "refused_minutes": "refused: 5 to 240 minutes in steps of 5",
        "refused_reason": "refused: a bonus credit needs a reason",
        "refused_balance": "refused: only {balance} min on the bonus account",
        "refused_play": "refused: play time is not limited right now",
        "refused_parents": "refused: no parent configured",
        "msg_approved": "✅ {minutes} min approved by {by}",
        "msg_rejected": "❌ rejected by {by}",
        "msg_expired": "⌛ expired",
        "msg_withdrawn": "↩️ withdrawn by {kid}",
        "msg_no_balance": "❌ no bonus left",
        "short": {"credit": "bonus credit", "redeem": "redeem bonus", "learn": "learning time"},
        "ans_ok": "✅ {minutes} min", "ans_no": "❌", "ans_not_allowed": "not allowed",
        "ans_decided": "already decided", "ans_invalid": "invalid", "ans_expired": "expired",
        "ans_withdrawn": "withdrawn",
    },
    "de": {
        "rollover": "{kid}: {minutes} min aus {week} aufs Bonuskonto, Stand {balance} min",
        "kind_credit": "eine Bonus-Gutschrift über", "kind_redeem": "Bonus einlösen:", "kind_learn": "Lernzeit:",
        "ask": "{kid} möchte {kind} {minutes} min (Bonuskonto: {balance} min)",
        "none": "keine",
        "pending": "wartet: {kind} {minutes} min",
        "approved": "freigegeben: {minutes} min von {by}",
        "rejected": "abgelehnt von {by}",
        "no_balance": "abgelehnt: kein Bonus mehr",
        "expired": "abgelaufen",
        "withdrawn": "zurückgezogen",
        "refused_open": "nicht gesendet: es ist schon eine Anfrage offen",
        "refused_minutes": "nicht gesendet: 5 bis 240 Minuten in 5er-Schritten",
        "refused_reason": "nicht gesendet: eine Gutschrift braucht eine Begründung",
        "refused_balance": "nicht gesendet: nur {balance} min auf dem Bonuskonto",
        "refused_play": "nicht gesendet: Spielzeit ist gerade nicht begrenzt",
        "refused_parents": "nicht gesendet: kein Elternteil eingetragen",
        "msg_approved": "✅ {minutes} min freigegeben von {by}",
        "msg_rejected": "❌ abgelehnt von {by}",
        "msg_expired": "⌛ abgelaufen",
        "msg_withdrawn": "↩️ zurückgezogen von {kid}",
        "msg_no_balance": "❌ kein Bonus mehr",
        "short": {"credit": "Bonus-Gutschrift", "redeem": "Bonus einlösen", "learn": "Lernzeit"},
        "ans_ok": "✅ {minutes} min", "ans_no": "❌", "ans_not_allowed": "nicht berechtigt",
        "ans_decided": "schon entschieden", "ans_invalid": "ungültig", "ans_expired": "abgelaufen",
        "ans_withdrawn": "zurückgezogen",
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
