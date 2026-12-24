"""BudgetService: sums usage per kid and week, owns settings and adjustments, publishes remaining.

Kids are learned from the agents' usage reports (any timekpr user on any PC) and persisted.
A kid is limited only while its `limit_active` switch is on; otherwise remaining says unlimited.
"""

from __future__ import annotations

import functools
import json
import logging
import queue
import threading
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from tk_protocol import topics
from tk_protocol.bus import Bus
from tk_protocol.clock import Clock
from tk_protocol.payloads import (Action, Applied, Cmd, Remaining, Screenshot, ScreenshotResult, Sessions,
                                  Settings, Unmatched, Usage, decode_programs)

from . import bonus, discovery, status
from .engine import Limit, UsageLedger, capped_play_s, effective, limit, week_key
from .play_groups import PLACEHOLDER_LABEL, PLACEHOLDER_MASK, PlayGroup, masks_of
from .store import Store

log = logging.getLogger(__name__)

APPLY_TIMEOUT_S = 120  # after this long without an ack, `applying` goes off
REV_KEY = "rev"  # setting: per-kid revision of parent input
BONUS_SINCE_KEY = "bonus_since"  # setting: first week with a bonus account; earlier weeks never roll over
SNAPSHOT_KEYS = ("weekly_total_min", discovery.LIMIT_KEY, discovery.WEEK_PAUSED_KEY, "daily_total_min",
                 discovery.DAILY_KEY, "weekly_play_min", discovery.PLAY_WEEK_KEY,
                 discovery.PLAY_WEEK_PAUSED_KEY, "daily_play_min", discovery.PLAY_DAY_KEY)
BOOKINGS_SHOWN = 20
UNLOCKED_DAY_KEY = "unlocked_day"  # setting: ISO date of the last day a parent unlocked
UNLOCK_ASKED_KEY = "unlock_asked_day"  # setting: ISO date of the last automatic unlock request
RELOCK_KEY = "relock_grace"  # setting: "<ISO date>|<today_s allowed>": a relocked day's 2 minutes to save
RELOCK_GRACE_S = 120
_REQUEST_KINDS = ("credit", "redeem", "learn")  # requests other than "unlock"
_TOTAL_LIMITS = ("week", "day", "combined")
_PLAY_LIMITS = ("play_week", "play_day")
_WEEK_LIMITS = ("week", "play_week")  # the others count per day
_KIND_LABELS = {"wayland": "Wayland", "x11": "X11", "tty": "Text"}

SHOT_TIMEOUT_S = 15
SHOT_MIN_GAP_S = 10
MSG_TEXTS = {
    "en": {"title": "Message from your parents", "sent": "sent to {hosts} · {time}",
           "no_session": "not logged in · {time}", "empty": "empty message"},
    "de": {"title": "Nachricht von deinen Eltern", "sent": "gesendet an {hosts} · {time}",
           "no_session": "nicht angemeldet · {time}", "empty": "leere Nachricht"},
}

PKG_TEXTS = {
    "en": {"off": "off", "until": "allowed until {time}", "no_end": "allowed, no end",
           "missing": "{host}: not set up", "old": "{host}: agent before 0.22.17"},
    "de": {"off": "aus", "until": "erlaubt bis {time}", "no_end": "erlaubt, ohne Ende",
           "missing": "{host}: nicht eingerichtet", "old": "{host}: Agent vor 0.22.17"},
}

SHOT_TEXTS = {
    "en": {"notify": "A parent took a screenshot of your screen.", "waiting": "waiting for {host} …",
           "wait": "{host}: please wait", "no_host": "no PC known yet", "done": "{host} · {time}",
           "no_answer": "{host}: no answer", "no_session": "{host}: not logged in",
           "locked": "{host}: screen locked", "unsupported_desktop": "{host}: not possible on this desktop",
           "tool_missing": "{host}: screenshot tool missing", "failed": "{host}: failed"},
    "de": {"notify": "Ein Elternteil hat ein Bildschirmfoto deines Bildschirms gemacht.",
           "waiting": "warte auf {host} …", "wait": "{host}: bitte kurz warten", "no_host": "noch kein PC bekannt",
           "done": "{host} · {time}", "no_answer": "{host}: keine Antwort", "no_session": "{host}: nicht angemeldet",
           "locked": "{host}: Bildschirm gesperrt", "unsupported_desktop": "{host}: auf diesem Desktop nicht möglich",
           "tool_missing": "{host}: Screenshot-Programm fehlt", "failed": "{host}: fehlgeschlagen"},
}


def _start_timer(seconds: float, fn) -> None:
    timer = threading.Timer(seconds, fn)
    timer.daemon = True
    timer.start()


UNMATCHED_FRESH_S = 120  # "Playing without play time" stays on this long after the last report
PLAY_SLUGS_KEY = "play_group_slugs"  # the play group switches announced for the kid
PLAY_KNOWN_KEY = "play_masks_known"  # every mask HA ever sent for the kid

def _locked(fn):
    """Serialize entry points: MQTT callbacks run on paho's thread, tick() on the main thread."""
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)
    return wrapper


@dataclass
class Snapshot:
    """Everything the limits of one kid on one day depend on (also for past days: rollover, return)."""
    week: str
    day: str
    budget: int
    daily_min: int
    week_adj: int
    week_switch: bool
    week_paused: bool
    day_on: bool
    today_s: int
    phone_s: int
    combined_min: int
    combined_on: bool
    week_lim: Limit
    day_lim: Limit
    comb_lim: Limit
    limited: bool
    eff: int
    play_week_min: int
    play_day_min: int
    play_week_switch: bool
    play_week_paused: bool
    play_day_on: bool
    play_today_s: int
    play_week_s: int
    play_week_lim: Limit
    play_day_lim: Limit
    play_limited: bool
    play_rem: int  # smallest rest of the active play limits, also capped by the total limits
    learn_today_s: int
    locked: bool = False  # day unlock on and today not unlocked yet: free minutes only, no play

    @property
    def rem(self) -> int:
        return self.eff if self.limited else self.week_lim.remaining_s


OLD_AGENT = {"en": "before 0.7.3", "de": "vor 0.7.3"}  # agents before 0.7.3 publish no version


GAME_LOCK_MODES = ("left", "running")
PLAY_GRACE = timedelta(minutes=2)  # a started session counts as play until a report shows it
PLAY_CLOSE_DELAY = timedelta(seconds=60)  # mode "running": no play this long closes the network
PLAY_STOP_QUIET = timedelta(seconds=15)  # after Stop, play in reports until then is the stopped play
PLAY_TEXTS = {
    "en": {"running": "runs until {time}", "idle": "not started", "day_locked": "day not unlocked",
           "no_play": "no play time left", "not_at_pc": "not active at any PC",
           "not_started": "not started at any PC", "running_unknown": "running", "no_time": "no time left",
           "no_groups": "no play groups"},
    "de": {"running": "läuft bis {time}", "idle": "nicht gestartet", "day_locked": "Tag nicht freigegeben",
           "no_play": "keine Spielzeit übrig", "not_at_pc": "an keinem PC aktiv",
           "not_started": "an keinem PC gestartet", "running_unknown": "läuft", "no_time": "keine Zeit übrig",
           "no_groups": "keine Spielgruppen"},
}


class BudgetService:
    CLOCK_SKEW_S = 600  # a PC's clock may be ahead of the add-on's
    def __init__(self, bus: Bus, store: Store, clock: Clock, phone_kids: Collection[str] = (),
                 link_base: str = "", lang: str = "en", parents: Collection[Mapping] = (),
                 features: Mapping[str, bool] | None = None, timer=_start_timer,
                 dashboard_kids: Collection[str] = (), play_groups: Collection[PlayGroup] = (),
                 advanced: Mapping[str, bool] | None = None,
                 game_lock_modes: Mapping[str, str] | None = None) -> None:
        # game lock per kid: "left" (open while play time is left) or "running" (open only while play runs)
        self._game_lock_modes = {k: m for k, m in (game_lock_modes or {}).items() if m in GAME_LOCK_MODES}
        # play time on demand (spec 2026-12-23-play-session-design.md), in memory:
        # kid -> (started, until, shown in a report yet); kid -> note key; kid -> last time play was seen
        self._play_sessions: dict[str, tuple[datetime, datetime, bool]] = {}
        self._play_note: dict[str, str] = {}
        self._play_seen: dict[str, datetime] = {}
        self._play_stopped: dict[str, datetime] = {}  # kid -> when Stop was pressed
        self._sess_at: dict[tuple[str, str], datetime] = {}  # (host, kid) -> when its sessions report came
        # advanced features (settings page); None: all on (an install from before, and the tests)
        self._advanced = dict(advanced) if advanced is not None else None
        self._play_groups = list(play_groups)  # option play_groups
        self._dashboard_first = frozenset(dashboard_kids)  # option: switch "On dashboard" starts on
        self._dashboard_listener: Callable[[], None] = lambda: None
        self._game_lock_listener: Callable[[str, bool], None] = lambda kid, locked: None
        self._game_lock: dict[str, bool] = {}  # kid -> last published lock state
        self._msg_status: dict[str, str] = {}  # kid -> status of the last message (never stored)
        self._timer = timer  # timer(seconds, fn): the screenshot's "no answer"
        self._shot_hosts: dict[str, list[str]] = {}  # kid -> hosts in the announced select
        self._shot_host: dict[str, str] = {}  # kid -> host picked in the select
        self._shot_pending: dict[str, tuple[str, str]] = {}  # kid -> (host, ts) of the request in flight
        self._shot_last: dict[str, datetime] = {}  # kid -> time of the last request sent
        self._parents = {int(p["telegram_id"]): str(p["name"]) for p in parents}
        self._lang = lang if lang in bonus.TEXTS else "en"
        self.outbox: queue.Queue[dict] = queue.Queue()  # Telegram work for the TelegramWorker
        self._features = dict(features or {})  # add-on option "experimental"; missing = off
        self._link_base = link_base.rstrip("/")  # e.g. http://homeassistant.local:8199; "" = path only
        self._phone_kids = frozenset(phone_kids)
        self._bus = bus
        self._store = store
        self._clock = clock
        self._kids: list[str] = []
        self._ledger = UsageLedger()
        self._play_ledger = UsageLedger()
        self._sessions: dict[tuple[str, str], Sessions] = {}  # (host, kid) -> latest report
        self._offline: set[str] = set()  # hosts whose last status is "offline": their reports count 0
        self._versions: dict[str, str | None] = {}  # host -> tk-agent version (None: before 0.7.3)
        # (host, kid) whose last live (not replayed) report shows an unlocked session: someone is really
        # at that PC, so a locked day may ask the parents (stale retained reports never ask)
        self._at_pc: set[tuple[str, str]] = set()
        self._presence_listener: Callable[[frozenset[tuple[str, str]]], None] = lambda at_pc: None
        self._presence_sent: frozenset[tuple[str, str]] | None = None
        self._last: dict[str, tuple[str, str]] = {}  # kid -> (remaining json, state json)
        self._acked: dict[tuple[str, str], int] = {}  # (host, kid) -> last rev the agent applied
        self._rev_at: dict[str, float] = {}  # kid -> clock time of the last rev bump (in memory)
        self._late_logged: dict[str, int] = {}  # kid -> rev whose late hosts were logged
        # (host, kid) -> (time, names) of the last non-empty "played without play time" report
        self._unmatched_live: dict[tuple[str, str], tuple[datetime, list[str]]] = {}
        self._lock = threading.RLock()

    @_locked
    def start(self) -> None:
        for kid, host, week, total_s in self._store.load_usage():
            self._ledger.restore(host, kid, week, total_s)
        for kid, host, week, play_s in self._store.load_play_usage():
            self._play_ledger.restore(host, kid, week, play_s)
        self._bus.publish(discovery.STATUS_TOPIC, "online", retain=True)
        for kid in self._store.kids():
            self._announce(kid)
        self._bus.subscribe(f"{topics.PREFIX}/+/+/usage", self._on_usage)
        self._bus.subscribe(f"{topics.PREFIX}/+/+/sessions", self._on_sessions)
        self._bus.subscribe(f"{topics.PREFIX}/+/+/sessions", self._on_live_sessions, retained=False)
        self._bus.subscribe(f"{topics.PREFIX}/+/status", self._on_status)
        self._bus.subscribe(topics.version("+"), self._on_version)
        self._bus.subscribe(f"{topics.PREFIX}/+/+/applied", self._on_applied)
        self._bus.subscribe(topics.cmd("+"), self._on_cmd, retained=False)  # a button press, never a replay
        self._bus.subscribe(f"{topics.PREFIX}/+/+/screenshot", self._on_shot_result, retained=False)
        self._bus.subscribe(f"{topics.PREFIX}/+/+/unmatched", self._on_unmatched, retained=False)
        self._bus.subscribe(discovery.set_topic("+", "+"), self._on_set)
        self._bus.on_connect(self._on_reconnect)
        for r in self._store.pending_requests():
            if not r["notified"]:
                self._queue_send(r)

    @_locked
    def _on_reconnect(self) -> None:
        # the broker may have fired our last will meanwhile, making every HA entity unavailable
        self._bus.publish(discovery.STATUS_TOPIC, "online", retain=True)

    def set_dashboard_listener(self, fn: Callable[[], None]) -> None:
        """fn() runs after the switch "On dashboard" of a kid changed (the dashboard updates at once)."""
        self._dashboard_listener = fn

    @_locked
    def set_presence_listener(self, fn: Callable[[frozenset[tuple[str, str]]], None]) -> None:
        """fn(at_pc) runs with the (host, kid) pairs whose kid is at that PC (an unlocked session in the
        last live report, host online), now and on each change. Under the service lock: it must only queue."""
        self._presence_listener = fn
        self._presence_sent = None
        self._presence_changed()

    def _presence_changed(self) -> None:
        now = frozenset(self._at_pc)
        if now != self._presence_sent:
            self._presence_sent = now
            self._presence_listener(now)

    @_locked
    def set_game_lock_listener(self, fn: Callable[[str, bool], None]) -> None:
        """fn(kid, locked) runs on each change of a kid's game lock, and now for every known state
        (the reconcile after a start). It runs under the service lock, so it must only queue."""
        self._game_lock_listener = fn
        for kid, locked in list(self._game_lock.items()):
            fn(kid, locked)

    @_locked
    def dashboard_kids(self) -> list[str]:
        """The kids whose switch "On dashboard" is on, in the order they became known."""
        return [k for k in self._kids if self._store.get_setting(k, discovery.DASHBOARD_KEY) == "ON"]

    @_locked
    def dashboard_kids_off(self) -> list[str]:
        """The kids whose switch "On dashboard" is off (their kid dashboard goes)."""
        return [k for k in self._kids if self._store.get_setting(k, discovery.DASHBOARD_KEY) != "ON"]

    def _announce_dashboard(self, kid: str) -> None:
        if self._store.get_setting(kid, discovery.DASHBOARD_KEY) is None:  # the option only sets the start
            self._store.set_setting(kid, discovery.DASHBOARD_KEY, "ON" if kid in self._dashboard_first else "OFF")
        topic, payload = discovery.dashboard_entity(kid)
        self._bus.publish(topic, json.dumps(payload, sort_keys=True), retain=True)
        self._bus.publish(discovery.dashboard_topic(kid), self._store.get_setting(kid, discovery.DASHBOARD_KEY),
                          retain=True)

    def _announce(self, kid: str) -> None:
        if kid not in self._kids:
            self._kids.append(kid)
        self._announce_dashboard(kid)
        topic, payload = discovery.agents_entity(kid)
        self._bus.publish(topic, json.dumps(payload, sort_keys=True), retain=True)
        if self._store.get_setting(kid, BONUS_SINCE_KEY) is None:
            self._store.set_setting(kid, BONUS_SINCE_KEY, self._week())
        for topic, payload in discovery.entities(kid, self._lang):
            if self._advanced is None or discovery.kept(discovery.object_of(topic), self._advanced):
                self._bus.publish(topic, json.dumps(payload, sort_keys=True), retain=True)
            else:  # an advanced feature that is off: HA removes the entity
                self._bus.publish(topic, "", retain=True)
        if self._features.get("end_sessions"):
            for topic, payload in discovery.session_entities(kid):
                self._bus.publish(topic, json.dumps(payload, sort_keys=True), retain=True)
        else:  # switched off (or never on): HA removes the buttons
            for topic in discovery.session_topics(kid):
                self._bus.publish(topic, "", retain=True)
        self._announce_shots(kid)
        if self._window_on():
            topic, payload = discovery.window_entity(kid)
            self._bus.publish(topic, json.dumps(payload, sort_keys=True), retain=True)
        else:  # switched off (or never on): HA removes the sensor
            self._bus.publish(discovery.window_topic(kid), "", retain=True)
        if self._packages_feature():
            for topic, payload in discovery.package_entities(kid, self._lang):
                self._bus.publish(topic, json.dumps(payload, sort_keys=True), retain=True)
        else:  # switched off (or never on): HA removes the entities
            for topic in discovery.package_topics(kid):
                self._bus.publish(topic, "", retain=True)
        if self._messages_on():
            for topic, payload in discovery.message_entities(kid):
                self._bus.publish(topic, json.dumps(payload, sort_keys=True), retain=True)
        else:  # switched off (or never on): HA removes the entities
            for topic in discovery.message_topics(kid):
                self._bus.publish(topic, "", retain=True)
        if kid in self._phone_kids:
            for topic, payload in discovery.combined_entities(kid):
                self._bus.publish(topic, json.dumps(payload, sort_keys=True), retain=True)
        else:  # remove entities left over from when the kid had a Family Link sensor
            for topic in discovery.combined_topics(kid):
                self._bus.publish(topic, "", retain=True)
        self._announce_play_groups(kid)
        self._publish_settings(kid)
        self.republish(kid)

    def _on(self, feature: str) -> bool:
        """Whether an advanced feature is on (all are, without the setting)."""
        return self._advanced is None or bool(self._advanced.get(feature))

    def _announce_play_groups(self, kid: str) -> None:
        if not self._on("play_time"):
            for g in self._play_groups:
                self._bus.publish(discovery.play_group_topic(kid, g.slug), "", retain=True)
            return
        for topic, payload in discovery.play_group_entities(kid, self._play_groups):
            self._bus.publish(topic, json.dumps(payload, sort_keys=True), retain=True)
        slugs = [g.slug for g in self._play_groups]
        for old in json.loads(self._store.get_setting(kid, PLAY_SLUGS_KEY) or "[]"):
            if old not in slugs:  # group removed from the option: HA removes its switch
                self._bus.publish(discovery.play_group_topic(kid, old), "", retain=True)
        self._store.set_setting(kid, PLAY_SLUGS_KEY, json.dumps(slugs))

    def _play_on(self, kid: str) -> dict[str, bool]:
        """slug -> whether the kid's switch \"Play: <group>\" is on."""
        return {g.slug: (self._store.get_setting(kid, discovery.PLAY_GROUP_PREFIX + g.slug)
                         or ("ON" if g.default else "OFF")) == "ON" for g in self._play_groups}

    def _play_known(self, kid: str) -> list[str]:
        """Every mask HA ever managed for the kid, so the agents also remove masks of removed groups."""
        known = json.loads(self._store.get_setting(kid, PLAY_KNOWN_KEY) or "[]")
        own = [PLACEHOLDER_MASK] if self._play_groups else []
        new = [m for m in dict.fromkeys([*masks_of(self._play_groups), *own]) if m not in known]
        if new:
            known += new
            self._store.set_setting(kid, PLAY_KNOWN_KEY, json.dumps(known))
        return known

    @_locked
    def tick(self) -> None:
        """Call periodically: picks up week and day changes without new messages."""
        now = self._clock.now()
        self._expire(now)
        self._store.expire_unmatched(now)
        self._close_undo(now.date())
        for kid in self._kids:
            self._expire_packages(kid, now)
            self._settle(kid, now.date())
            live = sorted(h for h, k in self._at_pc if k == kid and h not in self._offline)
            if live:  # still at the PC after midnight: no new login report comes
                self._ask_unlock(kid, live[0])
            self._store.set_setting(kid, f"snap:{week_key(now.date())}", json.dumps(
                {k: v for k in SNAPSHOT_KEYS if (v := self._store.get_setting(kid, k)) is not None}))
            self._publish(kid, force=False)

    # --- bonus account ----------------------------------------------------------

    @_locked
    def book(self, kid: str, minutes: int, kind: str, reason: str, by: str) -> int:
        """Book signed minutes onto the bonus account; returns the new balance in minutes."""
        if self._store.bonus_balance_s(kid) + minutes * 60 < 0:
            raise ValueError("bonus balance would go below 0")
        self._store.add_booking(kid, self._clock.now().isoformat(timespec="seconds"), minutes * 60, kind,
                                reason, by)
        self._publish(kid, force=False)
        return self._store.bonus_balance_s(kid) // 60

    @_locked
    def redeem(self, kid: str, minutes: int, by: str) -> int:
        """Redeem bonus as play time today (play and total limits rise); returns granted minutes."""
        granted = min(minutes, self._store.bonus_balance_s(kid) // 60)
        if granted <= 0:
            return 0
        now = self._clock.now()
        self._store.add_booking(kid, now.isoformat(timespec="seconds"), -granted * 60, "redeem", "", by)
        self._add_play(kid, granted * 60)
        self._store.add_redeemed_s(kid, now.date().isoformat(), granted * 60)
        self._bump_rev(kid)
        self._publish(kid, force=False)
        return granted

    # --- requests -------------------------------------------------------------

    def _t(self, key: str, **kw: object) -> str:
        return bonus.text(self._lang, key, **kw)

    def _on_bonus_set(self, kid: str, key: str, payload: str) -> None:
        if key in ("request_approve", "request_deny"):
            r = self._store.latest_request(kid)
            if not r or r["state"] != "pending":
                log.info("%s: %s, but no request is open", kid, key)
                return
            minutes = (None if key == "request_deny" else
                       0 if r["kind"] == "unlock" else bonus.offered_amounts(r["minutes"])[0])
            log.info("%s: request %s %s in Home Assistant", kid, r["id"], self._decide_request(r["id"], minutes, "Home Assistant"))
            return
        if key == "request_kind":
            kind = discovery.request_kind(payload)
            if kind:
                self._store.set_setting(kid, key, kind)
        elif key in ("request_minutes", "direct_minutes"):
            try:
                value = float(payload)
                # the kid's slider sends hours, the parents' box minutes
                minutes = round(value * 60) if key == "request_minutes" else int(value)
            except (ValueError, OverflowError):
                log.warning("ignoring %s %r", key, payload)
            else:
                self._store.set_setting(kid, key, str(minutes))
        elif key in ("request_reason", "direct_reason"):
            self._store.set_setting(kid, key, payload.strip()[:discovery.REASON_MAX])
        elif key == "request_send":
            self._send_request(kid)
        elif key == "request_withdraw":
            r = self._store.open_request(kid, "unlock") or self._store.open_request(kid)
            if r:
                self._store.set_request_state(r["id"], "withdrawn")
                self._queue_edit(r["id"], self._t("msg_withdrawn", kid=kid))
        elif key == "bonus_revoke":
            today = self._clock.now().date().isoformat()
            for rid in self._undo_open(kid):
                r = self._store.get_request(rid)
                if r and r["state"] == "approved" and r["created"][:10] == today:
                    self._revoke(r, self._t("by_card"))
        elif key in ("bonus_book", "bonus_deduct"):
            minutes = self._int_setting(kid, "direct_minutes", 30)
            if not discovery.DIRECT_MIN <= minutes <= discovery.DIRECT_MAX:
                return
            sign, kind = (1, "direct") if key == "bonus_book" else (-1, "deduct")
            try:
                self.book(kid, sign * minutes, kind, self._store.get_setting(kid, "direct_reason", "") or "",
                          "parent")
            except ValueError:
                log.warning("not deducting %s min from %s: not enough bonus", minutes, kid)

    def _request_kind(self, kid: str) -> str:
        return discovery.request_kind(self._store.get_setting(kid, "request_kind") or "") or "redeem"

    def _int_setting(self, kid: str, key: str, default: int) -> int:
        try:
            return int(self._store.get_setting(kid, key, str(default)) or default)
        except ValueError:
            return default

    def _refuse(self, kid: str, key: str, **kw: object) -> None:
        self._store.set_setting(kid, "request_note", self._t(key, **kw))

    def _send_request(self, kid: str) -> None:
        kind = self._request_kind(kid)
        minutes = self._int_setting(kid, "request_minutes", 30)
        reason = self._store.get_setting(kid, "request_reason", "") or ""
        balance = self._store.bonus_balance_s(kid) // 60
        now = self._clock.now()
        if not self._parents:
            return self._refuse(kid, "refused_parents")
        if not self._on("day_unlock" if kind == "unlock" else "bonus"):
            log.info("%s: %s request refused, its feature is off", kid, kind)
            return
        locked = self._snapshot(kid, now.date()).locked
        if kind == "unlock":
            if not locked:
                return self._refuse(kid, "refused_unlocked")
            if not self._store.open_request(kid, "unlock"):
                self._add_unlock_request(kid, "")
            return
        if locked:
            return self._refuse(kid, "refused_locked")
        if any(self._store.open_request(kid, k) for k in _REQUEST_KINDS):  # the sensor shows the open one
            return
        if (not discovery.REQUEST_MIN <= minutes <= discovery.REQUEST_MAX) or minutes % discovery.REQUEST_STEP:
            return self._refuse(kid, "refused_minutes")
        if kind == "credit" and not reason:
            return self._refuse(kid, "refused_reason")
        if kind == "redeem" and minutes > balance:
            return self._refuse(kid, "refused_balance", balance=balance)
        if kind == "redeem" and not self._snapshot(kid, now.date()).play_limited:
            return self._refuse(kid, "refused_play")
        if kind == "credit":
            expires = now + timedelta(days=7)
        else:
            expires = datetime.combine(now.date() + timedelta(days=1), datetime.min.time())
        rid = self._store.add_request(kid, kind, minutes, reason, now.isoformat(timespec="seconds"),
                                      expires.isoformat(timespec="seconds"))
        self._store.set_setting(kid, "request_note", "")
        self._queue_send(self._store.get_request(rid))

    def _add_unlock_request(self, kid: str, host: str) -> None:
        """Unlock request: no minutes; `reason` holds the login host of the automatic one ("" if the kid asked)."""
        now = self._clock.now()
        expires = datetime.combine(now.date() + timedelta(days=1), datetime.min.time())
        rid = self._store.add_request(kid, "unlock", 0, host, now.isoformat(timespec="seconds"),
                                      expires.isoformat(timespec="seconds"))
        self._store.set_setting(kid, "request_note", "")
        self._queue_send(self._store.get_request(rid))

    def _ask_unlock(self, kid: str, host: str) -> None:
        """The kid is logged in on `host`: on a locked day, ask the parents once (spec: day unlock)."""
        today = self._clock.now().date()
        if not self._parents or self._store.get_setting(kid, UNLOCK_ASKED_KEY) == today.isoformat():
            return
        if not self._snapshot(kid, today).locked:
            return
        self._store.set_setting(kid, UNLOCK_ASKED_KEY, today.isoformat())
        if not self._store.open_request(kid, "unlock"):
            self._add_unlock_request(kid, host)

    def _settle_unlock(self, kid: str, by: str) -> None:
        """Day unlocked: an open unlock request counts as approved by `by`."""
        r = self._store.open_request(kid, "unlock")
        if r:
            self._store.set_request_state(r["id"], "approved", by, 0)
            self._queue_edit(r["id"], self._t("msg_unlocked", by=by))

    def _ask_text(self, r: dict, balance: bool) -> str:
        kid = r["kid"]
        if r["kind"] == "unlock":
            return (self._t("ask_unlock_login", kid=kid, host=r["reason"]) if r["reason"]
                    else self._t("ask_unlock", kid=kid))
        text = self._t("ask", kid=kid, kind=discovery.REQUEST_KIND_LABELS[self._lang][r["kind"]],
                       minutes=r["minutes"])
        if balance and r["kind"] in ("credit", "redeem"):  # the reserve matters only when it changes
            text += self._t("ask_balance", balance=self._store.bonus_balance_s(kid) // 60)
        if r["reason"]:
            text += f"\n„{r['reason']}“"
        return text

    def _queue_edit(self, rid: int, outcome: str, undo: bool = False) -> None:
        """Decided, expired or withdrawn: the request, the outcome, then a separator line, so a
        glance at the chat tells settled messages from a new open request (which has ✅/❌ buttons).
        undo: today's approval keeps one "Revoke" button until midnight."""
        r = self._store.get_request(rid)
        text = f"{self._ask_text(r, balance=False)}\n\n{outcome}\n{bonus.SEPARATOR}"
        item: dict = {"op": "edit", "request_id": rid, "text": text}
        if undo:
            item["buttons"] = [(self._t("btn_undo"), f"{bonus.CALLBACK_PREFIX} {rid} {bonus.UNDO}")]
        self.outbox.put(item)

    # --- revoke today's approval --------------------------------------------------------------

    def _undo_open(self, kid: str) -> list[int]:
        """Approved requests whose Telegram message still shows the Revoke button."""
        return json.loads(self._store.get_setting(kid, "undo_open") or "[]")

    def _set_undo_open(self, kid: str, rids: list[int]) -> None:
        self._store.set_setting(kid, "undo_open", json.dumps(rids))

    def _revoke(self, r: dict, by: str) -> int:
        """Take back the unused part of an approval of today; returns the minutes taken back."""
        kid, rid = r["kid"], r["id"]
        today = self._clock.now().date()
        s = self._snapshot(kid, today)
        granted = (r["granted_min"] or 0) * 60
        if r["kind"] == "learn":
            back = min(granted, max(0, s.eff)) if s.limited else granted
            back = back // 60 * 60
            self._store.add_learn_s(kid, today.isoformat(), -back)
        else:  # redeem: like the nightly return, the unused part goes back into the reserve
            back = bonus.return_s(granted, s.play_rem if s.play_limited else None) // 60 * 60
            if back > 0:
                self._store.add_booking(kid, self._clock.now().isoformat(timespec="seconds"), back, "revoke", "",
                                        by)
                self._add_play(kid, -back)
                self._store.add_redeemed_s(kid, today.isoformat(), -back)
        approved = self._t("msg_approved", minutes=r["granted_min"], by=r["decided_by"])
        self._store.set_request_state(rid, "revoked", by, back // 60)
        self._set_undo_open(kid, [x for x in self._undo_open(kid) if x != rid])
        self._queue_edit(rid, f"{approved}\n{self._t('msg_revoked', minutes=back // 60, by=by)}")
        self._bump_rev(kid)
        self._publish(kid, force=False)
        return back // 60

    def _close_undo(self, today: date) -> None:
        """At the day change: approvals of earlier days lose their Revoke button."""
        for kid in self._kids:
            keep = []
            for rid in self._undo_open(kid):
                r = self._store.get_request(rid)
                if r and r["state"] == "approved" and r["created"][:10] < today.isoformat():
                    self._queue_edit(rid, self._t("msg_approved", minutes=r["granted_min"], by=r["decided_by"]))
                elif r and r["state"] == "approved":
                    keep.append(rid)
            if keep != self._undo_open(kid):
                self._set_undo_open(kid, keep)

    def _queue_send(self, r: dict) -> None:
        text = self._ask_text(r, balance=True)
        if r["kind"] == "unlock":
            buttons = [("✅", bonus.callback_data(r["id"], 0))]
        else:
            buttons = [(f"✅ {m}", bonus.callback_data(r["id"], m)) for m in bonus.offered_amounts(r["minutes"])]
        buttons.append(("❌", bonus.callback_data(r["id"], None)))
        self.outbox.put({"op": "send", "request_id": r["id"], "text": text, "buttons": buttons})

    def _expire(self, now: datetime) -> None:
        for r in self._store.pending_requests():
            if r["expires"] <= now.isoformat(timespec="seconds"):
                self._store.set_request_state(r["id"], "expired")
                self._queue_edit(r["id"], self._t("msg_expired"))

    def _request_pending(self, kid: str) -> bool:
        r = self._store.latest_request(kid)
        return bool(r and r["state"] == "pending")

    def _request_text(self, kid: str) -> str:
        note = self._store.get_setting(kid, "request_note", "") or ""
        if note:
            return note
        r = self._store.latest_request(kid)
        if not r:
            return self._t("none")
        if r["kind"] == "unlock" and r["state"] == "revoked":
            return self._t("relocked", by=r["decided_by"])
        if r["kind"] == "unlock" and r["state"] in ("pending", "approved"):
            return self._t("pending_unlock") if r["state"] == "pending" else self._t("unlocked", by=r["decided_by"])
        if r["state"] == "pending":
            return self._t("pending", kind=discovery.REQUEST_KIND_LABELS[self._lang][r["kind"]],
                           minutes=r["minutes"])
        if r["state"] == "approved":
            return self._t("approved", minutes=r["granted_min"], by=r["decided_by"])
        if r["state"] == "revoked":
            return self._t("revoked", minutes=r["granted_min"], by=r["decided_by"])
        if r["state"] == "rejected":
            return self._t("no_balance") if r["decided_by"] is None else self._t("rejected", by=r["decided_by"])
        return self._t(r["state"])

    @_locked
    def on_callback(self, user_id: object, data: object) -> str | None:
        """A Telegram button press (HA event `telegram_callback`); returns the answer text, None if not ours."""
        parsed = bonus.parse_callback(data)
        if parsed is None:
            return None
        rid, minutes = parsed
        try:
            name = self._parents.get(int(user_id))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            name = None
        if name is None:
            log.warning("ignoring Telegram answer from user %r: not a configured parent", user_id)
            return self._t("ans_not_allowed")
        return self._decide_request(rid, minutes, name)

    def _decide_request(self, rid: int, minutes: int | None, name: str) -> str:
        """A parent's answer to request `rid`: minutes granted (0 for an unlock), None for no, UNDO."""
        r = self._store.get_request(rid)
        if r is None:
            return self._t("ans_invalid")
        if minutes == bonus.UNDO:
            if r["state"] == "revoked":
                return self._t("ans_already_revoked")
            if r["state"] != "approved" or r["kind"] not in ("learn", "redeem"):
                return self._t("ans_invalid")
            if r["created"][:10] != self._clock.now().date().isoformat():
                return self._t("ans_too_late")
            return self._t("ans_revoked", minutes=self._revoke(r, name))
        if r["state"] == "pending" and r["expires"] <= self._clock.now().isoformat(timespec="seconds"):
            self._expire(self._clock.now())
            r = self._store.get_request(rid)
        if r["state"] != "pending":
            return self._t({"expired": "ans_expired", "withdrawn": "ans_withdrawn"}.get(r["state"], "ans_decided"))
        kid = r["kid"]
        if minutes is None:
            self._store.set_request_state(rid, "rejected", name)
            self._queue_edit(rid, self._t("msg_rejected", by=name))
            self._publish(kid, force=False)
            return self._t("ans_no")
        if r["kind"] == "unlock":
            if minutes != 0:
                return self._t("ans_invalid")
            self._store.set_setting(kid, UNLOCKED_DAY_KEY, self._clock.now().date().isoformat())
            self._settle_unlock(kid, name)
            self._bump_rev(kid)
            self._publish(kid, force=False)
            return self._t("ans_unlocked")
        if minutes not in bonus.offered_amounts(r["minutes"]):
            return self._t("ans_invalid")
        if r["kind"] == "redeem":
            minutes = self.redeem(kid, minutes, name)
            if minutes <= 0:
                self._store.set_request_state(rid, "rejected")  # decided_by None: no bonus left
                self._queue_edit(rid, self._t("msg_no_balance"))
                self._publish(kid, force=False)
                return self._t("ans_no")
        elif r["kind"] == "credit":
            self.book(kid, minutes, "credit", r["reason"], name)
        else:
            self.grant_learning(kid, minutes)
        self._store.set_request_state(rid, "approved", name, minutes)
        undo = r["kind"] in ("learn", "redeem")  # today's approvals can be taken back until midnight
        if undo:
            self._set_undo_open(kid, self._undo_open(kid) + [rid])
        self._queue_edit(rid, self._t("msg_approved", minutes=minutes, by=name), undo=undo)
        self._publish(kid, force=False)
        return self._t("ans_ok", minutes=minutes)

    @_locked
    def request_messages(self, request_id: int) -> list[tuple[int, int]]:
        return self._store.request_messages(request_id)

    @_locked
    def record_message(self, request_id: int, chat_id: int, message_id: int) -> None:
        self._store.add_request_message(request_id, chat_id, message_id)

    @_locked
    def mark_notified(self, request_id: int) -> None:
        self._store.mark_notified(request_id)

    def _settle(self, kid: str, today: date) -> None:
        """Nightly return of unused redeemed bonus, then the rollover of the last completed week."""
        now = self._clock.now().isoformat(timespec="seconds")
        for d, redeemed in sorted(self._store.redeemed_days(kid).items()):
            if d >= today.isoformat() or self._store.returned(kid, d):
                continue
            s = self._snapshot(kid, date.fromisoformat(d))
            back = bonus.return_s(redeemed, s.play_rem if s.play_limited else None)
            if back > 0:
                self._store.add_booking(kid, now, back, "return", "unused", "tk-budget")
                self._store.add_play_adjustment_s(kid, week_key(date.fromisoformat(d)), -back)
                self._store.add_adjustment_s(kid, week_key(date.fromisoformat(d)), -back)
            self._store.mark_returned(kid, d, back)
        sunday = today - timedelta(days=today.weekday() + 1)
        week = week_key(sunday)
        since = self._store.get_setting(kid, BONUS_SINCE_KEY) or week
        if week < since or self._store.rolled(kid, week):
            return
        raw = self._store.get_setting(kid, f"snap:{week}")
        settings = json.loads(raw) if raw else None
        s = self._snapshot(kid, sunday, settings)
        rolled = 0
        if s.play_week_switch and not s.play_week_paused:
            total = None
            if s.week_lim.active:  # unused learning of that Sunday is no room for play
                total = s.week_lim.allowance_s - s.learn_today_s + min(s.learn_today_s, s.today_s)
            rolled = bonus.rollover_s(s.play_week_lim.allowance_s, s.play_week_s, total)
        if rolled > 0:
            self._store.add_booking(kid, now, rolled, "rollover", week, "tk-budget")
            self.outbox.put({"op": "info", "text": bonus.text(
                self._lang, "rollover", kid=kid, minutes=rolled // 60, week=week,
                balance=self._store.bonus_balance_s(kid) // 60)})
        self._store.mark_rolled(kid, week, rolled)

    @_locked
    def republish(self, kid: str) -> None:
        self._publish(kid, force=True)

    @_locked
    def set_phone_minutes(self, kid: str, minutes: float) -> None:
        """Record today's phone screen time (Family Link, minutes over all devices)."""
        if kid not in self._phone_kids or kid not in self._kids:
            return
        now = self._clock.now()
        day = now.date().isoformat()
        yesterday = (now.date() - timedelta(days=1)).isoformat()
        s = int(round(minutes * 60))
        if "_familylink" not in self._store.daily_totals(kid, day):
            # The sensor resets at its first refresh after midnight; until then it still shows yesterday.
            prev = self._store.daily_totals(kid, yesterday).get("_familylink")
            if prev is not None and s >= prev and (now.hour, now.minute) < (0, 15):
                return
        self._store.record_daily(kid, day, "_familylink", s)
        self._publish(kid, force=False)

    # --- handlers -------------------------------------------------------------

    @_locked
    def _on_usage(self, topic: str, payload: str) -> None:
        parsed = topics.parse_usage_topic(topic)
        if parsed is None or not discovery.valid_kid(parsed[1]):
            return
        host, kid = parsed
        try:
            u = Usage.from_json(payload)
        except ValueError as e:
            log.warning("ignoring malformed usage on %s: %s", topic, e)
            return
        if u.week != self._week():
            log.info("ignoring usage for %s on %s (current week %s)", u.week, topic, self._week())
            return
        if kid not in self._kids:
            log.info("new kid %s (first reported by %s)", kid, host)
            self._store.add_kid(kid)
            if (self._store.get_setting(kid, discovery.LIMIT_KEY) is None
                    and self._store.get_setting(kid, "weekly_total_min") is not None):
                self._store.set_setting(kid, discovery.LIMIT_KEY, "ON")  # kid limited before 0.3.0
            self._announce(kid)
        u = self._capped_usage(host, kid, u)
        self._ledger.update(host, kid, u.week, u.total_s, u.day, u.total_day_s)
        self._store.save_usage(kid, host, u.week, u.total_s)
        self._store.record_daily(kid, u.day, host, u.total_day_s)
        self._play_ledger.update(host, kid, u.week, u.play_s, u.day, u.play_day_s)
        self._store.save_play_usage(kid, host, u.week, u.play_s)
        self._store.record_play_daily(kid, u.day, host, u.play_day_s)
        self._publish(kid, force=False)

    def _capped_usage(self, host: str, kid: str, u: Usage) -> Usage:
        """`u` with each total at most the time passed in its day or week (plus clock skew): a PC can
        not use more, and a counting error kept by MAX would lock the kid out until the day ends."""
        now = self._clock.now()
        try:
            day_start = datetime.fromisoformat(u.day)
        except ValueError:
            return u
        week_start = datetime.combine(now.date() - timedelta(days=now.weekday()), datetime.min.time())

        def passed(start: datetime, length_s: int) -> int:
            return min(length_s, max(0, int((now - start).total_seconds()) + self.CLOCK_SKEW_S))

        day_max, week_max = passed(day_start, 86400), passed(week_start, 7 * 86400)
        capped = Usage(week=u.week, total_s=min(u.total_s, week_max), day=u.day,
                       total_day_s=min(u.total_day_s, day_max), play_s=min(u.play_s, week_max),
                       play_day_s=min(u.play_day_s, day_max))
        if capped != u:
            log.warning("usage of %s on %s is more than the time passed (week %d s, day %s %d s): counting "
                        "week %d s, day %d s", kid, host, u.total_s, u.day, u.total_day_s, capped.total_s,
                        capped.total_day_s)
        return capped

    @_locked
    def _on_live_sessions(self, topic: str, payload: str) -> None:
        """A live sessions report (after `_on_sessions` stored it): ask on a locked day if the kid is at the PC."""
        parsed = topics.parse_sessions_topic(topic)
        if parsed is None or parsed[1] not in self._kids or parsed not in self._sessions:
            return
        s = self._sessions[parsed]
        if s.count > s.locked and parsed[0] not in self._offline:
            self._at_pc.add(parsed)
            self._ask_unlock(parsed[1], parsed[0])
        else:
            self._at_pc.discard(parsed)
        self._presence_changed()

    @_locked
    def _on_unmatched(self, topic: str, payload: str) -> None:
        """Game-like programs of a kid that run while no PlayTime activity runs (only with Play time on)."""
        parsed = topics.parse_unmatched_topic(topic)
        if parsed is None or parsed[1] not in self._kids or not self._on("play_time"):
            return
        host, kid = parsed
        try:
            items = decode_programs(Unmatched.from_json(payload).programs)
        except ValueError as e:
            log.warning("ignoring malformed unmatched report on %s: %s", topic, e)
            return
        now = self._clock.now()
        if items:
            self._store.record_unmatched(kid, host, items, now)
        ignored = self._store.ignored_unmatched(kid) if items else set()
        live = [n for e, n in items if e not in ignored]  # ignored programs keep the sensor off
        if live:
            self._unmatched_live[(host, kid)] = (now, live)
        else:
            self._unmatched_live.pop((host, kid), None)
        self._publish(kid, force=False)

    def _unmatched_now(self, kid: str) -> list[str]:
        """`name (host)` of the programs reported for the kid in the last UNMATCHED_FRESH_S seconds."""
        now = self._clock.now()
        return [f"{n} ({h})" for (h, k), (t, names) in sorted(self._unmatched_live.items())
                if k == kid and (now - t).total_seconds() <= UNMATCHED_FRESH_S for n in names]

    @_locked
    def switch_play_group(self, kid: str, slug: str) -> None:
        """Switch "Play: <group>" on for the kid, as HA's switch would (settings page)."""
        self._on_set(discovery.set_topic(kid, discovery.PLAY_GROUP_PREFIX + slug), "ON")

    def _on_sessions(self, topic: str, payload: str) -> None:
        parsed = topics.parse_sessions_topic(topic)
        if parsed is None:
            return
        host, kid = parsed
        if kid not in self._kids:
            return  # kids are learned from usage reports only
        try:
            self._sessions[(host, kid)] = Sessions.from_json(payload)
        except ValueError as e:
            log.warning("ignoring malformed sessions on %s: %s", topic, e)
            return
        self._sess_at[(host, kid)] = self._clock.now()
        if self._shots_on() and self._hosts_of(kid) != self._shot_hosts.get(kid):
            self._announce_shots(kid)  # a new PC for the select
        self._publish(kid, force=False)

    @_locked
    def _on_version(self, topic: str, payload: str) -> None:
        host = topics.parse_version_topic(topic)
        if host is None:
            return
        self._versions[host] = payload.strip()[:32] or None
        for kid in self._kids:
            if host in self._agent_hosts(kid):
                self._publish(kid, force=False)

    def _agent_hosts(self, kid: str) -> list[str]:
        """The PCs the kid used this week or is logged in on now (every agent reports every timekpr
        account, so PCs where the account only exists, and old PCs, are left out)."""
        used = {h for h, s in self._ledger.week_by_host(kid, self._week()).items() if s > 0}
        now = {h for (h, k), s in self._sessions.items() if k == kid and s.count > 0 and h not in self._offline}
        return sorted(used | now)

    def _agents(self, kid: str) -> dict[str, str | None]:
        return {h: self._versions.get(h) for h in self._agent_hosts(kid)}

    @_locked
    def _on_status(self, topic: str, payload: str) -> None:
        # Retained replay order is random, so a stale sessions report may arrive after "offline":
        # reports are kept, but an offline host's count as 0 until it is online again.
        host = topics.parse_status_topic(topic)
        if host is None or payload not in ("online", "offline"):
            return
        if payload == "offline":
            self._offline.add(host)
            self._at_pc = {(h, k) for h, k in self._at_pc if h != host}
            self._presence_changed()
        else:
            self._offline.discard(host)
        for kid in {k for h, k in self._sessions if h == host}:
            self._publish(kid, force=False)

    @_locked
    def _on_cmd(self, topic: str, payload: str) -> None:
        kid = topic.split("/")[1]
        if kid not in self._kids:
            return
        try:
            c = Cmd.from_json(payload)
        except ValueError as e:
            log.warning("ignoring malformed cmd on %s: %s", topic, e)
            return
        if c.op == "adjust_total":
            if c.minutes > 0:
                self._forgive(kid, _TOTAL_LIMITS)
            self._store.add_adjustment_s(kid, self._week(), c.minutes * 60)
            self._store.add_day_adjustment_s(kid, self._clock.now().date().isoformat(), c.minutes * 60)
        elif c.op == "adjust_play":
            if not self._on("play_time"):
                log.info("%s: play time is off, ignoring %s", kid, c.op)
                return
            self._add_play(kid, c.minutes * 60)
        elif c.op == "screenshot":
            if not self._shots_on():
                log.info("%s: screenshot ignored, experimental screenshot is off", kid)
            else:
                self._take_shot(kid)
            return
        elif c.op in ("end_inactive", "logout"):
            if not self._features.get("end_sessions"):
                log.info("%s: %s ignored, experimental end_sessions is off", kid, c.op)
                return
            ts = self._clock.now().isoformat(timespec="seconds")
            self._bus.publish(topics.action(kid), Action(op=c.op, ts=ts).to_json(), retain=False)
            return
        self._bump_rev(kid)
        self._publish(kid, force=False)

    @_locked
    def _on_set(self, topic: str, payload: str) -> None:
        parts = topic.split("/")
        kid, key = parts[1], parts[3]
        if kid not in self._kids:
            return
        if self._advanced is not None and not discovery.kept(key, self._advanced):
            log.info("%s: %s belongs to an advanced feature that is off; ignored", kid, key)
            return
        if key == "game_lock_active":  # tk-budget's own: nothing for the PCs, so no new revision
            if payload in ("ON", "OFF"):
                self._store.set_setting(kid, key, payload)
                self._publish(kid, force=False)
            return
        if key == "screenshot_host":
            if self._shots_on() and payload in self._hosts_of(kid):
                self._shot_host[kid] = payload
                self._shot_status(kid, payload, "")
            return
        if key in discovery.BONUS_SET_KEYS:
            self._on_bonus_set(kid, key, payload)
            self._publish(kid, force=False)
            return
        if key in ("packages", "packages_duration"):
            if self._packages_feature():
                self._on_packages_set(kid, key, payload)
            return
        if key in discovery.PLAY_CONTROLS:
            if key == "play_duration":
                labels = discovery.PLAY_DURATIONS.get(self._lang, discovery.PLAY_DURATIONS["en"])
                minutes = next((m for m, label in labels.items() if label == payload), None)
                if minutes is None:
                    log.warning("ignoring play_duration %r", payload)
                    return
                self._store.set_setting(kid, "play_duration", str(minutes))
            elif key == "play_start":
                self._play_start(kid)
            else:
                self._play_stop(kid)
            self._publish(kid, force=False)
            return
        if key in ("message", "message_send"):
            if self._messages_on():
                if key == "message":
                    self._store.set_setting(kid, "message", payload.strip()[:discovery.MESSAGE_MAX])
                else:
                    self._send_message(kid)
                self._publish(kid, force=False)
            return
        if key == "weekly_total_min":
            try:
                minutes = int(float(payload))
            except ValueError:
                log.warning("ignoring weekly_total_min %r", payload)
                return
            minutes = max(0, min(discovery.MAX_WEEKLY_MIN, minutes))
            self._store.set_setting(kid, key, str(minutes))
        elif key == "time_up_action":
            if payload not in discovery.TIME_UP_ACTIONS:
                log.warning("ignoring time_up_action %r", payload)
                return
            self._store.set_setting(kid, key, payload)
        elif key == "daily_total_min":
            try:
                minutes = int(float(payload))
            except ValueError:
                log.warning("ignoring daily_total_min %r", payload)
                return
            minutes = max(0, min(discovery.MAX_DAILY_MIN, minutes))
            self._store.set_setting(kid, key, str(minutes))
        elif key in ("weekly_play_min", "daily_play_min"):
            try:
                minutes = int(float(payload))
            except ValueError:
                log.warning("ignoring %s %r", key, payload)
                return
            top = discovery.MAX_WEEKLY_MIN if key == "weekly_play_min" else discovery.MAX_DAILY_MIN
            self._store.set_setting(kid, key, str(max(0, min(top, minutes))))
        elif key == "combined_total_min" and kid in self._phone_kids:
            try:
                minutes = int(float(payload))
            except ValueError:
                log.warning("ignoring combined_total_min %r", payload)
                return
            minutes = max(0, min(discovery.MAX_DAILY_MIN, minutes))
            self._store.set_setting(kid, key, str(minutes))
        elif key == discovery.DAY_UNLOCK_KEY:
            if payload not in ("ON", "OFF"):
                log.warning("ignoring %s %r", key, payload)
                return
            if payload == "ON" and self._store.get_setting(kid, key) != "ON":
                # switched on during a day: that day stays open, the gate starts tomorrow
                self._store.set_setting(kid, UNLOCKED_DAY_KEY, self._clock.now().date().isoformat())
            self._store.set_setting(kid, key, payload)
        elif key == "unlock_day":
            self._store.set_setting(kid, UNLOCKED_DAY_KEY, self._clock.now().date().isoformat())
            self._settle_unlock(kid, "Home Assistant")
        elif key == "relock_day":
            self._relock_day(kid, "Home Assistant")
        elif key == discovery.FREE_MIN_KEY:
            try:
                minutes = int(float(payload))
            except ValueError:
                log.warning("ignoring %s %r", key, payload)
                return
            self._store.set_setting(kid, key, str(max(0, min(discovery.MAX_FREE_MIN, minutes))))
        elif key == discovery.DASHBOARD_KEY:
            if payload not in ("ON", "OFF"):
                log.warning("ignoring %s %r", key, payload)
                return
            self._store.set_setting(kid, key, payload)
            self._bus.publish(discovery.dashboard_topic(kid), payload, retain=True)
            self._dashboard_listener()
            return  # the dashboard only: no rev bump, nothing for the agents
        elif key in discovery.WEEK_MODE_KEYS:
            if payload not in discovery.WEEK_MODES:
                log.warning("ignoring %s %r", key, payload)
                return
            switch_key, paused_key = discovery.WEEK_MODE_KEYS[key]
            self._store.set_setting(kid, switch_key, "OFF" if payload == "off" else "ON")
            self._store.set_setting(kid, paused_key, self._week() if payload == "off this week" else "")
        elif key in (discovery.WEEK_PAUSED_KEY, discovery.PLAY_WEEK_PAUSED_KEY):
            if payload not in ("ON", "OFF"):
                log.warning("ignoring %s %r", key, payload)
                return
            # stores the week it applies to: from the next week on the weekly limit binds again
            self._store.set_setting(kid, key, self._week() if payload == "ON" else "")
        elif key in (discovery.LIMIT_KEY, discovery.DAILY_KEY, discovery.PLAY_WEEK_KEY,
                     discovery.PLAY_DAY_KEY) or (
                key == discovery.COMBINED_KEY and kid in self._phone_kids):
            if payload not in ("ON", "OFF"):
                log.warning("ignoring %s %r", key, payload)
                return
            self._store.set_setting(kid, key, payload)
        elif (key.startswith(discovery.PLAY_GROUP_PREFIX)
              and key[len(discovery.PLAY_GROUP_PREFIX):] in {g.slug for g in self._play_groups}):
            if payload not in ("ON", "OFF"):
                log.warning("ignoring %s %r", key, payload)
                return
            self._store.set_setting(kid, key, payload)
        else:
            return
        self._bump_rev(kid)  # every accepted input, even an unchanged value: agents apply at once
        if key == "time_up_action" or key.startswith(discovery.PLAY_GROUP_PREFIX):
            self._publish_settings(kid)
        self._publish(kid, force=False)

    @_locked
    def _on_applied(self, topic: str, payload: str) -> None:
        parsed = topics.parse_applied_topic(topic)
        if parsed is None:
            return
        host, kid = parsed
        if kid not in self._kids:
            return
        try:
            self._acked[(host, kid)] = Applied.from_json(payload).rev
        except ValueError as e:
            log.warning("ignoring malformed ack on %s: %s", topic, e)
            return
        self._publish(kid, force=False)

    @_locked
    def connect_url(self, kid: str, host: str) -> str | None:
        """Remote-connect URL the agent published for a logged-in kid on an online host, else None."""
        s = self._sessions.get((host, kid))
        if not self._remote_on() or s is None or host in self._offline or s.count == 0 or not s.connect:
            return None
        return s.connect

    # --- screenshots (option experimental.screenshot) -------------------------------------------

    def _window_on(self) -> bool:
        return bool(self._features.get("window_title"))

    # --- remove a kid (page "Screen time settings") ---------------------------------------------------

    def _kid_discovery_topics(self, kid: str) -> list[str]:
        """Every discovery topic tk-budget may have announced for the kid, whatever the options are now."""
        out = [t for t, _ in discovery.entities(kid, self._lang)]
        out += discovery.session_topics(kid) + discovery.screenshot_topics(kid) + discovery.combined_topics(kid)
        out += discovery.message_topics(kid) + discovery.package_topics(kid) + [discovery.window_topic(kid)]
        out += [discovery.dashboard_entity(kid)[0], discovery.agents_entity(kid)[0]]
        slugs = {g.slug for g in self._play_groups} | set(json.loads(self._store.get_setting(kid, PLAY_SLUGS_KEY) or "[]"))
        out += [discovery.play_group_topic(kid, s) for s in sorted(slugs)]
        return list(dict.fromkeys(out))

    @_locked
    def remove_kid(self, kid: str) -> None:
        """Forget a kid: its entities in HA, every retained message about it (also the PCs' reports,
        else the next start would bring it back) and its data. A PC that still has the kid as a
        timekpr user brings it back with its next report."""
        hosts = set(self._store.hosts_of(kid)) | {h for h, k in self._sessions if k == kid}
        for topic in self._kid_discovery_topics(kid):
            self._bus.publish(topic, "", retain=True)
        for topic in (topics.remaining(kid), topics.settings(kid), discovery.state_topic(kid),
                      discovery.dashboard_topic(kid)):
            self._bus.publish(topic, "", retain=True)
        for host in sorted(hosts):
            for topic in (topics.usage(host, kid), topics.sessions(host, kid), topics.applied(host, kid)):
                self._bus.publish(topic, "", retain=True)
        self._store.delete_kid(kid)
        if kid in self._kids:
            self._kids.remove(kid)
        for key in [k for k in self._sessions if k[1] == kid]:
            del self._sessions[key]
        self._at_pc = {(h, k) for h, k in self._at_pc if k != kid}
        self._presence_changed()
        self._last.pop(kid, None)
        log.info("removed kid %s (PCs: %s)", kid, ", ".join(sorted(hosts)) or "none")

    # --- package management (option experimental.package_manager) -------------------------------------

    def _packages_feature(self) -> bool:
        return bool(self._features.get("package_manager"))

    def _packages(self, kid: str) -> tuple[bool, int]:
        """(switch on, end in epoch seconds or 0 = no end) as stored; off while the option is off."""
        if not self._packages_feature() or self._store.get_setting(kid, "packages") != "ON":
            return False, 0
        return True, self._int_setting(kid, "packages_until", 0)

    def _package_duration(self, kid: str) -> str:
        d = self._store.get_setting(kid, "packages_duration")
        return d if d in discovery.PACKAGE_DURATIONS else discovery.PACKAGE_DURATION_DEFAULT

    def _package_end(self, kid: str) -> int:
        now, d = self._clock.now(), self._package_duration(kid)
        if d == "unlimited":
            return 0
        if d == "midnight":
            end = datetime.combine(now.date() + timedelta(days=1), datetime.min.time())
        else:
            end = now + timedelta(hours=int(d.removesuffix("h")))
        return int(end.timestamp())

    def _on_packages_set(self, kid: str, key: str, payload: str) -> None:
        if key == "packages":
            if payload not in ("ON", "OFF"):
                log.warning("ignoring packages %r", payload)
                return
            if payload == "ON":
                self._store.set_setting(kid, "packages_until", str(self._package_end(kid)))
            self._store.set_setting(kid, "packages", payload)
        else:
            d = discovery.package_duration(payload)
            if d is None:
                log.warning("ignoring packages_duration %r", payload)
                return
            self._store.set_setting(kid, "packages_duration", d)
            if self._packages(kid)[0]:  # a new duration while on: from now
                self._store.set_setting(kid, "packages_until", str(self._package_end(kid)))
        log.info("package management for %s: %s until %s", kid, *self._packages(kid))
        self._publish_settings(kid)
        self._publish(kid, force=False)

    def _expire_packages(self, kid: str, now: datetime) -> None:
        on, until = self._packages(kid)
        if on and until and now.timestamp() >= until:
            self._store.set_setting(kid, "packages", "OFF")
            log.info("package management for %s ended", kid)
            self._publish_settings(kid)

    def _packages_status(self, kid: str) -> str:
        texts = PKG_TEXTS.get(self._lang, PKG_TEXTS["en"])
        on, until = self._packages(kid)
        parts = [texts["off"] if not on else texts["no_end"] if not until
                 else texts["until"].format(time=f"{datetime.fromtimestamp(until):%H:%M}")]
        for host in self._hosts_of(kid):
            s = self._sessions[(host, kid)]
            if s.packages == "missing":
                parts.append(texts["missing"].format(host=host))
            elif s.packages == "" and on:
                parts.append(texts["old"].format(host=host))
        return " · ".join(parts)

    # --- message to the kid (option experimental.messages) --------------------------------------------

    def _messages_on(self) -> bool:
        return bool(self._features.get("messages"))

    def _play_minutes(self, kid: str) -> int:
        v = self._store.get_setting(kid, "play_duration") or ""
        return int(v) if v.isdigit() and int(v) in discovery.PLAY_DURATIONS["en"] else discovery.PLAY_DURATION_DEFAULT

    def _play_start(self, kid: str) -> None:
        now = self._clock.now()
        s = self._snapshot(kid, now.date())
        play_left = s.play_rem if s.play_limited else None
        live = {h: v for (h, k), v in self._sessions.items() if k == kid and h not in self._offline}
        if kid in self._play_sessions:
            return  # runs already: a second press changes nothing (the agent would refuse it too)
        if not self._play_groups:
            self._play_note[kid] = "no_groups"  # no placeholder mask without play groups
        elif s.locked:
            self._play_note[kid] = "day_locked"
        elif play_left is not None and play_left <= 0:
            self._play_note[kid] = "no_play"
        elif s.limited and s.eff <= 0:
            self._play_note[kid] = "no_time"
        elif not any(v.state == "active" and v.count > v.locked and v.kind in ("wayland", "x11")
                     for v in live.values()):
            self._play_note[kid] = "not_at_pc"
        else:
            midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time())
            minutes = self._play_minutes(kid)
            until = min(now + timedelta(minutes=minutes), midnight) if minutes else midnight
            # real seconds: across a clock change the local times differ by an hour more or less
            seconds = int((until.astimezone() - now.astimezone()).total_seconds())
            self._bus.publish(topics.action(kid), Action(op="play_start", ts=now.isoformat(),
                              seconds=seconds).to_json(), retain=False)
            self._play_sessions[kid] = (now, until, False)
            self._play_note.pop(kid, None)
            self._play_stopped.pop(kid, None)  # play from now on is this session's, also in the stop's quiet
            log.info("play time on demand for %s until %s", kid, f"{until:%H:%M}")
            return
        log.info("play time on demand for %s refused: %s", kid, self._play_note[kid])

    def _play_stop(self, kid: str) -> None:
        now = self._clock.now()
        self._bus.publish(topics.action(kid), Action(op="play_stop", ts=now.isoformat()).to_json(), retain=False)
        self._play_sessions.pop(kid, None)
        self._play_seen.pop(kid, None)
        self._play_note.pop(kid, None)
        self._play_stopped[kid] = now
        log.info("play time of %s stopped", kid)

    def _play_runs(self, kid: str, where: list[dict], now: datetime) -> bool:
        """Whether play runs now (mode "running" opens the network); updates the on-demand session.
        After Stop, play counts only from reports that came later than PLAY_STOP_QUIET after it."""
        stopped = self._play_stopped.get(kid)
        if stopped is not None:
            where = [w for w in where if self._sess_at.get((w["host"], kid), stopped) > stopped + PLAY_STOP_QUIET]
        playing = self._playing(where)
        label = PLACEHOLDER_LABEL.get(self._lang, PLACEHOLDER_LABEL["en"])
        shown = label in [n.strip() for n in playing.split(",")]
        session = self._play_sessions.get(kid)
        in_grace = False
        if session is not None:
            started, until, seen = session
            if now >= until or (seen and not shown):
                del self._play_sessions[kid]  # over, or ended on the PC (timekpr, logout, lock)
            elif shown and not seen:
                self._play_sessions[kid] = (started, until, True)
            elif not seen and now - started >= PLAY_GRACE:
                del self._play_sessions[kid]
                self._play_note[kid] = "not_started"
            elif not seen:
                in_grace = True
        if playing != "none" or in_grace:
            self._play_seen[kid] = now
            return True
        seen_at = self._play_seen.get(kid)
        return seen_at is not None and now - seen_at < PLAY_CLOSE_DELAY

    def _play_session_text(self, kid: str, playing: str) -> tuple[str, bool]:
        """(status text, whether play time on demand runs)."""
        t = PLAY_TEXTS.get(self._lang, PLAY_TEXTS["en"])
        session = self._play_sessions.get(kid)
        if session is not None:
            return t["running"].format(time=f"{session[1]:%H:%M}"), True
        label = PLACEHOLDER_LABEL.get(self._lang, PLACEHOLDER_LABEL["en"])
        if label in [n.strip() for n in playing.split(",")]:  # e.g. started before an add-on restart
            return t["running_unknown"], True
        return t[self._play_note.get(kid, "idle")], False

    def _send_message(self, kid: str) -> None:
        """A critical notification on every PC where the kid has a desktop session; nothing comes back,
        so the status says where it was sent, not whether it was seen."""
        texts = MSG_TEXTS.get(self._lang, MSG_TEXTS["en"])
        text = (self._store.get_setting(kid, "message", "") or "").strip()[:discovery.MESSAGE_MAX]
        now = self._clock.now()
        hosts = [h for h in self._hosts_of(kid) if self._logged_in(kid, h)]
        if not text:
            self._msg_status[kid] = texts["empty"]
        elif not hosts:
            self._msg_status[kid] = texts["no_session"].format(time=f"{now:%H:%M}")
        else:
            self._bus.publish(topics.action(kid), Action(op="message", ts=now.isoformat(), title=texts["title"],
                                                         text=text).to_json(), retain=False)
            self._msg_status[kid] = texts["sent"].format(hosts=", ".join(hosts), time=f"{now:%H:%M}")
        log.info("message for %s: %s", kid, self._msg_status[kid])

    def _shots_on(self) -> bool:
        return bool(self._features.get("screenshot"))

    def _hosts_of(self, kid: str) -> list[str]:
        return sorted({h for h, k in self._sessions if k == kid})

    def _announce_shots(self, kid: str) -> None:
        if not self._shots_on():  # switched off (or never on): HA removes the entities
            for topic in discovery.screenshot_topics(kid):
                self._bus.publish(topic, "", retain=True)
            return
        hosts = self._hosts_of(kid)
        self._shot_hosts[kid] = hosts
        for topic, payload in discovery.screenshot_entities(kid, hosts):
            self._bus.publish(topic, json.dumps(payload, sort_keys=True), retain=True)

    def _shot_text(self, key: str, **kw: object) -> str:
        return SHOT_TEXTS.get(self._lang, SHOT_TEXTS["en"])[key].format(**kw)

    def _shot_status(self, kid: str, host: str, text: str) -> None:
        """Select state and status sensor; never retained (nothing about a picture outlives the add-on)."""
        self._bus.publish(topics.screenshot_status(kid), json.dumps({"host": host or discovery.NO_HOST, "text": text}),
                          retain=False)

    def _logged_in(self, kid: str, host: str) -> bool:
        s = self._sessions.get((host, kid))
        # a locked screen counts: the agent answers "locked", which says more than "not logged in"
        return s is not None and host not in self._offline and s.count > 0 and s.kind in ("wayland", "x11")

    def _shot_target(self, kid: str) -> str | None:
        hosts = self._hosts_of(kid)
        if self._shot_host.get(kid) in hosts:
            return self._shot_host[kid]
        return next((h for h in hosts if self._logged_in(kid, h)), hosts[0] if hosts else None)

    def _take_shot(self, kid: str) -> None:
        host = self._shot_target(kid)
        if host is None:
            self._shot_status(kid, "", self._shot_text("no_host"))
            return
        if not self._logged_in(kid, host):
            self._shot_status(kid, host, self._shot_text("no_session", host=host))
            return
        now = self._clock.now()
        last = self._shot_last.get(kid)
        if last is not None and (now - last).total_seconds() < SHOT_MIN_GAP_S:
            self._shot_status(kid, host, self._shot_text("wait", host=host))
            return
        ts = now.isoformat(timespec="seconds")
        notify = self._shot_text("notify") if self._features.get("screenshot_notify_kid", True) else ""
        self._shot_last[kid] = now
        self._shot_pending[kid] = (host, ts)
        self._shot_status(kid, host, self._shot_text("waiting", host=host))
        self._bus.publish(topics.screenshot_take(host, kid), Screenshot(ts=ts, notify=notify).to_json(), retain=False)
        self._timer(SHOT_TIMEOUT_S, lambda: self._shot_timeout(kid, host, ts))

    @_locked
    def _shot_timeout(self, kid: str, host: str, ts: str) -> None:
        if self._shot_pending.get(kid) == (host, ts):
            del self._shot_pending[kid]
            self._shot_status(kid, host, self._shot_text("no_answer", host=host))

    @_locked
    def _on_shot_result(self, topic: str, payload: str) -> None:
        parsed = topics.parse_screenshot_topic(topic)
        if parsed is None:
            return
        host, kid = parsed
        try:
            res = ScreenshotResult.from_json(payload)
        except ValueError as e:
            log.warning("ignoring malformed screenshot result on %s: %s", topic, e)
            return
        if self._shot_pending.get(kid) != (host, res.ts):
            return  # not the request in flight (an older one, or it timed out)
        del self._shot_pending[kid]
        if res.ok and res.image:
            self._bus.publish(topics.screenshot_image(kid), res.image, retain=False)
            self._shot_status(kid, host, self._shot_text("done", host=host, time=self._clock.now().strftime("%H:%M")))
        else:
            self._shot_status(kid, host, self._shot_text(res.reason or "failed", host=host))

    def _remote_on(self) -> bool:
        """Add-on option experimental.remote_connect: without it no link and no connect URL anywhere."""
        return bool(self._features.get("remote_connect"))

    # --- publishing -----------------------------------------------------------

    def _add_play(self, kid: str, delta_s: int) -> None:
        """Play time given or taken is always usable: total time moves by the same amount."""
        if delta_s > 0:
            self._forgive(kid, _TOTAL_LIMITS + _PLAY_LIMITS)
        week, day = self._week(), self._clock.now().date().isoformat()
        self._store.add_play_adjustment_s(kid, week, delta_s)
        self._store.add_play_day_adjustment_s(kid, day, delta_s)
        self._store.add_adjustment_s(kid, week, delta_s)
        self._store.add_day_adjustment_s(kid, day, delta_s)

    def _forgive(self, kid: str, keys: tuple[str, ...]) -> None:
        """A grant counts from 0: forgive the overrun of each active limit it raises. Only the
        allowance grows (table `forgiven`); reported usage and statistics stay as they are."""
        s = self._snapshot(kid, self._clock.now().date())
        for lim in (s.week_lim, s.day_lim, s.comb_lim, s.play_week_lim, s.play_day_lim):
            if lim.key in keys and lim.active and lim.over_s > 0:
                period = s.week if lim.key in _WEEK_LIMITS else s.day
                self._store.add_forgiven_s(kid, lim.key, period, lim.over_s)
                log.info("%s: %s overrun of %d min forgiven by a grant", kid, lim.key, lim.over_s // 60)

    def _free_min(self, kid: str) -> int:
        return self._int_setting(kid, discovery.FREE_MIN_KEY, discovery.DEFAULT_FREE_MIN)

    def _unlock_day(self, kid: str) -> None:
        """A parent unlocked today: the gate is gone until midnight."""
        self._store.set_setting(kid, UNLOCKED_DAY_KEY, self._clock.now().date().isoformat())
        self._bump_rev(kid)
        self._publish(kid, force=False)

    def _relock_day(self, kid: str, by: str) -> None:
        """A parent withdrew today's unlock: the day is locked again, after 2 more minutes of PC time to
        save and log out. Only on a gated day that is unlocked; the kid asks again on the card (the
        automatic request at login stays once a day)."""
        today = self._clock.now().date()
        if (self._store.get_setting(kid, discovery.DAY_UNLOCK_KEY) != "ON"
                or self._store.get_setting(kid, UNLOCKED_DAY_KEY) != today.isoformat()):
            log.info("%s: relock ignored, the day is not unlocked", kid)
            return
        used = self._snapshot(kid, today).today_s
        self._store.set_setting(kid, UNLOCKED_DAY_KEY, "")
        self._store.set_setting(kid, RELOCK_KEY, f"{today.isoformat()}|{used + RELOCK_GRACE_S}")
        r = self._store.latest_request(kid)
        if r and r["kind"] == "unlock" and r["state"] == "approved":
            self._store.set_request_state(r["id"], "revoked", decided_by=by)
        log.info("%s: day unlock withdrawn by %s", kid, by)

    def _week(self) -> str:
        return week_key(self._clock.now().date())

    def _budget_min(self, kid: str) -> int:
        # Unset budget means 0 while the limit is on: fail closed.
        return int(self._store.get_setting(kid, "weekly_total_min", "0") or 0)

    def _limited(self, kid: str) -> bool:
        return self._store.get_setting(kid, discovery.LIMIT_KEY) == "ON"

    def _time_up_action(self, kid: str) -> str:
        return self._store.get_setting(kid, "time_up_action") or discovery.DEFAULT_TIME_UP_ACTION

    def _rev(self, kid: str) -> int:
        return int(self._store.get_setting(kid, REV_KEY, "0") or 0)

    def _bump_rev(self, kid: str) -> None:
        self._store.set_setting(kid, REV_KEY, str(self._rev(kid) + 1))
        self._rev_at[kid] = self._clock.now().timestamp()

    def _applying(self, kid: str, rev: int, live: dict[str, Sessions]) -> bool:
        """Some online host with the kid logged in has acked, but not yet this rev (within the timeout).
        Hosts that never acked (old agents) are not waited for."""
        late = sorted(h for h, s in live.items()
                      if s.count > 0 and (h, kid) in self._acked and self._acked[(h, kid)] < rev)
        if not late or kid not in self._rev_at:
            return False
        if self._clock.now().timestamp() - self._rev_at[kid] < APPLY_TIMEOUT_S:
            return True
        if self._late_logged.get(kid) != rev:
            self._late_logged[kid] = rev
            log.info("%s: rev %d not applied within %d s on %s", kid, rev, APPLY_TIMEOUT_S, ", ".join(late))
        return False

    def _where(self, kid: str, live: dict[str, Sessions]) -> list[dict]:
        remote = self._remote_on()
        return [{"host": h, "state": s.state, "kind": s.kind, "connect": s.connect if remote else "",
                 "link": f"{self._link_base}/connect/{kid}/{h}" if remote and s.connect else "",
                 "playing": s.playing,
                 # an agent that has not seen the settings yet may still send titles: shown only when on
                 "window": s.window if self._window_on() else "",
                 "window_app": s.window_app if self._window_on() else ""}
                for h, s in sorted(live.items()) if s.count > 0]

    @staticmethod
    def _window(where: list[dict]) -> dict:
        """The active window of the first PC (by name) that reports one, and every PC's."""
        by_host = {w["host"]: {"window": w["window"], "app": w["window_app"]} for w in where if w["window"]}
        host = next(iter(by_host), "")
        first = by_host.get(host, {"window": "", "app": ""})
        return {"window": first["window"], "window_app": first["app"], "window_host": host,
                "window_by_host": by_host}

    @staticmethod
    def _playing(where: list[dict]) -> str:
        """PlayTime activities running now on any PC, e.g. "Factorio, java"; "none" if none."""
        names = {n.strip() for w in where for n in w["playing"].split(",") if n.strip()}
        return ", ".join(sorted(names)) or "none"

    @staticmethod
    def _presence(where: list[dict]) -> str:
        """E.g. "pc1: active (Wayland) · pc2: locked (X11)"; old agents report no state or kind."""
        parts = []
        for w in where:
            text = f"{w['host']}: {w['state'] if w['state'] != 'none' else 'logged in'}"
            if w["kind"] in _KIND_LABELS:
                text += f" ({_KIND_LABELS[w['kind']]})"
            parts.append(text)
        return " · ".join(parts) or "not logged in"

    def _publish_settings(self, kid: str) -> None:
        on = self._play_on(kid)
        acts = [a for g in self._play_groups if on[g.slug] for a in g.activities()]
        label = PLACEHOLDER_LABEL.get(self._lang, PLACEHOLDER_LABEL["en"])
        # the placeholder only where HA manages play groups at all (no groups: timekpr stays untouched)
        own = [f"{PLACEHOLDER_MASK}[{label}]"] if self._play_groups else []
        wanted = ";".join([*acts, *own]) if self._on("play_time") else ""
        s = Settings(time_up_action=self._time_up_action(kid), rev=self._rev(kid), play_activities=wanted,
                     play_known=";".join(self._play_known(kid)), window_title=self._window_on(),
                     packages=self._packages(kid)[0], packages_until=self._packages(kid)[1])
        self._bus.publish(topics.settings(kid), s.to_json(), retain=True)

    def _play_week_s(self, kid: str, week: str, today) -> int:
        """Week play per host, without what a day of that host reported above its total use
        (agents before 0.3.1 could over-count play), and at most the host's week total."""
        play, total = self._play_ledger.week_by_host(kid, week), self._ledger.week_by_host(kid, week)
        excess: dict[str, int] = {}
        for i in range(today.weekday() + 1):  # Monday .. today: the days of this week so far
            day = (today - timedelta(days=i)).isoformat()
            day_total = self._store.daily_totals(kid, day)
            for host, p in self._store.play_daily_totals(kid, day).items():
                excess[host] = excess.get(host, 0) + max(0, p - day_total.get(host, 0))
        return capped_play_s({h: max(0, p - excess.get(h, 0)) for h, p in play.items()}, total)

    def _setting(self, kid: str, key: str, default: str | None, settings: Mapping[str, str] | None) -> str | None:
        if settings is not None and key in settings:
            return settings[key]
        return self._store.get_setting(kid, key, default)

    def _snapshot(self, kid: str, today: date, settings: Mapping[str, str] | None = None) -> Snapshot:
        """Limits of `kid` on `today`; `settings` overrides stored settings (a past week's snapshot)."""
        def get(key: str, default: str | None = None) -> str | None:
            return self._setting(kid, key, default, settings)

        day = today.isoformat()
        week = week_key(today)
        budget = int(get("weekly_total_min", "0") or 0)  # unset = 0: fail closed
        daily_min = int(get("daily_total_min", "0") or 0)
        week_adj = self._store.get_adjustment_s(kid, week)
        day_adj = self._store.get_day_adjustment_s(kid, day)
        week_switch = get(discovery.LIMIT_KEY) == "ON"
        week_paused = get(discovery.WEEK_PAUSED_KEY) == week
        week_on = week_switch and not week_paused
        day_on = get(discovery.DAILY_KEY) == "ON"
        totals = self._store.daily_totals(kid, day)
        today_s = sum(v for h, v in totals.items() if h != "_familylink")
        phone_s = totals.get("_familylink", 0) if kid in self._phone_kids else 0
        combined_min = int(get("combined_total_min", "0") or 0)
        combined_on = kid in self._phone_kids and get(discovery.COMBINED_KEY) == "ON"
        week_days = [(today - timedelta(days=i)).isoformat() for i in range(today.weekday(), -1, -1)]
        grants = self._store.learn_grants(kid, week_days)
        learn_today = grants.get(day, 0)
        used_by_day = {d: sum(v for h, v in self._store.daily_totals(kid, d).items() if h != "_familylink")
                       for d in grants if d < day}
        learn_week = bonus.learn_credit_s(grants, used_by_day, day)
        def forgiven(key: str) -> int:
            return self._store.get_forgiven_s(kid, key, week if key in _WEEK_LIMITS else day)

        week_lim = limit("week", week_on, budget, week_adj + learn_week + forgiven("week"),
                         self._ledger.used_s(kid, week))
        day_lim = limit("day", day_on, daily_min, day_adj + learn_today + forgiven("day"), today_s)
        comb_lim = limit("combined", combined_on, combined_min, day_adj + learn_today + forgiven("combined"),
                         today_s + phone_s)
        limited, eff = effective([week_lim, day_lim, comb_lim])
        play_week_min = int(get("weekly_play_min", "0") or 0)  # unset = 0: fail closed
        play_day_min = int(get("daily_play_min", "0") or 0)
        play_week_switch = get(discovery.PLAY_WEEK_KEY) == "ON"
        play_week_paused = get(discovery.PLAY_WEEK_PAUSED_KEY) == week
        play_week_on = play_week_switch and not play_week_paused and self._on("play_time")
        play_day_on = get(discovery.PLAY_DAY_KEY) == "ON" and self._on("play_time")
        play_today_s = capped_play_s(self._store.play_daily_totals(kid, day), totals)
        play_week_s = self._play_week_s(kid, week, today)
        play_week_lim = limit("play_week", play_week_on, play_week_min,
                              self._store.get_play_adjustment_s(kid, week) + forgiven("play_week"), play_week_s)
        play_day_lim = limit("play_day", play_day_on, play_day_min,
                             self._store.get_play_day_adjustment_s(kid, day) + forgiven("play_day"), play_today_s)
        play_limited, play_rem = effective([play_week_lim, play_day_lim])
        if play_limited and limited:
            play_rem = min(play_rem, eff)
        locked = (today == self._clock.now().date() and get(discovery.DAY_UNLOCK_KEY) == "ON" and self._on("day_unlock")
                  and get(UNLOCKED_DAY_KEY) != day)  # past days (nightly settling) are never gated
        if locked:
            allowed = self._free_min(kid) * 60
            grace_left = 0
            grace_day, _, grace_s = (get(RELOCK_KEY) or "").partition("|")
            if grace_day == day and grace_s.isdigit():  # relocked today: time to save first, games too
                allowed = max(allowed, int(grace_s))
                grace_left = max(0, int(grace_s) - today_s)
            free = max(0, allowed - today_s)
            limited, eff = True, (min(eff, free) if limited else free)
            play_rem = min(play_rem, grace_left, eff) if play_limited else min(grace_left, eff)
            play_limited = True
        return Snapshot(week, day, budget, daily_min, week_adj, week_switch, week_paused, day_on, today_s,
                        phone_s, combined_min, combined_on, week_lim, day_lim, comb_lim, limited, eff,
                        play_week_min, play_day_min, play_week_switch, play_week_paused, play_day_on,
                        play_today_s, play_week_s, play_week_lim, play_day_lim, play_limited, play_rem,
                        learn_today, locked)

    @_locked
    def grant_learning(self, kid: str, minutes: int) -> None:
        """Learning time for today: raises today's total limits only (spec: learning time)."""
        if minutes > 0:
            self._forgive(kid, _TOTAL_LIMITS)
        self._store.add_learn_s(kid, self._clock.now().date().isoformat(), minutes * 60)
        self._bump_rev(kid)
        self._publish(kid, force=False)

    def _publish(self, kid: str, force: bool) -> None:
        s = self._snapshot(kid, self._clock.now().date())
        week, day, budget, daily_min, week_adj = s.week, s.day, s.budget, s.daily_min, s.week_adj
        week_switch, week_paused, day_on, today_s, phone_s = s.week_switch, s.week_paused, s.day_on, s.today_s, s.phone_s
        combined_min, combined_on, limited, eff, rem = s.combined_min, s.combined_on, s.limited, s.eff, s.rem
        week_lim, day_lim, comb_lim, play_week_lim, play_day_lim = (s.week_lim, s.day_lim, s.comb_lim,
                                                                     s.play_week_lim, s.play_day_lim)
        play_limited, play_week_switch, play_week_paused, play_day_on = (s.play_limited, s.play_week_switch,
                                                                         s.play_week_paused, s.play_day_on)
        play_week_min, play_day_min, play_today_s = s.play_week_min, s.play_day_min, s.play_today_s
        play_s = s.play_rem if play_limited else 0
        unmatched_now = self._unmatched_now(kid) if self._on("play_time") else []
        game_lock_active = self._store.get_setting(kid, "game_lock_active") != "OFF"
        live = {h: v for (h, k), v in sorted(self._sessions.items()) if k == kid and h not in self._offline}
        where = self._where(kid, live)
        playing = self._playing(where)
        play_runs = self._play_runs(kid, where, self._clock.now())
        session_text, session_on = self._play_session_text(kid, playing)
        idle = self._game_lock_modes.get(kid) == "running" and not play_runs
        game_lock = game_lock_active and ((limited and eff <= 0) or (play_limited and play_s <= 0) or idle)
        if self._game_lock.get(kid) != game_lock:
            self._game_lock[kid] = game_lock
            self._game_lock_listener(kid, game_lock)
        rev = self._rev(kid)
        rem_json = Remaining(week=week, total_s=eff if limited else 0, limited=limited,
                             play_s=play_s, play_limited=play_limited, rev=rev).to_json()
        by_host = {h: v.count for h, v in live.items() if v.count > 0}
        state_json = json.dumps({
            "rev": rev,
            "applying": self._applying(kid, rev, live),
            "where": where,
            "presence": self._presence(where),
            "presence_text": status.presence_text(where, self._lang),
            "limited_by": status.limited_by([week_lim, day_lim, comb_lim], self._lang, locked=s.locked),
            **status.status([week_lim, day_lim, comb_lim], play_limited, play_s, self._lang, locked=s.locked,
                            playing=self._playing(where)),
            "day_unlock": self._store.get_setting(kid, discovery.DAY_UNLOCK_KEY) == "ON",
            "day_unlock_free_min": self._free_min(kid),
            "day_locked": s.locked,
            "play_groups": self._play_on(kid),
            "game_lock": game_lock,
            "game_lock_active": game_lock_active,
            "playing_unmatched": bool(unmatched_now),
            "unmatched_programs": ", ".join(unmatched_now),
            "playing": playing,
            "play_session": session_text,
            "play_session_on": session_on,
            "play_duration": discovery.PLAY_DURATIONS.get(self._lang, discovery.PLAY_DURATIONS["en"])[
                self._play_minutes(kid)],
            "playing_by_host": {w["host"]: w["playing"] for w in where if w["playing"]},
            **self._window(where),
            "sessions": sum(by_host.values()),
            "sessions_locked": sum(v.locked for v in live.values()),
            "sessions_by_host": by_host,
            "agents": " · ".join(f"{h} {v or OLD_AGENT[self._lang]}" for h, v in self._agents(kid).items()) or "—",
            "agents_by_host": self._agents(kid),
            "week": week,
            "day": day,
            "weekly_total_min": budget,
            "daily_total_min": daily_min,
            "limited": limited,
            "week_limited": week_switch,
            "week_paused": week_paused,
            "daily_limited": day_on,
            "adjustment_min": week_adj // 60,
            "remaining_s": rem,
            "combined_limited": combined_on,
            "combined_total_min": combined_min,
            "today_s": today_s,
            "phone_today_s": phone_s,
            "limits": {lim.key: {"on": lim.active, "allowance_s": lim.allowance_s,
                                 "remaining_s": lim.remaining_s, "pct": lim.pct, "adjust_s": lim.adjust_s}
                       for lim in (week_lim, day_lim, comb_lim, play_week_lim, play_day_lim)},
            "play_limited": play_limited,
            "play_week_limited": play_week_switch,
            "play_week_paused": play_week_paused,
            "play_daily_limited": play_day_on,
            "weekly_play_min": play_week_min,
            "daily_play_min": play_day_min,
            "play_today_s": play_today_s,
            "play_remaining_s": play_s,
            "time_up_action": self._time_up_action(kid),
            "learn_today_min": s.learn_today_s // 60,
            "bonus_min": self._store.bonus_balance_s(kid) // 60,
            "bonus_bookings": self._store.bookings(kid, BOOKINGS_SHOWN),
            "request": self._request_text(kid),
            "request_pending": self._request_pending(kid),
            "request_kind": discovery.REQUEST_KIND_LABELS[self._lang][self._request_kind(kid)],
            "request_minutes": self._int_setting(kid, "request_minutes", 30),
            "request_reason": self._store.get_setting(kid, "request_reason", "") or "",
            "direct_minutes": self._int_setting(kid, "direct_minutes", 30),
            "direct_reason": self._store.get_setting(kid, "direct_reason", "") or "",
            "message": self._store.get_setting(kid, "message", "") or "",
            "message_status": self._msg_status.get(kid, ""),
            "packages": "ON" if self._packages(kid)[0] else "OFF",
            "packages_duration": discovery.PACKAGE_DURATION_LABELS[self._lang][self._package_duration(kid)],
            "packages_status": self._packages_status(kid),
        }, sort_keys=True)
        if not force and self._last.get(kid) == (rem_json, state_json):
            return
        self._last[kid] = (rem_json, state_json)
        self._bus.publish(topics.remaining(kid), rem_json, retain=True)
        self._bus.publish(discovery.state_topic(kid), state_json, retain=True)
