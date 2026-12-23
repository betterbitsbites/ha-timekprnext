"""Dashboard cards for one kid, as Lovelace config dicts (no I/O).

`card(kid, eid, style, lang)` builds one whole card element: `style` is "builtin" (HA's own cards
only), "mushroom" (needs Mushroom from HACS) or "kid" (the kid's own card: HA's own cards, no
templates, so it works under ha-rbac); `lang` is "en" or "de". `eid(obj)` maps a
discovery object (e.g. "remaining_total") to the entity id HA uses for it, or None if HA does not
have it (Family Link entities exist only for mapped kids). Ids come from HA's entity registry, so
cards also work for entities HA named before tk-budget set `default_entity_id`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Callable

PARENT_STYLES = ("builtin", "mushroom")  # styles built from HA's own (or Mushroom's) cards and templates
STYLES = PARENT_STYLES + ("kid",)
# the add-on's own card custom:tk-budget-card (tk_budget/web/tk-budget-card.js): parents' and kid's
APP_STYLES = ("app", "app_kid")
DASHBOARD_STYLES = PARENT_STYLES + ("app",)  # what the settings page offers for the parents' dashboard
LANGS = ("en", "de")

EidFn = Callable[[str], "str | None"]

T = {
    "en": {
        "title": "Screen time {kid}", "nowhere": "not logged in", "where": "Logged in on",
        "day_unlock": "Day unlock", "waiting_unlock": "waiting for day unlock", "unlock_day": "Unlock day",
        "relock_day": "Withdraw day unlock", "relock_confirm": "Lock the day again? The kid has 2 minutes to save, then asks again.",
        "day_unlock_needed": "Day unlock needed", "free_min": "Free minutes", "applying": "applying …",
        "states": {"active": "active", "locked": "locked", "away": "away", "none": "logged in"},
        "min_pc": "min PC", "min_phone": "min phone", "min_play": "min play",
        "unlimited": "unlimited", "left_today": "min left today", "bound_by": "limited by",
        "left_on_pc": "left today on the PC", "no_pc_limit": "no PC limit on", "time_up": "Time is up",
        "week": "Week", "daily_limit": "Daily limit", "combined": "PC + phone", "play": "Play",
        "play_running": "Play running", "play_idle": "Play not running",
        "play_start": "Start play time", "play_stop": "Stop play time", "play_stop_confirm": "Stop play time? All games on all PCs are closed; unsaved progress is lost.",
        "play_session": "Started play time",
        "play_duration": "Duration",
        "today": "Today", "play_week": "Play week", "play_today": "Play today", "connect": "connect",
        "min_left": "min left", "kids": "Kids", "update_agents": "Update agents", "agent_update": "Agent update",
        "update_agents_ask": "Update tk-agent on every PC that is on to this add-on's version?", "agent": "Agent", "old_agent": "before 0.7.3",
        "settings": "Settings", "modes": {"on": "on", "off this week": "off this week", "off": "off"},
        "group_pc": "PC time", "group_play": "Playtime", "group_unlock": "Day unlock", "group_sessions": "Sessions",
        "exp_title": "Experimental · {kid}", "no_link": "No remote link right now",
        "packages": "Package management", "packages_duration": "Duration", "packages_status": "Package management",
        "message": "Message", "send_message": "Send message", "message_status": "Message",
        "window": "Active window", "take_shot": "Take screenshot", "shot_pc": "Screenshot of", "shot_status": "Screenshot",
        "weekly_limit": "Weekly limit", "min_week": "min / week", "min_day": "min / day",
        "weekly_play": "Weekly play", "daily_play": "Daily play", "time_up_action": "When time is up",
        "sessions": "Sessions", "open": "open", "end_inactive": "End inactive", "logout": "Log out everywhere",
        "confirm_end": "End {kid}'s locked sessions on all PCs?",
        "confirm_logout": "Log {kid} out on all PCs? Unsaved work is lost.",
        "min_per_week": "Minutes per week", "min_per_day": "Minutes per day",
        "min_per_day_combined": "Minutes per day (PC + phone)", "play_min_week": "Play minutes per week",
        "play_min_day": "Play minutes per day",
        "bonus": "Playtime reserve", "request": "Request", "learn_today": "Computer time today",
        "minutes": "Minutes", "hours": "Hours",
        "reason": "Reason", "book": "Top up", "deduct": "Deduct", "last_bookings": "Last bookings",
        "no_bookings": "no bookings yet", "kind": "Kind", "send": "Send", "withdraw": "Withdraw",
        "ask": "Ask your parents", "left_today_short": "Left today", "play_left": "Play left",
        "confirm_book": "Add these minutes to {kid}'s playtime reserve?",
        "confirm_deduct": "Deduct these minutes from {kid}'s playtime reserve?",
        "revoke": "Revoke today", "confirm_revoke": "Take back the unused part of {kid}'s approvals of today?",
        "kinds": {"credit": "topped up", "direct": "added", "deduct": "deducted", "redeem": "redeemed",
                  "revoke": "revoked",
                  "return": "returned", "rollover": "week rest"},
    },
    "de": {
        "title": "Bildschirmzeit {kid}", "nowhere": "nirgends angemeldet", "where": "Angemeldet an",
        "day_unlock": "Tagesfreigabe", "waiting_unlock": "wartet auf Tagesfreigabe",
        "unlock_day": "Tag freischalten", "relock_day": "Tagesfreigabe zurückziehen", "relock_confirm": "Tag wieder sperren? Das Kind hat 2 Minuten zum Speichern und muss dann neu fragen.", "day_unlock_needed": "Tagesfreigabe nötig", "free_min": "Freie Minuten", "applying": "wird übertragen …",
        "states": {"active": "aktiv", "locked": "gesperrt", "away": "weggeschaltet", "none": "angemeldet"},
        "min_pc": "min PC", "min_phone": "min Handy", "min_play": "min Spiel",
        "unlimited": "unbegrenzt", "left_today": "min heute noch", "bound_by": "begrenzt durch",
        "left_on_pc": "heute noch am PC", "no_pc_limit": "kein PC-Limit aktiv", "time_up": "Zeit aufgebraucht",
        "week": "Woche", "daily_limit": "Tageslimit", "combined": "PC + Handy", "play": "Playtime",
        "play_running": "Playtime läuft", "play_idle": "Playtime läuft nicht",
        "play_start": "Spielzeit starten", "play_stop": "Spielzeit stoppen", "play_stop_confirm": "Spielzeit stoppen? Alle Spiele auf allen PCs werden beendet, nicht gespeicherter Fortschritt geht verloren.",
        "play_session": "Gestartete Spielzeit",
        "play_duration": "Dauer",
        "today": "Heute", "play_week": "Playtime Woche", "play_today": "Playtime heute", "connect": "aufschalten",
        "min_left": "min übrig", "kids": "Kinder", "update_agents": "Agents aktualisieren", "agent_update": "Agent-Update",
        "update_agents_ask": "tk-agent auf allen eingeschalteten PCs auf die Version dieses Add-ons aktualisieren?",
        "agent": "Agent", "old_agent": "vor 0.7.3",
        "settings": "Einstellungen", "modes": {"on": "an", "off this week": "diese Woche aus", "off": "aus"},
        "group_pc": "PC-Zeit", "group_play": "Playtime", "group_unlock": "Tagesfreigabe", "group_sessions": "Sitzungen",
        "exp_title": "Experimentell · {kid}", "no_link": "Gerade kein Aufschalt-Link",
        "packages": "Paketverwaltung", "packages_duration": "Dauer", "packages_status": "Paketverwaltung",
        "message": "Nachricht", "send_message": "Nachricht senden", "message_status": "Nachricht",
        "window": "Aktives Fenster", "take_shot": "Bildschirmfoto machen", "shot_pc": "Bildschirmfoto von", "shot_status": "Bildschirmfoto",
        "weekly_limit": "Wochenlimit", "min_week": "min / Woche", "min_day": "min / Tag",
        "weekly_play": "Playtime Woche", "daily_play": "Playtime Tag", "time_up_action": "Bei Zeitende",
        "sessions": "Sitzungen", "open": "offen", "end_inactive": "Inaktive beenden",
        "logout": "Überall abmelden",
        "confirm_end": "Gesperrte Sitzungen von {kid} auf allen PCs beenden?",
        "confirm_logout": "{kid} auf allen PCs abmelden? Ungespeicherte Arbeit geht verloren.",
        "min_per_week": "Minuten pro Woche", "min_per_day": "Minuten pro Tag",
        "min_per_day_combined": "Minuten pro Tag (PC + Handy)", "play_min_week": "Playtime-Minuten pro Woche",
        "play_min_day": "Playtime-Minuten pro Tag",
        "bonus": "Playtime-Reserve", "request": "Anfrage", "learn_today": "Computerzeit heute",
        "minutes": "Minuten", "hours": "Stunden",
        "reason": "Begründung", "book": "Aufstocken", "deduct": "Abziehen", "last_bookings": "Letzte Buchungen",
        "no_bookings": "noch keine Buchungen", "kind": "Art", "send": "Senden", "withdraw": "Zurückziehen",
        "ask": "Eltern fragen", "left_today_short": "Heute übrig", "play_left": "Playtime übrig",
        "confirm_book": "Diese Minuten zur Playtime-Reserve von {kid} hinzufügen?",
        "confirm_deduct": "Diese Minuten von der Playtime-Reserve von {kid} abziehen?",
        "revoke": "Heute zurücknehmen",
        "confirm_revoke": "Unverbrauchten Teil der heutigen Freigaben von {kid} zurücknehmen?",
        "kinds": {"credit": "aufgestockt", "direct": "hinzugefügt", "revoke": "zurückgenommen", "deduct": "abgezogen", "redeem": "eingelöst",
                  "return": "zurück", "rollover": "Wochenrest"},
    },
}

UNKNOWN = "['unknown', 'unavailable']"


def default_ids(kid: str, phone: bool = False) -> dict[str, str]:
    """obj -> the entity id tk-budget asks HA for (`default_entity_id`), from the discovery payloads."""
    from . import discovery
    payloads = (discovery.entities(kid) + discovery.session_entities(kid) + discovery.screenshot_entities(kid, [])
                + [discovery.dashboard_entity(kid), discovery.agents_entity(kid), discovery.window_entity(kid)]
                + discovery.message_entities(kid) + discovery.package_entities(kid)
                + (discovery.combined_entities(kid) if phone else []))
    prefix = f"tk_{kid}_"
    return {p["unique_id"].removeprefix(prefix): p["default_entity_id"] for _, p in payloads}


def ids_from_registry(kid: str, registry: list[dict]) -> dict[str, str]:
    """obj -> entity id from HA's entity registry (`config/entity_registry/list`), by unique id."""
    prefix = f"tk_{kid}_"
    from . import discovery
    known = default_ids(kid, phone=True)  # also keeps kid "a" from taking kid "a_b"'s entities
    out = {}
    for e in registry:
        uid = str(e.get("unique_id") or "")
        obj = uid.removeprefix(prefix)
        ours = obj in known or obj.startswith(discovery.PLAY_GROUP_PREFIX)  # play groups: named by the parents
        if e.get("platform") == "mqtt" and uid.startswith(prefix) and ours and not e.get("disabled_by"):
            out[obj] = e["entity_id"]
    return out


def play_group_ids(ids: Mapping[str, str]) -> list[str]:
    """The kid's play group switches ("Play: <group>") among ids_from_registry's, in name order."""
    from . import discovery
    return [e for o, e in sorted(ids.items()) if o.startswith(discovery.PLAY_GROUP_PREFIX)]


def card(kid: str, eid: EidFn, style: str = "builtin", lang: str = "en",
         play_groups: list[str] | None = None) -> dict:
    """`play_groups`: entity ids of the kid's play group switches, used by the style "app" only."""
    if style not in STYLES + APP_STYLES:
        raise ValueError(f"unknown card style {style!r}")
    if lang not in LANGS:
        raise ValueError(f"unknown card language {lang!r}")
    build = {"builtin": _builtin, "mushroom": _mushroom, "kid": _kid, "app": _app, "app_kid": _app_kid}[style]
    c = build(kid, _Ids(eid), {**T[lang], "lang": lang})
    if style == "app" and play_groups:
        c["play_groups"] = list(play_groups)
    return c


def experimental_card(kid: str, eid: EidFn, style: str, lang: str, features: Mapping[str, bool]) -> dict | None:
    """The parents' card for the add-on option section "experimental": only the switched-on parts;
    None if nothing is on (or nothing it needs exists in HA). Never part of the kid's dashboards."""
    if style == "app":
        style = "builtin"  # the remote, screenshot and package parts have no app form: HA's own cards
    if style not in PARENT_STYLES:
        raise ValueError(f"unknown card style {style!r}")
    if lang not in LANGS:
        raise ValueError(f"unknown card language {lang!r}")
    e, t = _Ids(eid), {**T[lang], "lang": lang}
    title = t["exp_title"].format(kid=kid)
    parts: list = []
    if features.get("remote_connect") and e.has("presence"):
        presence = e("presence")
        parts.append({"type": "markdown",
                      "content": (f"{{% set w = state_attr('{presence}', 'where') or [] %}}\n"
                                  f"{{% for p in w if p.link %}}[🖥️ {{{{ p.host }}}} {t['connect']}]({{{{ p.link }}}})"
                                  "{% if not loop.last %} · {% endif %}{% else %}"
                                  f"{t['no_link']}{{% endfor %}}")})
    if features.get("end_sessions") and e.has("end_inactive_sessions") and e.has("logout"):
        end, out = e("end_inactive_sessions"), e("logout")
        if style == "builtin":
            parts.append({"type": "entities", "show_header_toggle": False, "entities": [
                {"type": "buttons", "entities": [
                    {"entity": end, "name": t["end_inactive"], "icon": "mdi:account-lock",
                     "tap_action": _press(end, t["confirm_end"].format(kid=kid))},
                    {"entity": out, "name": t["logout"], "icon": "mdi:logout",
                     "tap_action": _press(out, t["confirm_logout"].format(kid=kid))}]}]})
        else:
            parts.append({"type": "grid", "columns": 2, "square": False, "cards": [
                {"type": "custom:mushroom-entity-card", "entity": end, "name": t["end_inactive"],
                 "icon": "mdi:account-lock", "secondary_info": "none", "fill_container": True,
                 "tap_action": _press(end, t["confirm_end"].format(kid=kid))},
                {"type": "custom:mushroom-entity-card", "entity": out, "name": t["logout"],
                 "icon": "mdi:logout", "icon_color": "red", "secondary_info": "none", "fill_container": True,
                 "tap_action": _press(out, t["confirm_logout"].format(kid=kid))}]})
    if features.get("window_title") and e.has("active_window"):
        win = e("active_window")
        if style == "builtin":
            parts.append({"type": "entities", "show_header_toggle": False, "entities": [
                {"entity": win, "name": t["window"], "secondary_info": "last-changed"}]})
        else:
            parts.append({"type": "custom:mushroom-entity-card", "entity": win, "name": t["window"],
                          "icon": "mdi:application-outline", "secondary_info": "state"})
    pkg_objs = ("packages", "packages_duration", "packages_status")
    if features.get("package_manager") and all(e.has(o) for o in pkg_objs):
        sw, dur, status = (e(o) for o in pkg_objs)
        if style == "builtin":
            parts.append({"type": "entities", "show_header_toggle": False, "entities": [
                {"entity": sw, "name": t["packages"]}, {"entity": dur, "name": t["packages_duration"]},
                {"entity": status, "name": t["packages_status"]}]})
        else:
            parts.append({"type": "grid", "columns": 2, "square": False, "cards": [
                {**_switch(sw, t["packages"], "mdi:package-variant", t), "fill_container": True},
                {"type": "custom:mushroom-select-card", "entity": dur, "name": t["packages_duration"],
                 "fill_container": True}]})
            parts.append({"type": "custom:mushroom-entity-card", "entity": status, "name": t["packages_status"],
                          "icon": "mdi:package-variant-closed", "secondary_info": "state"})
    msg_objs = ("message", "send_message", "message_status")
    if features.get("messages") and all(e.has(o) for o in msg_objs):
        text, btn, status = (e(o) for o in msg_objs)
        send = {"entity": btn, "name": t["send_message"], "icon": "mdi:message-arrow-right", "tap_action": _press(btn)}
        if style == "builtin":
            parts.append({"type": "entities", "show_header_toggle": False, "entities": [
                {"entity": text, "name": t["message"]}, {"entity": status, "name": t["message_status"]},
                {"type": "buttons", "entities": [send]}]})
        else:
            parts.append({"type": "entities", "show_header_toggle": False, "entities": [
                {"entity": text, "name": t["message"]}]})  # Mushroom has no text card
            parts.append({"type": "grid", "columns": 2, "square": False, "cards": [
                {"type": "custom:mushroom-entity-card", **send, "secondary_info": "none", "fill_container": True},
                {"type": "custom:mushroom-entity-card", "entity": status, "name": t["message_status"],
                 "icon": "mdi:message-badge-outline", "secondary_info": "state", "fill_container": True}]})
    shot_objs = ("screenshot_host", "screenshot", "screenshot_image", "screenshot_status")
    if features.get("screenshot") and all(e.has(o) for o in shot_objs):
        host, btn, img, status = (e(o) for o in shot_objs)
        take = {"entity": btn, "name": t["take_shot"], "icon": "mdi:camera", "tap_action": _press(btn)}
        if style == "builtin":
            parts.append({"type": "entities", "show_header_toggle": False, "entities": [
                {"entity": host, "name": t["shot_pc"]}, {"entity": status, "name": t["shot_status"]},
                {"type": "buttons", "entities": [take]}]})
        else:
            parts.append({"type": "grid", "columns": 2, "square": False, "cards": [
                {"type": "custom:mushroom-select-card", "entity": host, "name": t["shot_pc"], "fill_container": True},
                {"type": "custom:mushroom-entity-card", **take, "secondary_info": "none", "fill_container": True}]})
            parts.append({"type": "custom:mushroom-entity-card", "entity": status, "name": t["shot_status"],
                          "icon": "mdi:camera-outline", "secondary_info": "state"})
        # no name or state on the picture: the status line above says which PC and when
        # a tap opens it full size in HA's dialog (pinch to zoom on a phone)
        parts.append({"type": "picture-entity", "entity": img, "show_name": False, "show_state": False,
                      "tap_action": {"action": "more-info"}})
    if not parts:
        return None
    head = ({"type": "heading", "heading": title, "icon": "mdi:flask-outline"} if style == "builtin"
            else {"type": "custom:mushroom-title-card", "title": title})
    return {"type": "vertical-stack", "cards": [head, *parts]}


class _Ids:
    def __init__(self, eid: EidFn) -> None:
        self._eid = eid

    def __call__(self, obj: str) -> str:
        e = self._eid(obj)
        if not e:
            raise KeyError(obj)
        return e

    def has(self, obj: str) -> bool:
        return bool(self._eid(obj))


# --- shared pieces -------------------------------------------------------------------------------

def _press(entity: str, confirm: str | None = None) -> dict:
    a: dict = {"action": "perform-action", "perform_action": "button.press", "target": {"entity_id": entity}}
    if confirm:
        a["confirmation"] = {"text": confirm}
    return a


def _playing_badge(e: "_Ids", t: dict) -> dict:
    """"Play running: Steam" in the heading, only while a play group counts."""
    return {"type": "entity", "entity": e("playing"), "icon": "mdi:gamepad-square", "color": "orange",
            "name": t["play_running"], "show_name": True, "show_state": True,
            "visibility": [_state(e("playing"), "none", "state_not")]}


def _play_now(e: "_Ids", t: dict, mushroom: bool = False) -> list:
    """Start/Stop play time, its duration and status (spec 2026-12-23-play-session-design.md); no templates,
    so the kid's card can use it too."""
    if not e.has("play_start"):  # advanced feature play time is off
        return []

    def ask(obj: str) -> str | None:  # Stop ends every game of the kid: ask first
        return t["play_stop_confirm"] if obj == "play_stop" else None

    if mushroom:
        buttons = [{"type": "custom:mushroom-entity-card", "entity": e(obj), "name": t[obj], "icon": icon,
                    "icon_color": color, "secondary_info": "none", "fill_container": True, "tap_action": _press(e(obj), ask(obj))}
                   for obj, icon, color in (("play_start", "mdi:play-circle", "green"),
                                            ("play_stop", "mdi:stop-circle", "red"))]
    else:
        buttons = [{"type": "button", "name": t[obj], "icon": icon, "icon_height": "28px",
                    "tap_action": _press(e(obj), ask(obj))}
                   for obj, icon in (("play_start", "mdi:play-circle"), ("play_stop", "mdi:stop-circle"))]
    return [{"type": "grid", "columns": 2, "square": False, "cards": buttons},
            {"type": "tile", "entity": e("play_session"), "name": t["play_session"], "icon": "mdi:gamepad-round"},
            {"type": "entities", "show_header_toggle": False, "entities": [
                {"entity": e("play_duration"), "name": t["play_duration"], "icon": "mdi:timer-play-outline"}]}]


def _state(entity: str, state: str, key: str = "state") -> dict:
    return {"condition": "state", "entity": entity, key: state}


def _tiles(e: _Ids, t: dict) -> dict:
    """Bars for the limits that are on (weekly ones also hidden while paused for this week)."""
    rows = [("week_left_pct", t["week"], "mdi:calendar-week", _state(e("week_mode"), "on")),
            ("today_left_pct", t["today"], "mdi:timer-sand", _state(e("daily_limit_active"), "on"))]
    if e.has("combined_left_pct"):
        rows.append(("combined_left_pct", t["combined"], "mdi:cellphone-link",
                     _state(e("combined_limit_active"), "on")))
    if e.has("play_week_left_pct"):  # advanced feature play time
        rows += [("play_week_left_pct", t["play_week"], "mdi:gamepad-variant", _state(e("play_week_mode"), "on")),
                 ("play_today_left_pct", t["play_today"], "mdi:gamepad-variant-outline",
                  _state(e("daily_play_active"), "on"))]
    # the tile shows the attribute remaining_min without a unit: the name says what the number is
    return {"type": "grid", "columns": 2, "square": False, "cards": [
        {"type": "conditional", "conditions": [cond],
         "card": {"type": "tile", "entity": e(obj), "name": f"{name} · {t['min_left']}", "icon": icon,
                  "state_content": "remaining_text", "features": [{"type": "bar-gauge", "min": 0, "max": 100}]}}
        for obj, name, icon, cond in rows]}


def _bookings_md(e: _Ids, t: dict) -> dict:
    """Last 5 bonus bookings (parents' cards only: uses templates)."""
    kinds = "{" + ", ".join(f"'{k}': '{v}'" for k, v in t["kinds"].items()) + "}"
    return {"type": "markdown", "title": t["last_bookings"], "content": (
        f"{{% set b = state_attr('{e('bonus')}', 'bookings') or [] %}}\n"
        f"{{% set k = {kinds} %}}\n"
        "{% for x in b[:5] %}\n"
        "{{ x.ts[:16] | replace('T', ' ') }} · **{{ '+' if x.delta_min > 0 else '−' }}{{ x.delta_min | abs }}** · "
        "{{ k.get(x.kind, x.kind) }}{% if x.reason %} · {{ x.reason }}{% endif %} · {{ x.by }}\n"
        f"{{% else %}}{t['no_bookings']}{{% endfor %}}")}


def _where_states(t: dict) -> str:
    return "{" + ", ".join(f"'{k}': '{v}'" for k, v in t["states"].items()) + "}"


# --- built-in -----------------------------------------------------------------------------------

def _builtin(kid: str, e: _Ids, t: dict) -> dict:
    rest, has_play = e("remaining_total"), e.has("remaining_play")
    md = (f"{{% set rest = states('{rest}') %}}\n"
          f"{{% set by = states('{e('limited_by')}') %}}\n"
          f"{{% if rest in {UNKNOWN} %}}\n"
          f"# {t['unlimited']}\n"
          f"{t['no_pc_limit']}\n"
          "{% else %}\n"
          "# {{ rest }} min\n"
          f"{t['left_on_pc']}{{% if by not in {UNKNOWN} and by != '{t['unlimited']}' %}}"
          f" · {t['bound_by']} **{{{{ by }}}}**{{% endif %}}\n"
          "{% if rest | int(0) == 0 %}\n"
          f"<ha-alert alert-type=\"warning\">{t['time_up']}</ha-alert>\n"
          "{% endif %}\n"
          "{% endif %}\n"
          "\n"
          + (f"{{% set play = states('{e('remaining_play')}') %}}\n"
             + (f"{{% set pg = states('{e('playing')}') %}}\n"
                f"{{% if pg not in {UNKNOWN} and pg != 'none' %}}🎮 **{t['play_running']}** ({{{{ pg }}}})"
                f"{{% else %}}⏸️ {t['play_idle']}{{% endif %}} · " if e.has("playing") else f"🎮 {t['play']}: ")
             + f"**{{{{ '{t['unlimited']}' if play in {UNKNOWN} else play ~ ' min' }}}}**\n"
             "\n" if has_play else "")
          + f"{{% set w = state_attr('{e('presence')}', 'where') or [] %}}\n"
          f"{{% set de = {_where_states(t)} %}}\n"
          f"{{% if w | count == 0 %}}💤 {t['nowhere']}{{% endif %}}\n"
          "{% for p in w %}\n"
          "🖥️ **{{ p.host }}** {{ de.get(p.state, p.state) }}{% if p.playing %} · 🎮 {{ p.playing }}{% endif %}"
          + (f" · {t['agent']} {{{{ state_attr('{e('agents')}', p.host) or '{t['old_agent']}' }}}}"
             if e.has("agents") else "")
          + "\n{% endfor %}")
    buttons = [("adjust_plus_15", "PC +15", "mdi:plus-circle-outline"),
               ("adjust_minus_15", "PC −15", "mdi:minus-circle-outline")]
    if has_play:
        buttons += [("play_plus_15", f"{t['play']} +15", "mdi:gamepad-variant"),
                    ("play_minus_15", f"{t['play']} −15", "mdi:gamepad-variant-outline")]
    settings: list = [_section(t["group_pc"]),
                      {"entity": e("week_mode"), "name": t["weekly_limit"]},
                      _row_if(e("week_mode"), "off", e("weekly_total_budget"), t["min_per_week"], negate=True),
                      {"entity": e("daily_limit_active"), "name": t["daily_limit"]},
                      _row_if(e("daily_limit_active"), "on", e("daily_total_limit"), t["min_per_day"])]
    if e.has("combined_limit_active"):
        settings += [{"entity": e("combined_limit_active"), "name": t["combined"]},
                     _row_if(e("combined_limit_active"), "on", e("daily_combined_limit"),
                             t["min_per_day_combined"])]
    if has_play:
        settings += [_section(t["group_play"]),
                     {"entity": e("play_week_mode"), "name": t["weekly_play"]},
                     _row_if(e("play_week_mode"), "off", e("weekly_play_budget"), t["play_min_week"], negate=True),
                     {"entity": e("daily_play_active"), "name": t["daily_play"]},
                     _row_if(e("daily_play_active"), "on", e("daily_play_limit"), t["play_min_day"])]
    if e.has("unlock_day"):
        settings += [_section(t["group_unlock"]),
                 {"entity": e("day_unlock"), "name": t["day_unlock_needed"]},
                 _row_if(e("day_unlock"), "on", e("day_unlock_free_min"), t["free_min"]),
                 {"type": "conditional", "conditions": [_state(e("day_locked"), "on")],
                  "row": {"type": "button", "entity": e("unlock_day"), "name": t["unlock_day"],
                          "icon": "mdi:lock-open-variant", "action_name": t["unlock_day"],
                          "tap_action": _press(e("unlock_day"))}},
                 {"type": "conditional", "conditions": [_state(e("day_unlock"), "on"), _state(e("day_locked"), "off")],
                  "row": {"type": "button", "entity": e("relock_day"), "name": t["relock_day"],
                          "icon": "mdi:lock-clock", "action_name": t["relock_day"],
                          "tap_action": _press(e("relock_day"), t["relock_confirm"])}}]
    settings += [_section(t["time_up_action"]), {"entity": e("time_up_action"), "name": t["time_up_action"]}]
    badges: list = [{"type": "entity", "entity": e("applying"), "icon": "mdi:timer-sand", "color": "amber",
                     "visibility": [_state(e("applying"), "on")]}]
    if e.has("playing"):
        badges.append(_playing_badge(e, t))
    bonus = [] if not e.has("bonus") else [
        {"type": "entities", "title": t["bonus"], "show_header_toggle": False, "entities": [
            {"entity": e("bonus"), "name": t["bonus"]},
            _row_if(e("request"), _no_request(t), e("request"), t["request"], negate=True),
            {"entity": e("direct_minutes"), "name": t["minutes"]},
            {"entity": e("direct_reason"), "name": t["reason"]},
            {"type": "buttons", "entities": [
                {"entity": e("bonus_book"), "name": t["book"], "icon": "mdi:plus-box",
                 "tap_action": _press(e("bonus_book"), t["confirm_book"].format(kid=kid))},
                {"entity": e("bonus_deduct"), "name": t["deduct"], "icon": "mdi:minus-box",
                 "tap_action": _press(e("bonus_deduct"), t["confirm_deduct"].format(kid=kid))},
                {"entity": e("bonus_revoke"), "name": t["revoke"], "icon": "mdi:undo-variant",
                 "tap_action": _press(e("bonus_revoke"), t["confirm_revoke"].format(kid=kid))}]}]},
        _bookings_md(e, t)]
    return {"type": "vertical-stack", "cards": [
        {"type": "heading", "heading": t["title"].format(kid=kid), "icon": "mdi:monitor-account", "badges": badges},
        {"type": "markdown", "content": md},
        _tiles(e, t),
        # two per row: four in a row are too narrow for their names on a phone
        {"type": "grid", "columns": 2, "square": False, "cards": [
            {"type": "button", "name": name, "icon": icon, "icon_height": "28px", "tap_action": _press(e(obj))}
            for obj, name, icon in buttons]},
        *_play_now(e, t),
        {"type": "entities", "title": t["settings"], "state_color": True, "show_header_toggle": False,
         "entities": settings},
        *bonus]}


def _no_request(t: dict) -> str:
    """The state of the sensor "Request" while there is none (tk-budget's text in the card language)."""
    from . import bonus
    return bonus.text(t["lang"], "none")


def _section(label: str) -> dict:
    return {"type": "section", "label": label}


def _row_if(cond_entity: str, state: str, entity: str, name: str, negate: bool = False) -> dict:
    return {"type": "conditional",
            "conditions": [_state(cond_entity, state, "state_not" if negate else "state")],
            "row": {"entity": entity, "name": name}}


# --- Mushroom -----------------------------------------------------------------------------------

def _mushroom(kid: str, e: _Ids, t: dict) -> dict:
    rest, has_play = e("remaining_total"), e.has("remaining_play")
    chips: list = [
        {"type": "conditional", "conditions": [{"entity": e("applying"), "state": "on"}],
         "chip": {"type": "template", "icon": "mdi:timer-sand", "icon_color": "amber", "content": t["applying"]}}]
    if has_play:
        chips.append({"type": "conditional", "conditions": [{"entity": e("playing"), "state_not": "none"}],
                      "chip": {"type": "template", "icon": "mdi:gamepad-square", "icon_color": "orange",
                               "content": f"{t['play_running']}: {{{{ states('{e('playing')}') }}}}"}})
    chips.append({"type": "template", "icon": "mdi:monitor",
                  "content": f"{{{{ states('{e('total_today')}') }}}} {t['min_pc']}"})
    if e.has("phone_today"):
        chips.append({"type": "template", "icon": "mdi:cellphone",
                      "content": f"{{{{ states('{e('phone_today')}') }}}} {t['min_phone']}"})
    if has_play:
        chips.append({"type": "template", "icon": "mdi:gamepad-variant",
                      "content": f"{{{{ states('{e('play_today')}') }}}} {t['min_play']}"})
    if e.has("agents"):  # the tk-agent version on each of the kid's PCs
        chips.append({"type": "template", "icon": "mdi:tag-outline",
                      "content": f"{t['agent']} {{{{ states('{e('agents')}') }}}}"})
    status = {
        "type": "custom:mushroom-template-card",
        # ready-made texts from tk-budget (tk_budget.status)
        "primary": (f"{{% set s = states('{e('status')}') %}}\n"
                    f"{{{{ '{t['unlimited']}' if s in {UNKNOWN} else s }}}}"),
        "secondary": f"{{{{ state_attr('{e('status')}', 'status_detail') or '' }}}}",
        "icon": (f"{{% set rest = states('{rest}') %}}\n"
                 f"{{{{ 'mdi:timer-off-outline' if rest not in {UNKNOWN} and rest | int(0) == 0 "
                 "else 'mdi:timer-sand' }}"),
        "icon_color": (f"{{% set rest = states('{rest}') %}}\n"
                       f"{{% if rest in {UNKNOWN} %}}grey{{% elif rest | int(0) == 0 %}}red"
                       "{% elif rest | int(0) < 15 %}amber{% else %}green{% endif %}"),
        "multiline_secondary": True,
        "tap_action": {"action": "more-info", "entity": rest}}
    play_chips = [("adjust_plus_15", "mdi:plus", "PC +15"), ("adjust_minus_15", "mdi:minus", "PC −15")]
    if has_play:
        play_chips += [("play_plus_15", "mdi:gamepad-variant", "+15"),
                       ("play_minus_15", "mdi:gamepad-variant-outline", "−15")]
    # settings in groups; every card fills its grid cell, so a switch is as tall as its number
    pc: list = [_mode(e("week_mode"), t["weekly_limit"], "mdi:calendar-week", t),
                _number(e("weekly_total_budget"), t["min_week"], "mdi:calendar-clock"),
                _switch(e("daily_limit_active"), t["daily_limit"], "mdi:timer-lock-outline", t),
                _number(e("daily_total_limit"), t["min_day"], "mdi:clock-outline")]
    if e.has("combined_limit_active"):
        pc += [_switch(e("combined_limit_active"), t["combined"], "mdi:timer-lock-outline", t),
               _number(e("daily_combined_limit"), t["min_day"], "mdi:clock-outline")]
    play = [] if not has_play else [_mode(e("play_week_mode"), t["weekly_play"], "mdi:gamepad-variant", t),
            _number(e("weekly_play_budget"), t["min_week"], "mdi:calendar-clock"),
            _switch(e("daily_play_active"), t["daily_play"], "mdi:gamepad-variant-outline", t),
            _number(e("daily_play_limit"), t["min_day"], "mdi:clock-outline")]
    unlock = [] if not e.has("unlock_day") else [_switch(e("day_unlock"), t["day_unlock_needed"], "mdi:lock-clock", t),
              _number(e("day_unlock_free_min"), t["free_min"], "mdi:timer-outline"),
              {"type": "custom:mushroom-entity-card", "entity": e("unlock_day"), "name": t["unlock_day"],
               "icon": "mdi:lock-open-variant", "icon_color": "green", "secondary_info": "none",
               "tap_action": _press(e("unlock_day")), "visibility": [_state(e("day_locked"), "on")]},
              {"type": "custom:mushroom-entity-card", "entity": e("relock_day"), "name": t["relock_day"],
               "icon": "mdi:lock-clock", "icon_color": "orange", "secondary_info": "none",
               "tap_action": _press(e("relock_day"), t["relock_confirm"]),
               "visibility": [_state(e("day_unlock"), "on"), _state(e("day_locked"), "off")]}]
    sessions = [
        {"type": "custom:mushroom-select-card", "entity": e("time_up_action"), "name": t["time_up_action"],
         "icon": "mdi:power"},
        {"type": "custom:mushroom-template-card", "primary": t["sessions"],
         "secondary": f"{{{{ states('{e('sessions')}') }}}} {t['open']}", "icon": "mdi:account-multiple",
         "icon_color": f"{{{{ 'blue' if states('{e('sessions')}') | int(0) > 0 else 'grey' }}}}"}]
    settings: list = []
    for title, group in ((t["group_pc"], pc), (t["group_play"], play), (t["group_unlock"], unlock),
                         (t["group_sessions"], sessions)):
        if not group:  # an advanced feature that is off
            continue
        settings += [{"type": "custom:mushroom-title-card", "subtitle": title},
                     {"type": "grid", "columns": 2, "square": False,
                      "cards": [{**c, "fill_container": True} for c in group]}]
    w_list = (f"{{% set w = states('{e('presence_text')}') %}}\n"
              f"{{{{ '{t['nowhere']}' if w in {UNKNOWN} else w }}}}")
    return {"type": "vertical-stack", "cards": [
        {"type": "custom:mushroom-title-card", "title": t["title"].format(kid=kid), "subtitle": w_list},
        {"type": "custom:mushroom-chips-card", "alignment": "start", "chips": chips},
        status,
        _tiles(e, t),
        {"type": "custom:mushroom-chips-card", "alignment": "center", "chips": [
            {"type": "template", "icon": icon, "content": content, "tap_action": _press(e(obj))}
            for obj, icon, content in play_chips]},
        *_play_now(e, t, mushroom=True),
        *settings,
        *_mushroom_bonus(kid, e, t)]}


def _mushroom_bonus(kid: str, e: _Ids, t: dict) -> list:
    if not e.has("bonus"):  # advanced feature bonus is off
        return []
    return [
        {"type": "custom:mushroom-title-card", "subtitle": t["bonus"]},
        {"type": "grid", "columns": 2, "square": False, "cards": [
            {"type": "custom:mushroom-entity-card", "entity": e("bonus"), "name": t["bonus"],
             "icon_color": "green"},
            {"type": "custom:mushroom-entity-card", "entity": e("request"), "name": t["request"],
             "visibility": [_state(e("request"), _no_request(t), "state_not")]},
            _number(e("direct_minutes"), t["minutes"], "mdi:piggy-bank-outline"),
            {"type": "custom:mushroom-entity-card", "entity": e("direct_reason"), "name": t["reason"]},
            {"type": "custom:mushroom-entity-card", "entity": e("bonus_book"), "name": t["book"],
             "icon": "mdi:plus-box", "icon_color": "green", "secondary_info": "none",
             "tap_action": _press(e("bonus_book"), t["confirm_book"].format(kid=kid))},
            {"type": "custom:mushroom-entity-card", "entity": e("bonus_deduct"), "name": t["deduct"],
             "icon": "mdi:minus-box", "icon_color": "red", "secondary_info": "none",
             "tap_action": _press(e("bonus_deduct"), t["confirm_deduct"].format(kid=kid))},
            {"type": "custom:mushroom-entity-card", "entity": e("bonus_revoke"), "name": t["revoke"],
             "icon": "mdi:undo-variant", "icon_color": "amber", "secondary_info": "none",
             "tap_action": _press(e("bonus_revoke"), t["confirm_revoke"].format(kid=kid))}]},
        _bookings_md(e, t)]


# --- app (the add-on's own card, tk_budget/web/tk-budget-card.js) -------------------------------

# what the kid's app card reads or uses: no parent controls
_APP_KID_OBJECTS = ("remaining_total", "total_today", "status", "limited_by", "presence", "presence_text", "agents",
                    "applying", "day_locked", "week_left_pct", "today_left_pct", "combined_left_pct",
                    "play_week_left_pct", "play_today_left_pct", "remaining_play", "play_today", "playing", "bonus",
                    "learn_today", "request", "request_kind", "request_minutes", "request_reason", "request_send",
                    "request_withdraw", "play_start", "play_stop", "play_duration", "play_session")


def _app_config(kid: str, e: _Ids, t: dict, mode: str, objects) -> dict:
    from . import discovery
    return {"type": "custom:tk-budget-card", "kid": kid, "mode": mode, "lang": t["lang"],
            "request_none": _no_request(t),
            # the options of the select "Request kind" (any language) and what they ask for
            "request_kinds": {label: kind for labels in discovery.REQUEST_KIND_LABELS.values()
                              for kind, label in labels.items()},
            "entities": {o: e(o) for o in objects if e.has(o)}}


def _app(kid: str, e: _Ids, t: dict) -> dict:
    e("remaining_total")  # KeyError while the kid's entities are not in HA yet, as for the other styles
    return _app_config(kid, e, t, "parent", list(default_ids(kid, phone=True)) + ["request_approve", "request_deny"])


def _app_kid(kid: str, e: _Ids, t: dict) -> dict:
    e("remaining_total")
    return _app_config(kid, e, t, "kid", _APP_KID_OBJECTS)


# --- kid ----------------------------------------------------------------------------------------

def _kid(kid: str, e: _Ids, t: dict) -> dict:
    """The kid's own card: no templates and only `state` conditions (ha-rbac refuses the rest);
    the only controls are discovery.KID_CONTROLS."""
    from . import discovery
    unlock = discovery.REQUEST_KIND_LABELS[t["lang"]]["unlock"]
    # PC time left is in the status line below; a tile would say it a second time
    tiles = [("remaining_play", t["play_left"], "mdi:gamepad-variant", True),
             ("bonus", t["bonus"], "mdi:piggy-bank", False),
             ("learn_today", t["learn_today"], "mdi:monitor", False)]
    grid = []
    for obj, name, icon, limit in tiles:
        if not e.has(obj):  # an advanced feature that is off
            continue
        tile: dict = {"type": "tile", "entity": e(obj), "name": name, "icon": icon}
        if limit:  # no limit on (state unknown): the same slot says so instead of "Unknown"
            tile["visibility"] = [_state(e(obj), "unknown", "state_not")]
            grid.append(tile)
            tile = {"type": "tile", "entity": e(obj), "name": f"{name} · {t['unlimited']}",
                    "icon": icon, "hide_state": True, "visibility": [_state(e(obj), "unknown")]}
        grid.append(tile)
    presence = e("presence")
    # no used-today numbers here: unlabelled next to "min left" they read like a second, other rest
    badges0 = {"type": "entity", "entity": e("applying"), "icon": "mdi:timer-sand", "color": "amber",
               "visibility": [_state(e("applying"), "on")]}
    badges = [badges0,
              _playing_badge(e, t)] if e.has("playing") else [badges0]
    ask = [] if not e.has("request_kind") else [
        {"type": "tile", "entity": e("request"), "name": t["request"], "icon": "mdi:hand-wave",
         "visibility": [_state(e("request"), _no_request(t), "state_not")]},
        {"type": "entities", "title": t["ask"], "show_header_toggle": False, "entities": [
            {"entity": e("request_kind"), "name": t["kind"]},
            # unlocking the day needs neither hours nor a reason: hide both while it is picked
            *([_row_if(e("request_kind"), unlock, e("request_minutes"), t["hours"], negate=True),
               _row_if(e("request_kind"), unlock, e("request_reason"), t["reason"], negate=True)]
              if e.has("request_minutes") else []),
            {"type": "button", "entity": e("request_send"), "name": t["send"], "icon": "mdi:send",
             "action_name": t["send"], "tap_action": _press(e("request_send"))},
            {"type": "conditional", "conditions": [_state(e("request"), _no_request(t), "state_not")],
             "row": {"type": "button", "entity": e("request_withdraw"), "name": t["withdraw"], "icon": "mdi:undo",
                     "action_name": t["withdraw"], "tap_action": _press(e("request_withdraw"))}}]}]
    return {"type": "vertical-stack", "cards": [
        {"type": "heading", "heading": t["title"].format(kid=kid), "icon": "mdi:monitor-account",
         "badges": badges},
        {"type": "heading", "heading": t["nowhere"], "heading_style": "subtitle",
         "visibility": [_state(presence, "not logged in")]},
        {"type": "tile", "entity": e("presence_text"), "name": t["where"], "icon": "mdi:monitor-account",
         "visibility": [_state(presence, "not logged in", "state_not")]},
        # status line from tk-budget's ready-made texts (no templates): "96 min left today · limited by …"
        {"type": "tile", "entity": e("status"), "name": t["today"], "icon": "mdi:timer-sand",
         "state_content": ["state", "status_bound", "status_play"],
         "visibility": [_state(e("limited_by"), t["unlimited"], "state_not")]},
        {"type": "tile", "entity": e("status"), "name": t["today"], "icon": "mdi:timer-sand",
         "state_content": ["state", "status_play"], "visibility": [_state(e("limited_by"), t["unlimited"])]},
        *([{"type": "grid", "columns": 2, "square": False, "cards": grid}] if grid else []),
        *_play_now(e, t),
        _tiles(e, t),
        *ask]}


def _mode(entity: str, name: str, icon: str, t: dict) -> dict:
    labels = "{" + ", ".join(f"'{k}': '{v}'" for k, v in t["modes"].items()) + "}"
    return {"type": "custom:mushroom-template-card", "entity": entity, "primary": name,
            "secondary": f"{{{{ {labels}.get(states('{entity}'), states('{entity}')) }}}}",
            "icon": icon,
            "icon_color": f"{{{{ 'amber' if is_state('{entity}', 'on') else 'grey' }}}}",
            "tap_action": {"action": "perform-action", "perform_action": "select.select_next",
                           "target": {"entity_id": entity}, "data": {"cycle": True}},
            "hold_action": {"action": "more-info"}}


def _number(entity: str, name: str, icon: str) -> dict:
    return {"type": "custom:mushroom-number-card", "entity": entity, "name": name, "icon": icon,
            "display_mode": "buttons"}


def _switch(entity: str, name: str, icon: str, t: dict) -> dict:
    """A switch as a template card: on/off in the card language (an entity card shows HA's raw state)."""
    on, off = t["modes"]["on"], t["modes"]["off"]
    return {"type": "custom:mushroom-template-card", "entity": entity, "primary": name,
            "secondary": f"{{{{ '{on}' if is_state('{entity}', 'on') else '{off}' }}}}",
            "icon": icon,
            "icon_color": f"{{{{ 'amber' if is_state('{entity}', 'on') else 'grey' }}}}",
            "tap_action": {"action": "toggle"}, "hold_action": {"action": "more-info"}}


# --- YAML for the docs (stdlib only) -------------------------------------------------------------

def to_yaml(node: object, indent: int = 0) -> str:
    """Minimal block-style YAML for card dicts: dicts, lists, str, int, bool."""
    return "".join(_emit(node, indent))


_PLAIN = re.compile(r"[A-Za-z][A-Za-z0-9_ .:/()+\-]*[A-Za-z0-9_.)]")
_RESERVED = {"y", "n", "yes", "no", "on", "off", "true", "false", "null", "none"}


def _scalar(v: object) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    s = str(v)
    if _PLAIN.fullmatch(s) and ": " not in s and " #" not in s and s.lower() not in _RESERVED:
        return s
    return json.dumps(s, ensure_ascii=False)


def _emit(node: object, ind: int):
    pad = " " * ind
    if isinstance(node, dict):
        for k, v in node.items():
            if isinstance(v, (dict, list)) and v:
                yield f"{pad}{k}:\n"
                yield from _emit(v, ind + 2)
            elif isinstance(v, str) and "\n" in v:
                yield f"{pad}{k}: |-\n"
                for line in v.split("\n"):
                    yield (f"{pad}  {line}\n" if line else "\n")
            else:
                yield f"{pad}{k}: {_scalar(v) if not isinstance(v, (dict, list)) else ('{}' if isinstance(v, dict) else '[]')}\n"
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, dict) and item:
                lines = list(_emit(item, ind + 2))
                first = lines[0]
                yield f"{pad}- {first[ind + 2:]}"
                yield from lines[1:]
            else:
                yield f"{pad}- {_scalar(item)}\n"
    else:
        yield f"{pad}{_scalar(node)}\n"
