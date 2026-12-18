"""The add-on's own dashboard ("Add to dashboard"): one card per listed kid, kept current.

tk-budget owns the storage dashboard at URL_PATH: it creates it if missing and overwrites its
config whenever the generated cards differ (manual edits there are lost). With kid dashboards it also
owns /<kid>-tk-budget per kid and removes that kid's old /screen-time-<kid>; other dashboards are never
touched. Entity ids come from HA's entity registry, so renamed or old ids keep working.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping

from tk_protocol import topics

from . import cards, discovery

log = logging.getLogger(__name__)

URL_PATH = "screen-time"  # storage dashboards need a "-" in the url path
TITLES = {"en": "Screen time", "de": "Bildschirmzeit"}
WS_URL = "ws://supervisor/core/websocket"

# Button "Update dashboard" (device "tk-budget", configuration section): rewrites the dashboard now.
BUTTON_UNIQUE_ID = "tk_budget_update_dashboard"
BUTTON_DISCOVERY_TOPIC = "homeassistant/button/tk_budget/update_dashboard/config"
PRESS_TOPIC = f"{topics.PREFIX}/_budget/dashboard/update"

MAX_COLUMNS = 4  # kid columns side by side on a wide screen; the kids overview spans them all
FIRST_S = 20  # first update after start: give HA time to register the discovered entities
EVERY_S = 300  # then every 5 minutes

HINTS = {
    "en": ("ℹ️ This dashboard is created by the tk-budget add-on and renewed automatically every {min} minutes. "
           "Changes made here are overwritten; copy a card to your own dashboard to change it.{button}"),
    "de": ("ℹ️ Dieses Dashboard legt das Add-on tk-budget an und erneuert es alle {min} Minuten automatisch. "
           "Änderungen hier werden überschrieben; zum Anpassen eine Karte in ein eigenes Dashboard kopieren.{button}"),
}
HINT_BUTTON = {"en": " Press **Update dashboard** to renew it now.",
               "de": " **Update dashboard** erneuert es sofort."}

Call = Callable[..., Any]  # call(type, **fields) -> result; raises HaError on an error result


class HaError(Exception):
    pass


@dataclass
class SyncResult:
    added: list[str] = field(default_factory=list)  # kids with a card on the dashboard
    missing: list[str] = field(default_factory=list)  # listed kids HA has no (complete) entities for
    changed: bool = False  # dashboard created or its config saved


def _update_row(registry: list[dict], lang: str) -> dict | None:
    """Button "Update agents" (asks first) and the sensor with its answers, if HA has both."""
    by_uid = {e.get("unique_id"): e["entity_id"] for e in registry
              if e.get("platform") == "mqtt" and not e.get("disabled_by")}
    button, sensor = by_uid.get("tk_budget_update_agents"), by_uid.get("tk_budget_agent_update")
    if not button or not sensor:
        return None
    t = cards.T.get(lang, cards.T["en"])
    return {"type": "grid", "columns": 2, "square": False, "grid_options": {"columns": "full"}, "cards": [
        {"type": "tile", "entity": button, "name": t["update_agents"], "icon": "mdi:update",
         "tap_action": {"action": "perform-action", "perform_action": "button.press",
                        "target": {"entity_id": button}, "confirmation": {"text": t["update_agents_ask"]}}},
        {"type": "tile", "entity": sensor, "name": t["agent_update"], "vertical": False}]}


def kids_overview(registry: list[dict], everyone: Iterable[str], lang: str,
                  features: Mapping[str, bool] | None = None) -> dict | None:
    """Section over the whole width: one tile per known kid that switches "On dashboard" and shows the
    agent versions of the kid's PCs. None if HA has no such switch yet."""
    tiles = []
    for kid in everyone:
        switch = cards.ids_from_registry(kid, registry).get("on_dashboard")
        if switch:
            tiles.append({"type": "tile", "entity": switch, "name": kid, "icon": "mdi:account-child",
                          "state_content": ["state", "agents"], "tap_action": {"action": "toggle"}})
    if not tiles:
        return None
    t = cards.T.get(lang, cards.T["en"])
    section = {"type": "grid", "column_span": MAX_COLUMNS, "cards": [
        {"type": "heading", "heading": t["kids"], "icon": "mdi:account-multiple"},
        {"type": "grid", "columns": min(len(tiles), MAX_COLUMNS), "square": False, "cards": tiles,
         "grid_options": {"columns": "full"}}]}
    row = _update_row(registry, lang) if (features or {}).get("remote_update") else None
    if row:
        section["cards"].append(row)
    return section


def build_config(registry: list[dict], kids: Iterable[str], style: str, lang: str,
                 title: str, features: Mapping[str, bool] | None = None,
                 everyone: Iterable[str] = ()) -> tuple[dict, SyncResult]:
    """Sections view: on top the kids overview (all of `everyone`), then one column per kid in `kids`."""
    res = SyncResult()
    view_cards = []
    for kid in kids:
        ids = cards.ids_from_registry(kid, registry)
        try:
            main = cards.card(kid, ids.get, style, lang, play_groups=cards.play_group_ids(ids))
        except KeyError as e:
            log.debug("kid %s: entity %s not in HA", kid, e)
            res.missing.append(kid)
            continue
        res.added.append(kid)
        exp = cards.experimental_card(kid, ids.get, style, lang, features or {})
        # one stack per kid, so the experimental card stays below its kid's card in the same column
        view_cards.append(main if exp is None else {"type": "vertical-stack", "cards": [main, exp]})
    button = next((e["entity_id"] for e in registry if e.get("unique_id") == BUTTON_UNIQUE_ID
                   and e.get("platform") == "mqtt" and not e.get("disabled_by")), None)
    hint = HINTS.get(lang, HINTS["en"]).format(min=EVERY_S // 60,
                                               button=HINT_BUTTON.get(lang, HINT_BUTTON["en"]) if button else "")
    footer: list = [{"type": "markdown", "content": hint}]
    if button:
        footer.append({"type": "tile", "entity": button, "vertical": False})
    # with screenshots a kid's column is twice as wide, so the picture is readable on a wide screen
    span = {"column_span": 2} if (features or {}).get("screenshot") else {}
    sections = [{"type": "grid", **span, "cards": [{**c, "grid_options": {"columns": "full"}}]} for c in view_cards]
    overview = kids_overview(registry, everyone, lang, features)
    sections = ([overview] if overview else []) + sections + [
        {"type": "grid", "column_span": MAX_COLUMNS, "cards": footer}]
    config = {"title": title, "views": [{"title": title, "path": "kids", "icon": "mdi:monitor-account",
                                         "type": "sections", "max_columns": MAX_COLUMNS, "sections": sections}]}
    return config, res


def kid_url_path(kid: str) -> str:
    return f"{kid.replace('_', '-')}-tk-budget"


def kid_title(kid: str, lang: str = "en") -> str:
    """Sidebar name of the kid's dashboard: "Screen time kid-a" (the path stays /<kid>-tk-budget)."""
    return cards.T.get(lang, cards.T["en"])["title"].format(kid=kid)


def _old_kid_url_path(kid: str) -> str:
    """Where tk-budget up to 0.15.2 kept the kid's dashboard; removed once the new one exists."""
    return f"{URL_PATH}-{kid.replace('_', '-')}"


def ensure_resource(call: Call, url: str) -> bool:
    """The card style App's dashboard resource at `url` (a new version replaces the old); True if changed."""
    base = url.split("?", 1)[0]
    ours = [r for r in call("lovelace/resources") or [] if str(r.get("url", "")).split("?", 1)[0] == base]
    if any(r.get("url") == url for r in ours):
        return False
    if ours:
        call("lovelace/resources/update", resource_id=ours[0]["id"], res_type="module", url=url)
    else:
        call("lovelace/resources/create", res_type="module", url=url)
    log.info("dashboard resource %s", url)
    return True


def sync(call: Call, kids: list[str], style: str = "builtin", lang: str = "en",
         title: str | None = None, kid_dashboards: bool = False,
         features: Mapping[str, bool] | None = None, removed: Iterable[str] = (),
         card_url: str | None = None) -> SyncResult:
    """The parents' dashboard; with kid_dashboards also one template-free dashboard per kid (for ha-rbac).
    Kids in `removed` (switch "On dashboard" off) lose their kid dashboard. Without kids an existing
    parents' dashboard is kept with no cards, and none is created."""
    if style not in cards.DASHBOARD_STYLES:
        raise ValueError(f"unknown card style {style!r}")
    title = title or TITLES.get(lang, TITLES["en"])
    if style == "app" and card_url:
        ensure_resource(call, card_url)
    listed = call("lovelace/dashboards/list")
    existing = {d.get("url_path"): d for d in listed}
    res = SyncResult()
    removed = list(removed)
    for kid in removed:
        for d in listed:
            if d.get("url_path") == kid_url_path(kid):
                call("lovelace/dashboards/delete", dashboard_id=d["id"])
                res.changed = True
    if not kids and not removed and URL_PATH not in existing:
        return res
    registry = call("config/entity_registry/list")
    everyone = sorted(set(kids) | set(removed))
    config, built = build_config(registry, kids, style, lang, title, features, everyone)
    built.changed = _keep(call, existing, URL_PATH, title, "mdi:monitor-account", config) or res.changed
    res = built
    if kid_dashboards:
        for kid in res.added:
            card = cards.card(kid, cards.ids_from_registry(kid, registry).get,
                              "app_kid" if style == "app" else "kid", lang)
            title = kid_title(kid, lang)
            kid_config = {"title": title, "views": [{"title": title, "path": "me", "icon": "mdi:account-child",
                                                     "cards": [card]}]}
            res.changed |= _keep(call, existing, kid_url_path(kid), title, "mdi:account-child", kid_config)
            for d in listed:
                if d.get("url_path") == _old_kid_url_path(kid):
                    call("lovelace/dashboards/delete", dashboard_id=d["id"])
                    res.changed = True
    return res


def _keep(call: Call, existing: Mapping[str, dict], url_path: str, title: str, icon: str, config: dict) -> bool:
    """Create the storage dashboard if missing (else give it `title` in the sidebar) and save config if it
    differs; True if anything changed."""
    changed = False
    if url_path in existing and existing[url_path].get("title") != title:
        call("lovelace/dashboards/update", dashboard_id=existing[url_path]["id"], title=title)
        changed = True
    if url_path not in existing:
        call("lovelace/dashboards/create", url_path=url_path, title=title, icon=icon,
             show_in_sidebar=True, require_admin=False)
        changed = True
    try:
        current = call("lovelace/config", url_path=url_path)
    except HaError:  # new dashboard: no config saved yet
        current = None
    if current != config:
        call("lovelace/config/save", url_path=url_path, config=config)
        changed = True
    return changed


class HaWebSocket:
    """Minimal HA WebSocket API client (auth + request/response) on `websocket-client`."""

    def __init__(self, token: str, url: str = WS_URL, timeout: float = 30) -> None:
        import websocket  # websocket-client; installed in the add-on image

        self._ws = websocket.create_connection(url, timeout=timeout)
        self._id = 0
        hello = json.loads(self._ws.recv())
        if hello.get("type") != "auth_required":
            raise HaError(f"unexpected greeting {hello.get('type')!r}")
        self._ws.send(json.dumps({"type": "auth", "access_token": token}))
        reply = json.loads(self._ws.recv())
        if reply.get("type") != "auth_ok":
            raise HaError(f"authentication failed: {reply.get('message', reply.get('type'))}")

    def __call__(self, type_: str, **fields: Any) -> Any:
        self._id += 1
        self._ws.send(json.dumps({"id": self._id, "type": type_, **fields}))
        while True:
            msg = json.loads(self._ws.recv())
            if msg.get("id") == self._id and msg.get("type") == "result":
                break
        if not msg.get("success"):
            err = msg.get("error") or {}
            raise HaError(f"{type_}: {err.get('code')} {err.get('message', '')}".strip())
        return msg.get("result")

    def subscribe(self, event_type: str) -> None:
        """Subscribe to an HA event; events then come from next_event()."""
        self(type_="subscribe_events", event_type=event_type)

    def next_event(self) -> dict | None:
        """The next subscribed event, or None when nothing arrived within the timeout."""
        import websocket

        while True:
            try:
                msg = json.loads(self._ws.recv())
            except websocket.WebSocketTimeoutException:
                return None
            if msg.get("type") == "event":
                return msg.get("event")

    def close(self) -> None:
        self._ws.close()


class DashboardKeeper:
    """Runs sync() now and then; logs only when the outcome changes."""

    def __init__(self, kids: list[str] | Callable[[], list[str]], style: str, lang: str, title: str | None,
                 connect: Callable[[], Any], kid_dashboards: bool = False,
                 features: Mapping[str, bool] | None = None,
                 removed: Callable[[], list[str]] = lambda: [], card_url: str | None = None) -> None:
        # kids: the kids with the switch "On dashboard" on, read at each run; removed: those switched off
        self._kids = kids if callable(kids) else (lambda: list(kids))
        self._removed = removed
        self._card_url = card_url
        self._args = (style, lang, title)
        self._kid_dashboards = kid_dashboards
        self._features = dict(features or {})
        self._connect = connect
        self._last: tuple | None = None

    def run_once(self, manual: bool = False) -> SyncResult | None:
        style, lang, title = self._args
        kids = self._kids()
        try:
            ws = self._connect()
            try:
                res = sync(ws, kids, style, lang, title, kid_dashboards=self._kid_dashboards,
                           features=self._features, removed=self._removed(), card_url=self._card_url)
            finally:
                ws.close()
        except Exception as e:  # HA down, no permission, network: try again next time
            if manual:
                self._last = None  # a press always gets an answer in the log
            self._report(("error", str(e)), logging.WARNING, "dashboard update failed: %s", e)
            return None
        key = ("ok", tuple(res.added), tuple(res.missing))
        if manual or res.changed or key != self._last:
            log.info("dashboard /%s: cards for %s%s", URL_PATH, ", ".join(res.added) or "nobody",
                     f"; no entities yet for {', '.join(res.missing)}" if res.missing else "")
        self._last = key
        return res

    def _report(self, key: tuple, level: int, msg: str, *args: Any) -> None:
        if key != self._last:
            log.log(level, msg, *args)
        self._last = key


class DashboardRunner:
    """Background thread: keeper.run_once() after first_s, then every every_s or at once on trigger()."""

    def __init__(self, keeper: Any, first_s: float, every_s: float) -> None:
        self._keeper = keeper
        self._first_s = first_s
        self._every_s = every_s
        self._wake = threading.Event()

    def trigger(self) -> None:
        self._wake.set()

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self._loop, name="dashboard", daemon=True)
        t.start()
        return t

    def _loop(self) -> None:
        wait = self._first_s
        while True:
            manual = self._wake.wait(wait)
            self._wake.clear()
            try:
                self._keeper.run_once(manual=manual)
            except Exception:
                log.exception("dashboard update crashed")
            wait = self._every_s


def button_payload() -> dict:
    return {"name": "Update dashboard", "unique_id": BUTTON_UNIQUE_ID,
            "default_entity_id": "button.tk_budget_update_dashboard",
            "command_topic": PRESS_TOPIC, "payload_press": "PRESS", "entity_category": "config",
            "icon": "mdi:view-dashboard-edit", "availability_topic": discovery.STATUS_TOPIC,
            "device": {"identifiers": ["tk_budget"], "name": "tk-budget",
                       "manufacturer": "ha-timekprnext", "model": "tk-budget add-on"}}


def announce_button(bus: Any, enabled: bool, on_press: Callable[[], None]) -> None:
    """Publish (or, without dashboard kids, remove) the "Update dashboard" button and listen for presses."""
    if not enabled:
        bus.publish(BUTTON_DISCOVERY_TOPIC, "", retain=True)
        return
    bus.publish(BUTTON_DISCOVERY_TOPIC, json.dumps(button_payload()), retain=True)
    bus.subscribe(PRESS_TOPIC, lambda topic, payload: on_press(), retained=False)
