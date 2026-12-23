"""Home Assistant MQTT discovery entities published by tk-budget, one device per kid."""

from __future__ import annotations

import re

from tk_protocol import topics
from tk_protocol.payloads import Cmd

# timekpr's own lockout-type names (accepted in spike/RESULTS.md (e)); `terminate` logs the user out.
TIME_UP_ACTIONS = ["shutdown", "lock", "terminate", "suspend"]
DEFAULT_TIME_UP_ACTION = "lock"  # chosen by the human partner
MAX_WEEKLY_MIN = 7 * 24 * 60
STATUS_TOPIC = f"{topics.PREFIX}/_budget/status"
LIMIT_KEY = "limit_active"  # "ON"/"OFF"; off (default) = no limit
DAILY_KEY = "daily_limit_active"  # "ON"/"OFF"; off (default) = no daily limit
COMBINED_KEY = "combined_limit_active"  # "ON"/"OFF"; PC + phone daily limit (Family Link kids only)
PLAY_WEEK_KEY = "play_limit_active"  # "ON"/"OFF"; weekly play-time limit
PLAY_DAY_KEY = "daily_play_active"  # "ON"/"OFF"; daily play-time limit
WEEK_PAUSED_KEY = "week_paused"  # "ON"/"OFF"; weekly limit off for the current week only
PLAY_WEEK_PAUSED_KEY = "play_week_paused"  # "ON"/"OFF"; weekly play limit off for the current week only
DAY_UNLOCK_KEY = "day_unlock"  # "ON"/"OFF"; each day needs a parent's unlock (spec 2026-12-06)
FREE_MIN_KEY = "day_unlock_free_min"  # PC minutes per day before the unlock
DEFAULT_FREE_MIN, MAX_FREE_MIN = 5, 120
WEEK_MODES = ("on", "off this week", "off")  # one control per weekly limit: switch + pause together
# select key -> (switch key, pause key)
WEEK_MODE_KEYS = {"week_mode": (LIMIT_KEY, WEEK_PAUSED_KEY),
                  "play_week_mode": (PLAY_WEEK_KEY, PLAY_WEEK_PAUSED_KEY)}
MAX_DAILY_MIN = 24 * 60
# What the kid picks, in the card language. tk-budget stores only the kind ("credit", "redeem", "learn").
REQUEST_KIND_LABELS = {
    "en": {"credit": "Top up playtime reserve", "redeem": "Redeem playtime reserve now",
           "learn": "Raise computer time now", "unlock": "Unlock the day"},
    "de": {"credit": "Playtime-Reserve aufstocken", "redeem": "Playtime-Reserve jetzt einlösen",
           "learn": "Computerzeit jetzt erhöhen", "unlock": "Tag freischalten"},
}
REQUEST_KINDS = {"credit bonus": "credit", "redeem bonus": "redeem", "learning time": "learn"}  # 0.14 values


def request_kind(value: str) -> str | None:
    """Kind for a select value in any language (also the 0.14 values and the kinds themselves)."""
    if value in ("credit", "redeem", "learn", "unlock"):
        return value
    for labels in REQUEST_KIND_LABELS.values():
        for kind, label in labels.items():
            if value == label:
                return kind
    return REQUEST_KINDS.get(value)
# The kid asks in hours on a slider (0.5 to 3 h in half hours); tk-budget stores and books minutes.
REQUEST_MIN, REQUEST_MAX, REQUEST_STEP = 30, 180, 30
DIRECT_MIN, DIRECT_STEP = 5, 5
REASON_MAX = 100
DIRECT_MAX = 600
# The only entities a kid's ha-rbac role may control (spec: kid card, README ha-rbac guide).
REQUEST_CONTROLS = ("request_kind", "request_minutes", "request_reason", "request_send", "request_withdraw")
# play time on demand (spec 2026-12-23-play-session-design.md): the kid may use these too
PLAY_CONTROLS = ("play_start", "play_stop", "play_duration")
KID_CONTROLS = REQUEST_CONTROLS + PLAY_CONTROLS
# play duration: stored minutes (0 = until stopped) -> label per language
PLAY_DURATIONS = {"en": {15: "15 min", 30: "30 min", 60: "60 min", 0: "until stopped"},
                  "de": {15: "15 Min", 30: "30 Min", 60: "60 Min", 0: "bis gestoppt"}}
PLAY_DURATION_DEFAULT = 30
BONUS_SET_KEYS = REQUEST_CONTROLS + ("direct_minutes", "direct_reason", "bonus_book", "bonus_deduct", "bonus_revoke",
                                  "request_approve", "request_deny")
_KID_RE = re.compile(r"^[a-z0-9-][a-z0-9_-]*$")  # leading "_" is reserved (`_budget`)


# Which advanced feature keeps an entity (any of them); entities not listed are basic (2026-12-17).
_FEATURE_OBJECTS = {
    "play_time": {"play_week_paused", "play_week_mode", "playing", "play_limit_active", "weekly_play_budget",
                  "daily_play_active", "daily_play_limit", "play_today", "remaining_play", "play_week_left_pct",
                  "play_today_left_pct", "play_plus_15", "play_minus_15",
                  "weekly_play_min", "daily_play_min", "playing_unmatched", "play_session", *PLAY_CONTROLS},  # setting keys of the same feature
    "day_unlock": {"day_unlock", "day_unlock_free_min", "unlock_day", "relock_day", "day_locked",
                   "request", "request_kind", "request_send", "request_withdraw", "request_approve", "request_deny"},
    "bonus": {"bonus", "learn_today", "direct_minutes", "direct_reason", "bonus_book", "bonus_revoke",
              "bonus_deduct", "request", "request_kind", "request_minutes", "request_reason", "request_send",
              "request_withdraw", "request_approve", "request_deny"},
    "game_lock": {"game_lock", "game_lock_active"},
}


def kept(obj: str, advanced) -> bool:
    """Whether the entity `obj` exists with these advanced features switched on (a mapping name -> bool)."""
    owners = [f for f, objs in _FEATURE_OBJECTS.items() if obj in objs]
    return not owners or any(advanced.get(f) for f in owners)


def object_of(topic: str) -> str:
    """The object of a discovery topic homeassistant/<component>/tk_<kid>/<obj>/config."""
    return topic.rsplit("/", 2)[-2]


def valid_kid(kid: str) -> bool:
    return bool(_KID_RE.match(kid))


def state_topic(kid: str) -> str:
    """Retained JSON with everything the kid's HA entities display."""
    return f"{topics.PREFIX}/{kid}/state"


def set_topic(kid: str, key: str) -> str:
    """Command topic HA writes to for a setting (`weekly_total_min`, `time_up_action`, `limit_active`)."""
    return f"{topics.PREFIX}/{kid}/set/{key}"


PARENTS_DEVICE_SUFFIX = "_parents"


def _device(kid: str) -> dict:
    return {"identifiers": [f"tk_budget_{kid}"], "name": f"Screen time {kid}",
            "manufacturer": "ha-timekprnext", "model": "tk-budget"}


def _parents_device(kid: str) -> dict:
    """Entities the kid must not read (ha-rbac grants the kid the whole "Screen time <kid>" device).
    Named like a regular device: a feature may leave the add-on's "experimental" options later."""
    return {"identifiers": [f"tk_budget_{kid}{PARENTS_DEVICE_SUFFIX}"], "name": f"Screen time {kid} · Parents",
            "manufacturer": "ha-timekprnext", "model": "tk-budget"}


def _base(kid: str, component: str, obj: str, name: str, device: dict | None = None) -> dict:
    return {
        "name": name,
        "unique_id": f"tk_{kid}_{obj}",
        # HA >= 2025.10 ignores object_id; this sets the entity id when HA first sees the entity
        "default_entity_id": f"{component}.tk_{kid.replace('-', '_')}_{obj}",
        "availability_topic": STATUS_TOPIC,
        "device": device or _device(kid),
    }


def _topic(component: str, kid: str, obj: str) -> str:
    return f"homeassistant/{component}/tk_{kid}/{obj}/config"


PLAY_GROUP_PREFIX = "play_group_"  # set key and object id of the switch "Play: <group>"


def play_group_topic(kid: str, slug: str) -> str:
    return _topic("switch", kid, PLAY_GROUP_PREFIX + slug)


def play_group_entities(kid: str, groups) -> list[tuple[str, dict]]:
    """One switch per play group (spec 2026-12-14-game-masks-design.md): its masks count as PlayTime."""
    out = []
    for g in groups:
        obj = PLAY_GROUP_PREFIX + g.slug
        p = _base(kid, "switch", obj, f"Play: {g.name}")
        p.update(command_topic=set_topic(kid, obj), state_topic=state_topic(kid), payload_on="ON",
                 payload_off="OFF", icon="mdi:gamepad-variant",
                 value_template=f"{{{{ 'ON' if value_json.play_groups['{g.slug}'] else 'OFF' }}}}")
        out.append((play_group_topic(kid, g.slug), p))
    return out


COMBINED_OBJECTS = (("number", "daily_combined_limit"), ("switch", COMBINED_KEY),
                    ("sensor", "remaining_combined"), ("sensor", "combined_left_pct"),
                    ("sensor", "phone_today"))


def combined_topics(kid: str) -> list[str]:
    return [_topic(c, kid, o) for c, o in COMBINED_OBJECTS]


def combined_entities(kid: str) -> list[tuple[str, dict]]:
    """Entities for the combined PC + phone daily limit; only for kids with a Family Link sensor."""
    st = state_topic(kid)
    out: list[tuple[str, dict]] = []

    p = _base(kid, "number", "daily_combined_limit", "Daily combined limit")
    p.update(state_topic=st, command_topic=set_topic(kid, "combined_total_min"),
             value_template="{{ value_json.combined_total_min }}", min=0, max=MAX_DAILY_MIN,
             step=5, mode="box", unit_of_measurement="min", icon="mdi:cellphone-clock")
    out.append((_topic("number", kid, "daily_combined_limit"), p))

    p = _base(kid, "switch", COMBINED_KEY, "Combined limit active")
    p.update(state_topic=st, command_topic=set_topic(kid, COMBINED_KEY), payload_on="ON", payload_off="OFF",
             value_template="{{ 'ON' if value_json.combined_limited else 'OFF' }}", icon="mdi:timer-lock-outline")
    out.append((_topic("switch", kid, COMBINED_KEY), p))

    p = _base(kid, "sensor", "remaining_combined", "Remaining combined")
    p.update(state_topic=st, unit_of_measurement="min", icon="mdi:timer-sand",
             value_template="{{ ((value_json.limits.combined.remaining_s / 60) | round(0) | int)"
                            " if value_json.limits.combined.on else None }}")
    out.append((_topic("sensor", kid, "remaining_combined"), p))

    p = _base(kid, "sensor", "combined_left_pct", "Combined left")
    p.update(state_topic=st, unit_of_measurement="%", icon="mdi:percent",
             value_template="{{ value_json.limits.combined.pct if value_json.limits.combined.on else None }}",
             json_attributes_topic=st,
             json_attributes_template=_pct_attributes("combined"))
    out.append((_topic("sensor", kid, "combined_left_pct"), p))

    p = _base(kid, "sensor", "phone_today", "Phone time today")
    p.update(state_topic=st, unit_of_measurement="min", icon="mdi:cellphone",
             value_template="{{ (value_json.phone_today_s / 60) | round(0) | int }}")
    out.append((_topic("sensor", kid, "phone_today"), p))

    return out


_SESSION_BUTTONS = (("end_inactive_sessions", "End inactive sessions", "end_inactive", "mdi:account-lock"),
                    ("logout", "Log out everywhere", "logout", "mdi:logout"))


DASHBOARD_KEY = "on_dashboard"  # setting and switch: the kid has a card on the add-on's dashboard


def dashboard_topic(kid: str) -> str:
    """Retained ON/OFF of the switch "On dashboard" (not part of the kid's state: agents never see it)."""
    return f"{topics.PREFIX}/{kid}/{DASHBOARD_KEY}"


def dashboard_entity(kid: str) -> tuple[str, dict]:
    """Switch "On dashboard" on the parents' device: new kids start off, the parents pick them."""
    p = _base(kid, "switch", DASHBOARD_KEY, "On dashboard", _parents_device(kid))
    p.update(state_topic=dashboard_topic(kid), command_topic=set_topic(kid, DASHBOARD_KEY),
             payload_on="ON", payload_off="OFF", icon="mdi:view-dashboard",
             # the kids overview on the parents' dashboard shows the agent versions next to the switch
             json_attributes_topic=state_topic(kid),
             json_attributes_template="{{ {'agents': value_json.agents} | tojson }}")
    return _topic("switch", kid, DASHBOARD_KEY), p


def session_entities(kid: str) -> list[tuple[str, dict]]:
    """Buttons that end the kid's sessions, on the parents' device (option experimental.end_sessions)."""
    out = []
    for obj, name, op, icon in _SESSION_BUTTONS:
        p = _base(kid, "button", obj, name, _parents_device(kid))
        p.update(command_topic=topics.cmd(kid), payload_press=Cmd(op=op).to_json(), icon=icon)
        out.append((_topic("button", kid, obj), p))
    return out


def agents_entity(kid: str) -> tuple[str, dict]:
    """Diagnostic sensor on the parents' device: the tk-agent version on each of the kid's PCs."""
    p = _base(kid, "sensor", "agents", "Agent versions", _parents_device(kid))
    p.update(state_topic=state_topic(kid), value_template="{{ value_json.agents }}", icon="mdi:tag-outline",
             entity_category="diagnostic", json_attributes_topic=state_topic(kid),
             json_attributes_template="{{ value_json.agents_by_host | tojson }}")
    return _topic("sensor", kid, "agents"), p


def window_entity(kid: str) -> tuple[str, dict]:
    """Sensor on the parents' device: title of the kid's active window (option experimental.window_title)."""
    p = _base(kid, "sensor", "active_window", "Active window", _parents_device(kid))
    p.update(state_topic=state_topic(kid), value_template="{{ value_json.window or 'none' }}",
             icon="mdi:application-outline", json_attributes_topic=state_topic(kid),
             json_attributes_template=("{{ {'app': value_json.window_app, 'host': value_json.window_host, "
                                       "'by_host': value_json.window_by_host} | tojson }}"))
    return window_topic(kid), p


def window_topic(kid: str) -> str:
    return _topic("sensor", kid, "active_window")


MESSAGE_MAX = 255  # HA's text entity allows at most 255 characters


def message_entities(kid: str) -> list[tuple[str, dict]]:
    """Text, button and status for a message to the kid, on the parents' device (option
    experimental.messages). The text keeps its value for the next send."""
    st = state_topic(kid)
    out = []
    p = _base(kid, "text", "message", "Message", _parents_device(kid))
    p.update(state_topic=st, command_topic=set_topic(kid, "message"), value_template="{{ value_json.message }}",
             max=MESSAGE_MAX, icon="mdi:message-text-outline")
    out.append((_topic("text", kid, "message"), p))
    p = _base(kid, "button", "send_message", "Send message", _parents_device(kid))
    p.update(command_topic=set_topic(kid, "message_send"), payload_press="PRESS", icon="mdi:message-arrow-right")
    out.append((_topic("button", kid, "send_message"), p))
    p = _base(kid, "sensor", "message_status", "Message status", _parents_device(kid))
    p.update(state_topic=st, value_template="{{ value_json.message_status or 'none' }}",
             icon="mdi:message-badge-outline")
    out.append((_topic("sensor", kid, "message_status"), p))
    return out


def message_topics(kid: str) -> list[str]:
    return [t for t, _ in message_entities(kid)]


PACKAGE_DURATIONS = ("1h", "2h", "4h", "midnight", "unlimited")
PACKAGE_DURATION_DEFAULT = "2h"
PACKAGE_DURATION_LABELS = {
    "en": {"1h": "1 h", "2h": "2 h", "4h": "4 h", "midnight": "until midnight", "unlimited": "unlimited"},
    "de": {"1h": "1 h", "2h": "2 h", "4h": "4 h", "midnight": "bis Mitternacht", "unlimited": "unbegrenzt"},
}


def package_duration(label: str) -> str | None:
    """The duration key for a select label in any language (or the key itself), else None."""
    if label in PACKAGE_DURATIONS:
        return label
    return next((k for labels in PACKAGE_DURATION_LABELS.values() for k, v in labels.items() if v == label), None)


def package_entities(kid: str, lang: str = "en") -> list[tuple[str, dict]]:
    """Switch, duration and status for the kid's package management, on the parents' device
    (option experimental.package_manager)."""
    st = state_topic(kid)
    labels = PACKAGE_DURATION_LABELS.get(lang, PACKAGE_DURATION_LABELS["en"])
    out = []
    p = _base(kid, "switch", "packages", "Package management", _parents_device(kid))
    p.update(state_topic=st, command_topic=set_topic(kid, "packages"), value_template="{{ value_json.packages }}",
             payload_on="ON", payload_off="OFF", state_on="ON", state_off="OFF", icon="mdi:package-variant")
    out.append((_topic("switch", kid, "packages"), p))
    p = _base(kid, "select", "packages_duration", "Package management duration", _parents_device(kid))
    p.update(state_topic=st, command_topic=set_topic(kid, "packages_duration"),
             value_template="{{ value_json.packages_duration }}", options=[labels[k] for k in PACKAGE_DURATIONS],
             icon="mdi:timer-outline")
    out.append((_topic("select", kid, "packages_duration"), p))
    p = _base(kid, "sensor", "packages_status", "Package management status", _parents_device(kid))
    p.update(state_topic=st, value_template="{{ value_json.packages_status }}", icon="mdi:package-variant-closed")
    out.append((_topic("sensor", kid, "packages_status"), p))
    return out


def package_topics(kid: str) -> list[str]:
    return [t for t, _ in package_entities(kid)]


def session_topics(kid: str) -> list[str]:
    return [_topic("button", kid, obj) for obj, *_ in _SESSION_BUTTONS]


NO_HOST = "—"  # the screenshot select's only option before any PC reported


def screenshot_entities(kid: str, hosts: list[str]) -> list[tuple[str, dict]]:
    """PC select, button, picture and status for screenshots on request, on the parents' device
    (option experimental.screenshot). The picture's object is `screenshot_image` (the button is
    `screenshot`), its entity id `image.tk_<kid>_screenshot`."""
    dev = _parents_device(kid)
    status = topics.screenshot_status(kid)
    sel = _base(kid, "select", "screenshot_host", "Screenshot PC", dev)
    sel.update(options=list(hosts) or [NO_HOST], command_topic=set_topic(kid, "screenshot_host"),
               state_topic=status, value_template="{{ value_json.host }}", icon="mdi:monitor")
    btn = _base(kid, "button", "screenshot", "Take screenshot", dev)
    btn.update(command_topic=topics.cmd(kid), payload_press=Cmd(op="screenshot").to_json(), icon="mdi:camera")
    img = _base(kid, "image", "screenshot_image", "Screenshot", dev)
    img.update(default_entity_id=f"image.tk_{kid.replace('-', '_')}_screenshot", image_topic=topics.screenshot_image(kid),
               image_encoding="b64", content_type="image/jpeg")
    st = _base(kid, "sensor", "screenshot_status", "Screenshot", dev)
    st.update(state_topic=status, value_template="{{ value_json.text }}", icon="mdi:camera-outline")
    return list(zip(screenshot_topics(kid), (sel, btn, img, st)))


def screenshot_topics(kid: str) -> list[str]:
    return [_topic("select", kid, "screenshot_host"), _topic("button", kid, "screenshot"),
            _topic("image", kid, "screenshot_image"), _topic("sensor", kid, "screenshot_status")]


def _pct_attributes(key: str) -> str:
    """Attributes of a percent sensor: minutes left and the limit, and remaining_text for the cards'
    bars, e.g. "810 (+30)": the minutes left and what this week's/day's allowance differs from the
    saved limit (+15/−15, grants, learning). Add-ons before 0.22.15 sent no adjust_s."""
    return (f"{{% set l = value_json.limits.{key} %}}"
            "{% set r = (l.remaining_s / 60) | round(0) | int %}"
            "{% set a = ((l.adjust_s | default(0)) / 60) | round(0) | int %}"
            "{{ ({'remaining_min': r, 'limit_min': (l.allowance_s / 60) | round(0) | int, 'adjust_min': a,"
            " 'remaining_text': r ~ (' (+' ~ a ~ ')' if a > 0 else ' (−' ~ (0 - a) ~ ')' if a < 0 else '')}"
            " if l.on else {'remaining_min': none, 'limit_min': none, 'adjust_min': none,"
            " 'remaining_text': none}) | tojson }}")


def entities(kid: str, lang: str = "en") -> list[tuple[str, dict]]:
    st = state_topic(kid)
    out: list[tuple[str, dict]] = []

    p = _base(kid, "sensor", "remaining_total", "Remaining total")
    p.update(state_topic=st, unit_of_measurement="min", icon="mdi:timer-sand",
             value_template="{{ ((value_json.remaining_s / 60) | round(0) | int) if value_json.limited else None }}")
    out.append((_topic("sensor", kid, "remaining_total"), p))

    p = _base(kid, "sensor", "total_today", "Total time today")
    p.update(state_topic=st, unit_of_measurement="min", icon="mdi:monitor-dashboard",
             state_class="total_increasing",
             value_template="{{ (value_json.today_s / 60) | round(0) | int }}")
    out.append((_topic("sensor", kid, "total_today"), p))

    p = _base(kid, "number", "weekly_total_budget", "Weekly total budget")
    p.update(state_topic=st, command_topic=set_topic(kid, "weekly_total_min"),
             value_template="{{ value_json.weekly_total_min }}", min=0, max=MAX_WEEKLY_MIN,
             step=15, mode="box", unit_of_measurement="min", icon="mdi:calendar-clock")
    out.append((_topic("number", kid, "weekly_total_budget"), p))

    for obj, name, minutes in (("adjust_plus_15", "+15 min", 15), ("adjust_minus_15", "−15 min", -15)):
        p = _base(kid, "button", obj, name)
        p.update(command_topic=topics.cmd(kid),
                 payload_press=Cmd(op="adjust_total", minutes=minutes).to_json(),
                 icon="mdi:plus-circle" if minutes > 0 else "mdi:minus-circle")
        out.append((_topic("button", kid, obj), p))

    p = _base(kid, "select", "time_up_action", "Time-up action")
    p.update(state_topic=st, command_topic=set_topic(kid, "time_up_action"),
             value_template="{{ value_json.time_up_action }}", options=list(TIME_UP_ACTIONS),
             icon="mdi:power")
    out.append((_topic("select", kid, "time_up_action"), p))

    p = _base(kid, "switch", LIMIT_KEY, "Weekly limit active")
    p.update(state_topic=st, command_topic=set_topic(kid, LIMIT_KEY), payload_on="ON", payload_off="OFF",
             value_template="{{ 'ON' if value_json.week_limited else 'OFF' }}", icon="mdi:timer-lock")
    out.append((_topic("switch", kid, LIMIT_KEY), p))

    p = _base(kid, "number", "daily_total_limit", "Daily total limit")
    p.update(state_topic=st, command_topic=set_topic(kid, "daily_total_min"),
             value_template="{{ value_json.daily_total_min }}", min=0, max=MAX_DAILY_MIN,
             step=5, mode="box", unit_of_measurement="min", icon="mdi:calendar-today")
    out.append((_topic("number", kid, "daily_total_limit"), p))

    p = _base(kid, "switch", DAILY_KEY, "Daily limit active")
    p.update(state_topic=st, command_topic=set_topic(kid, DAILY_KEY), payload_on="ON", payload_off="OFF",
             value_template="{{ 'ON' if value_json.daily_limited else 'OFF' }}", icon="mdi:timer-lock-outline")
    out.append((_topic("switch", kid, DAILY_KEY), p))

    p = _base(kid, "switch", DAY_UNLOCK_KEY, "Day unlock needed")
    p.update(state_topic=st, command_topic=set_topic(kid, DAY_UNLOCK_KEY), payload_on="ON", payload_off="OFF",
             value_template="{{ 'ON' if value_json.day_unlock else 'OFF' }}", icon="mdi:lock-clock")
    out.append((_topic("switch", kid, DAY_UNLOCK_KEY), p))

    p = _base(kid, "number", FREE_MIN_KEY, "Free minutes before unlock")
    p.update(state_topic=st, command_topic=set_topic(kid, FREE_MIN_KEY),
             value_template="{{ value_json.day_unlock_free_min }}", min=0, max=MAX_FREE_MIN,
             step=5, mode="box", unit_of_measurement="min", icon="mdi:timer-outline")
    out.append((_topic("number", kid, FREE_MIN_KEY), p))

    p = _base(kid, "button", "unlock_day", "Unlock day")
    p.update(command_topic=set_topic(kid, "unlock_day"), payload_press="PRESS", icon="mdi:lock-open-variant")
    out.append((_topic("button", kid, "unlock_day"), p))

    p = _base(kid, "button", "relock_day", "Relock day")
    p.update(command_topic=set_topic(kid, "relock_day"), payload_press="PRESS", icon="mdi:lock-clock")
    out.append((_topic("button", kid, "relock_day"), p))

    p = _base(kid, "binary_sensor", "day_locked", "Day locked")
    p.update(state_topic=st, payload_on="ON", payload_off="OFF", icon="mdi:lock",
             value_template="{{ 'ON' if value_json.day_locked else 'OFF' }}")
    out.append((_topic("binary_sensor", kid, "day_locked"), p))

    p = _base(kid, "binary_sensor", "game_lock", "Game lock", _parents_device(kid))
    p.update(state_topic=st, payload_on="ON", payload_off="OFF", icon="mdi:controller-off",
             value_template="{{ 'ON' if value_json.game_lock else 'OFF' }}")
    out.append((_topic("binary_sensor", kid, "game_lock"), p))

    # a game-like program runs while play time does not (spec 2026-12-22-unmatched-games-design.md)
    p = _base(kid, "binary_sensor", "playing_unmatched", "Playing without play time", _parents_device(kid))
    p.update(state_topic=st, payload_on="ON", payload_off="OFF", icon="mdi:controller-alert",
             value_template="{{ 'ON' if value_json.playing_unmatched else 'OFF' }}",
             json_attributes_topic=st,
             json_attributes_template="{{ {'programs': value_json.unmatched_programs} | tojson }}")
    out.append((_topic("binary_sensor", kid, "playing_unmatched"), p))

    # off: the kid's game lock entries stay, but nothing is blocked for this kid (a day without the lock)
    p = _base(kid, "switch", "game_lock_active", "Game lock active", _parents_device(kid))
    p.update(state_topic=st, command_topic=set_topic(kid, "game_lock_active"), payload_on="ON", payload_off="OFF",
             value_template="{{ 'ON' if value_json.game_lock_active else 'OFF' }}", icon="mdi:controller-off")
    out.append((_topic("switch", kid, "game_lock_active"), p))

    for obj, name, key, icon in (("remaining_week", "Remaining this week", "week", "mdi:timer-sand"),
                                 ("remaining_today", "Remaining today", "day", "mdi:timer-sand")):
        p = _base(kid, "sensor", obj, name)
        p.update(state_topic=st, unit_of_measurement="min", icon=icon,
                 value_template=f"{{{{ ((value_json.limits.{key}.remaining_s / 60) | round(0) | int)"
                                f" if value_json.limits.{key}.on else None }}}}")
        out.append((_topic("sensor", kid, obj), p))

    for obj, name, key in (("week_left_pct", "Week left", "week"), ("today_left_pct", "Today left", "day")):
        p = _base(kid, "sensor", obj, name)
        p.update(state_topic=st, unit_of_measurement="%", icon="mdi:percent",
                 value_template=f"{{{{ value_json.limits.{key}.pct if value_json.limits.{key}.on else None }}}}",
                 json_attributes_topic=st,
                 json_attributes_template=_pct_attributes(key))
        out.append((_topic("sensor", kid, obj), p))

    p = _base(kid, "sensor", "sessions", "Sessions")
    p.update(state_topic=st, icon="mdi:account-multiple", value_template="{{ value_json.sessions }}",
             json_attributes_topic=st,
             json_attributes_template=("{{ {'locked': value_json.sessions_locked,"
                                       " 'by_host': value_json.sessions_by_host} | tojson }}"))
    out.append((_topic("sensor", kid, "sessions"), p))

    p = _base(kid, "binary_sensor", "applying", "Applying")
    p.update(state_topic=st, payload_on="ON", payload_off="OFF", icon="mdi:timer-sand",
             value_template="{{ 'ON' if value_json.applying else 'OFF' }}")
    out.append((_topic("binary_sensor", kid, "applying"), p))

    p = _base(kid, "sensor", "presence", "Presence")
    p.update(state_topic=st, icon="mdi:monitor-account",
             value_template="{{ value_json.presence[:255] }}",  # HA rejects states over 255 chars
             json_attributes_topic=st,
             json_attributes_template="{{ {'where': value_json.where} | tojson }}")
    out.append((_topic("sensor", kid, "presence"), p))

    # Ready-made texts in the card language (tk_budget.status), for cards without templates.
    p = _base(kid, "sensor", "presence_text", "Logged in on")
    p.update(state_topic=st, icon="mdi:monitor-account", value_template="{{ value_json.presence_text[:255] }}")
    out.append((_topic("sensor", kid, "presence_text"), p))

    p = _base(kid, "sensor", "limited_by", "Limited by")
    p.update(state_topic=st, icon="mdi:timer-lock-outline", value_template="{{ value_json.limited_by }}")
    out.append((_topic("sensor", kid, "limited_by"), p))

    p = _base(kid, "sensor", "status", "Status")
    p.update(state_topic=st, icon="mdi:timer-sand", value_template="{{ value_json.status[:255] }}",
             json_attributes_topic=st,
             json_attributes_template=("{{ {'status_bound': value_json.status_bound,"
                                       " 'status_play': value_json.status_play,"
                                       " 'status_detail': value_json.status_detail} | tojson }}"))
    out.append((_topic("sensor", kid, "status"), p))

    p = _base(kid, "switch", WEEK_PAUSED_KEY, "Weekly limit off this week")
    p.update(state_topic=st, command_topic=set_topic(kid, WEEK_PAUSED_KEY), payload_on="ON", payload_off="OFF",
             value_template="{{ 'ON' if value_json.week_paused else 'OFF' }}", icon="mdi:calendar-remove")
    out.append((_topic("switch", kid, WEEK_PAUSED_KEY), p))

    p = _base(kid, "switch", PLAY_WEEK_PAUSED_KEY, "Weekly play limit off this week")
    p.update(state_topic=st, command_topic=set_topic(kid, PLAY_WEEK_PAUSED_KEY), payload_on="ON",
             payload_off="OFF", value_template="{{ 'ON' if value_json.play_week_paused else 'OFF' }}",
             icon="mdi:gamepad-variant-outline")
    out.append((_topic("switch", kid, PLAY_WEEK_PAUSED_KEY), p))

    for obj, name, on, paused, icon in (
            ("week_mode", "Weekly limit", "week_limited", "week_paused", "mdi:calendar-week"),
            ("play_week_mode", "Weekly play limit", "play_week_limited", "play_week_paused", "mdi:gamepad-variant")):
        p = _base(kid, "select", obj, name)
        p.update(state_topic=st, command_topic=set_topic(kid, obj), options=list(WEEK_MODES), icon=icon,
                 value_template=f"{{{{ 'off' if not value_json.{on} else 'off this week' "
                                f"if value_json.{paused} else 'on' }}}}")
        out.append((_topic("select", kid, obj), p))

    p = _base(kid, "sensor", "playing", "Playing")
    p.update(state_topic=st, icon="mdi:gamepad-square",
             value_template="{{ value_json.playing[:255] }}",  # HA rejects states over 255 chars
             json_attributes_topic=st,
             json_attributes_template="{{ {'playing_by_host': value_json.playing_by_host} | tojson }}")
    out.append((_topic("sensor", kid, "playing"), p))

    # play time on demand, on the kid's device (the kid's card uses them)
    for obj, name, icon in (("play_start", "Start play time", "mdi:play-circle"),
                            ("play_stop", "Stop play time", "mdi:stop-circle")):
        p = _base(kid, "button", obj, name)
        p.update(command_topic=set_topic(kid, obj), payload_press="PRESS", icon=icon)
        out.append((_topic("button", kid, obj), p))
    p = _base(kid, "select", "play_duration", "Play duration")
    p.update(state_topic=st, command_topic=set_topic(kid, "play_duration"), value_template="{{ value_json.play_duration }}",
             options=list(PLAY_DURATIONS.get(lang, PLAY_DURATIONS["en"]).values()), icon="mdi:timer-play-outline")
    out.append((_topic("select", kid, "play_duration"), p))
    p = _base(kid, "sensor", "play_session", "Play time on demand")
    p.update(state_topic=st, icon="mdi:gamepad-round", value_template="{{ value_json.play_session }}",
             json_attributes_topic=st,
             json_attributes_template="{{ {'running': value_json.play_session_on} | tojson }}")
    out.append((_topic("sensor", kid, "play_session"), p))

    p = _base(kid, "switch", PLAY_WEEK_KEY, "Weekly play limit active")
    p.update(state_topic=st, command_topic=set_topic(kid, PLAY_WEEK_KEY), payload_on="ON", payload_off="OFF",
             value_template="{{ 'ON' if value_json.play_week_limited else 'OFF' }}", icon="mdi:gamepad-variant")
    out.append((_topic("switch", kid, PLAY_WEEK_KEY), p))

    p = _base(kid, "number", "weekly_play_budget", "Weekly play budget")
    p.update(state_topic=st, command_topic=set_topic(kid, "weekly_play_min"),
             value_template="{{ value_json.weekly_play_min }}", min=0, max=MAX_WEEKLY_MIN,
             step=15, mode="box", unit_of_measurement="min", icon="mdi:calendar-clock")
    out.append((_topic("number", kid, "weekly_play_budget"), p))

    p = _base(kid, "switch", PLAY_DAY_KEY, "Daily play limit active")
    p.update(state_topic=st, command_topic=set_topic(kid, PLAY_DAY_KEY), payload_on="ON", payload_off="OFF",
             value_template="{{ 'ON' if value_json.play_daily_limited else 'OFF' }}",
             icon="mdi:gamepad-variant-outline")
    out.append((_topic("switch", kid, PLAY_DAY_KEY), p))

    p = _base(kid, "number", "daily_play_limit", "Daily play limit")
    p.update(state_topic=st, command_topic=set_topic(kid, "daily_play_min"),
             value_template="{{ value_json.daily_play_min }}", min=0, max=MAX_DAILY_MIN,
             step=5, mode="box", unit_of_measurement="min", icon="mdi:calendar-today")
    out.append((_topic("number", kid, "daily_play_limit"), p))

    p = _base(kid, "sensor", "play_today", "Play time today")
    p.update(state_topic=st, unit_of_measurement="min", icon="mdi:gamepad-variant",
             value_template="{{ (value_json.play_today_s / 60) | round(0) | int }}")
    out.append((_topic("sensor", kid, "play_today"), p))

    p = _base(kid, "sensor", "remaining_play", "Remaining play")
    p.update(state_topic=st, unit_of_measurement="min", icon="mdi:timer-sand",
             value_template="{{ ((value_json.play_remaining_s / 60) | round(0) | int)"
                            " if value_json.play_limited else None }}")
    out.append((_topic("sensor", kid, "remaining_play"), p))

    for obj, name, key in (("play_week_left_pct", "Play week left", "play_week"),
                           ("play_today_left_pct", "Play today left", "play_day")):
        p = _base(kid, "sensor", obj, name)
        p.update(state_topic=st, unit_of_measurement="%", icon="mdi:percent",
                 value_template=f"{{{{ value_json.limits.{key}.pct if value_json.limits.{key}.on else None }}}}",
                 json_attributes_topic=st,
                 json_attributes_template=_pct_attributes(key))
        out.append((_topic("sensor", kid, obj), p))

    for obj, name, minutes in (("play_plus_15", "Play +15 min", 15), ("play_minus_15", "Play −15 min", -15)):
        p = _base(kid, "button", obj, name)
        p.update(command_topic=topics.cmd(kid),
                 payload_press=Cmd(op="adjust_play", minutes=minutes).to_json(),
                 icon="mdi:plus-circle" if minutes > 0 else "mdi:minus-circle")
        out.append((_topic("button", kid, obj), p))

    out.extend(bonus_entities(kid, lang))
    return out


def bonus_entities(kid: str, lang: str = "en") -> list[tuple[str, dict]]:
    """Playtime reserve (bonus account), the kid's request controls and the parents' corner."""
    st = state_topic(kid)
    out: list[tuple[str, dict]] = []

    def add(component: str, obj: str, name: str, **kw: object) -> None:
        p = _base(kid, component, obj, name)
        p.update(kw)
        out.append((_topic(component, kid, obj), p))

    add("sensor", "bonus", "Playtime reserve", state_topic=st, unit_of_measurement="min", icon="mdi:piggy-bank",
        value_template="{{ value_json.bonus_min }}", json_attributes_topic=st,
        json_attributes_template="{{ {'bookings': value_json.bonus_bookings} | tojson }}")
    add("sensor", "request", "Request", state_topic=st, icon="mdi:hand-wave",
        value_template="{{ value_json.request }}",
        json_attributes_template="{{ {'pending': value_json.request_pending | default(false)} | tojson }}")
    add("sensor", "learn_today", "Computer time today", state_topic=st, unit_of_measurement="min",
        icon="mdi:school", value_template="{{ value_json.learn_today_min }}")
    add("select", "request_kind", "Request kind", state_topic=st, command_topic=set_topic(kid, "request_kind"),
        value_template="{{ value_json.request_kind }}", options=list(REQUEST_KIND_LABELS.get(lang, REQUEST_KIND_LABELS["en"]).values()), icon="mdi:format-list-bulleted")
    add("number", "request_minutes", "Request hours", state_topic=st,  # unique id kept: ha-rbac grants stay
        command_topic=set_topic(kid, "request_minutes"), value_template="{{ value_json.request_minutes / 60 }}",
        min=REQUEST_MIN / 60, max=REQUEST_MAX // 60, step=REQUEST_STEP / 60, mode="slider", unit_of_measurement="h",
        icon="mdi:timer-plus")
    add("text", "request_reason", "Request reason", state_topic=st, command_topic=set_topic(kid, "request_reason"),
        value_template="{{ value_json.request_reason }}", max=REASON_MAX, icon="mdi:comment-text")
    add("button", "request_send", "Send request", command_topic=set_topic(kid, "request_send"),
        payload_press="PRESS", icon="mdi:send")
    add("button", "request_withdraw", "Withdraw request", command_topic=set_topic(kid, "request_withdraw"),
        payload_press="PRESS", icon="mdi:undo")
    add("number", "direct_minutes", "Playtime reserve minutes", state_topic=st,
        command_topic=set_topic(kid, "direct_minutes"), value_template="{{ value_json.direct_minutes }}",
        min=DIRECT_MIN, max=DIRECT_MAX, step=DIRECT_STEP, mode="box", unit_of_measurement="min",
        icon="mdi:piggy-bank-outline")
    add("text", "direct_reason", "Playtime reserve reason", state_topic=st, command_topic=set_topic(kid, "direct_reason"),
        value_template="{{ value_json.direct_reason }}", max=REASON_MAX, icon="mdi:comment-text-outline")
    add("button", "bonus_book", "Top up playtime reserve", command_topic=set_topic(kid, "bonus_book"), payload_press="PRESS",
        icon="mdi:plus-box")
    add("button", "bonus_revoke", "Revoke today's approvals", command_topic=set_topic(kid, "bonus_revoke"),
        payload_press="PRESS", icon="mdi:undo-variant")
    add("button", "bonus_deduct", "Deduct from playtime reserve", command_topic=set_topic(kid, "bonus_deduct"),
        payload_press="PRESS", icon="mdi:minus-box")
    # the parents decide the open request from HA too (app card), as with their Telegram buttons
    for obj, name, icon in (("request_approve", "Approve request", "mdi:check-circle"),
                            ("request_deny", "Deny request", "mdi:close-circle")):
        p = _base(kid, "button", obj, name, device=_parents_device(kid))
        p.update(command_topic=set_topic(kid, obj), payload_press="PRESS", icon=icon)
        out.append((_topic("button", kid, obj), p))
    return out
