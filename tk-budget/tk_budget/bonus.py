"""Bonus account math (no I/O): offered amounts, rollover, nightly return, learning credit, callbacks.

See docs/superpowers/specs/2026-12-05-bonus-design.md.
"""

from __future__ import annotations

import re

TEXTS = {
    "en": {
        "rollover": "{kid}: {minutes} min playtime left from {week} onto the playtime reserve, now {balance} min",
        "ask": "{kid} would like: {kind}, {minutes} min",
        "ask_balance": " (playtime reserve: {balance} min)",
        "none": "none",
        "pending": "pending: {kind}, {minutes} min",
        "approved": "approved: {minutes} min by {by}",
        "rejected": "rejected by {by}",
        "no_balance": "rejected: playtime reserve is empty",
        "expired": "expired",
        "withdrawn": "withdrawn",
        "refused_open": "refused: a request is already open",
        "refused_minutes": "refused: 0.5 to 3 hours in half hours",
        "refused_reason": "refused: topping up the playtime reserve needs a reason",
        "refused_balance": "refused: only {balance} min in the playtime reserve",
        "refused_play": "refused: play time is not limited right now",
        "refused_parents": "refused: no parent configured",
        "msg_approved": "✅ {minutes} min approved by {by}",
        "msg_rejected": "❌ rejected by {by}",
        "msg_expired": "⌛ expired",
        "msg_withdrawn": "↩️ withdrawn by {kid}",
        "msg_no_balance": "❌ playtime reserve is empty",
        "ans_ok": "✅ {minutes} min", "ans_no": "❌", "ans_not_allowed": "not allowed",
        "ans_decided": "already decided", "ans_invalid": "invalid", "ans_expired": "expired",
        "ans_withdrawn": "withdrawn",
        "ask_unlock_login": "{kid} logged in on {host} – unlock the day?",
        "ask_unlock": "{kid} would like to unlock the day",
        "msg_unlocked": "✅ day unlocked by {by}",
        "unlocked": "day unlocked by {by}",
        "relocked": "day unlock withdrawn by {by}",
        "pending_unlock": "waiting: unlock the day",
        "refused_locked": "refused: unlock the day first",
        "refused_unlocked": "refused: the day is already unlocked",
        "ans_unlocked": "✅ unlocked",
        "revoked": "revoked: {minutes} min by {by}",
        "msg_revoked": "↩️ {minutes} min revoked by {by}",
        "ans_revoked": "↩️ {minutes} min", "ans_too_late": "too late", "ans_already_revoked": "already revoked",
        "btn_undo": "↩️ Revoke", "by_card": "parent",
    },
    "de": {
        "rollover": "{kid}: {minutes} min Playtime aus {week} in die Playtime-Reserve, jetzt {balance} min",
        "ask": "{kid} möchte: {kind}, {minutes} min",
        "ask_balance": " (Playtime-Reserve: {balance} min)",
        "none": "keine",
        "pending": "wartet: {kind}, {minutes} min",
        "approved": "freigegeben: {minutes} min von {by}",
        "rejected": "abgelehnt von {by}",
        "no_balance": "abgelehnt: Playtime-Reserve ist leer",
        "expired": "abgelaufen",
        "withdrawn": "zurückgezogen",
        "refused_open": "nicht gesendet: es ist schon eine Anfrage offen",
        "refused_minutes": "nicht gesendet: 0,5 bis 3 Stunden in halben Stunden",
        "refused_reason": "nicht gesendet: zum Aufstocken der Playtime-Reserve bitte eine Begründung angeben",
        "refused_balance": "nicht gesendet: nur {balance} min in der Playtime-Reserve",
        "refused_play": "nicht gesendet: Playtime ist gerade nicht begrenzt",
        "refused_parents": "nicht gesendet: kein Elternteil eingetragen",
        "msg_approved": "✅ {minutes} min freigegeben von {by}",
        "msg_rejected": "❌ abgelehnt von {by}",
        "msg_expired": "⌛ abgelaufen",
        "msg_withdrawn": "↩️ zurückgezogen von {kid}",
        "msg_no_balance": "❌ Playtime-Reserve ist leer",
        "ans_ok": "✅ {minutes} min", "ans_no": "❌", "ans_not_allowed": "nicht berechtigt",
        "ans_decided": "schon entschieden", "ans_invalid": "ungültig", "ans_expired": "abgelaufen",
        "ans_withdrawn": "zurückgezogen",
        "ask_unlock_login": "{kid} hat sich an {host} angemeldet – Tag freischalten?",
        "ask_unlock": "{kid} möchte den Tag freischalten",
        "msg_unlocked": "✅ Tag freigeschaltet von {by}",
        "unlocked": "Tag freigeschaltet von {by}",
        "relocked": "Tagesfreigabe zurückgezogen von {by}",
        "pending_unlock": "wartet: Tag freischalten",
        "refused_locked": "nicht gesendet: erst den Tag freischalten",
        "refused_unlocked": "nicht gesendet: der Tag ist schon freigeschaltet",
        "ans_unlocked": "✅ freigeschaltet",
        "revoked": "zurückgenommen: {minutes} min von {by}",
        "msg_revoked": "↩️ {minutes} min zurückgenommen von {by}",
        "ans_revoked": "↩️ {minutes} min", "ans_too_late": "zu spät", "ans_already_revoked": "schon zurückgenommen",
        "btn_undo": "↩️ Zurücknehmen", "by_card": "Eltern (Karte)",
    },
}

SEPARATOR = "━━━━━━━━━━━━━━━━"  # ends every settled request message in Telegram

CALLBACK_PREFIX = "/tkb"
_CALLBACK_RE = re.compile(r"^/tkb (\d+) (\d+|no|undo)$")
UNDO = "undo"  # callback: take back the unused part of today's approval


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


def parse_callback(data: object) -> tuple[int, int | str | None] | None:
    """(request id, minutes | None for reject | UNDO), or None if the data is not ours."""
    m = _CALLBACK_RE.match(data) if isinstance(data, str) else None
    if not m:
        return None
    v = m.group(2)
    return int(m.group(1)), None if v == "no" else UNDO if v == UNDO else int(v)


def text(lang: str, key: str, **kw: object) -> str:
    return TEXTS.get(lang, TEXTS["en"])[key].format(**kw)
