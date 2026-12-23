"""Add-on entry point: read options, find the broker, run the budget service forever.

The broker comes from the Supervisor's MQTT service (`services: mqtt:need` in config.yaml),
so with the Mosquitto add-on nothing has to be configured. Setting `broker_host` in the
add-on options overrides that and uses the `broker_*` options instead.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
import urllib.request
from typing import Callable, Mapping

from tk_protocol.bus import PahoBus
from tk_protocol.clock import SystemClock

from . import cards, dashboard, discovery, frontend, settings_doc
from .agent_update import AgentUpdates
from .dashboard import DashboardKeeper, DashboardRunner, HaWebSocket, announce_button
from .familylink import Fetch, PhonePoller
from .game_lock import GameLockWorker, Target, target_from_option
from .pihole_lock import PiholeEntry, PiholeReconciler
from .pihole import PiHole
from .play_groups import parse_play_groups
from .settings_doc import DEFAULT_LINK_BASE_URL, EXPERIMENTAL_DEFAULTS
from .links import LinkServer
from .service import BudgetService
from .settings_web import SettingsApi, SettingsServer
from .store import Store
from .telegram import TelegramWorker

OPTIONS_PATH = os.environ.get("TK_BUDGET_OPTIONS", "/data/options.json")
SUPERVISOR_MQTT_URL = "http://supervisor/services/mqtt"
TICK_S = 30

log = logging.getLogger("tk_budget")


def _blank_to_none(v: object) -> str | None:
    s = "" if v is None else str(v).strip()
    return s or None


# options that stay on the add-on's configuration page: what it needs to start
TECH_KEYS = ("db_path", "link_port", "broker_host", "broker_port", "broker_user", "broker_password")


def read_raw_options(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def tech_options(opts: Mapping) -> dict:
    """The options left on the add-on's configuration page: broker, database, link port."""
    return {
        "broker_host": _blank_to_none(opts.get("broker_host")),
        "broker_port": int(opts.get("broker_port") or 1883),
        "broker_user": _blank_to_none(opts.get("broker_user")),
        "broker_password": _blank_to_none(opts.get("broker_password")),
        "db_path": opts.get("db_path") or "/data/tk-budget.db",
        "link_port": int(opts.get("link_port") or 8099),
    }


def load_options(path: str) -> dict:
    """All options parsed, the technical ones and (from add-ons before 0.23.0) the settings."""
    opts = read_raw_options(path)
    return {**tech_options(opts), **options_from_doc(opts)}


def options_from_doc(opts: Mapping) -> dict:
    """The settings (document of the page "Screen time settings", or old options) parsed."""
    game_lock, pihole_lock = _load_game_lock(opts.get("game_lock"))
    raw_adv = opts.get("advanced")
    # without the section (options from before the settings page): everything on, as it was
    advanced = {k: (raw_adv.get(k) is True) if isinstance(raw_adv, dict) else True
                for k in settings_doc.ADVANCED_FEATURES}
    if not advanced["game_lock"]:
        game_lock, pihole_lock = {}, {}
    return {
        "advanced": advanced,
        "familylink": _load_familylink(opts.get("familylink")) if advanced["phone_time"] else {},
        "game_lock": game_lock,
        "pihole_lock": pihole_lock,
        "game_lock_modes": ({k: m for k, m in opts["game_lock_mode"].items() if m in settings_doc.GAME_LOCK_MODES}
                            if advanced["game_lock"] and isinstance(opts.get("game_lock_mode"), dict) else {}),
        "pc_clients": _load_pc_clients(opts.get("pc_clients")),
        "pihole_url": str(opts.get("pihole_url") or "").strip(),
        "pihole_password": str(opts.get("pihole_password") or ""),
        "pihole_verify_tls": opts.get("pihole_verify_tls") is True,
        "play_groups": parse_play_groups(opts.get("play_groups")),
        "link_base_url": _link_base_url(opts.get("link_base_url")),
        "dashboard_kids": _dashboard_kids(opts.get("dashboard_kids")),
        "dashboard_style": _one_of(opts.get("dashboard_style"), cards.DASHBOARD_STYLES),
        "dashboard_language": _one_of(opts.get("dashboard_language"), cards.LANGS),
        "dashboard_title": _blank_to_none(opts.get("dashboard_title")),
        "kid_dashboard": opts.get("kid_dashboard") is True,
        "parents": _load_parents(opts.get("parents")),
        "telegram_config_entry_id": _blank_to_none(opts.get("telegram_config_entry_id")),
        "experimental": _load_experimental(opts.get("experimental")),
    }


def load_settings(store: Store, raw: Mapping, trim, fetch_raw=None) -> dict:
    """The settings document: from the database; on the first start of 0.23.0 from the old options
    (or the defaults). `fetch_raw()` gives the stored add-on options unchecked (the Supervisor's
    /addons/self/info: options.json only has what config.yaml's schema still knows). While they hold
    old settings, `trim(options)` asks the Supervisor to keep only the technical ones. Failures are
    logged and retried on the next start; without the old options nothing is stored."""
    current = dict(raw)
    fetched = False
    if fetch_raw is not None:
        try:
            current = {**current, **fetch_raw()}
            fetched = True
        except Exception as e:
            log.warning("could not read the add-on options from the Supervisor (%s)", e)
    doc = store.get_config()
    if doc is None:
        if fetch_raw is not None and not fetched:
            log.error("settings not taken over yet (Supervisor not reachable); defaults for now, "
                      "retried on the next start")
            return settings_doc.migrate(current)
        doc = settings_doc.migrate(current)
        store.set_config(doc)
        log.info("settings taken over from the add-on options; edit them on the page \"Screen time settings\"")
    if any(k in current for k in settings_doc.DOC_KEYS):
        try:
            trim({k: current[k] for k in TECH_KEYS if k in current})
            log.info("add-on options trimmed to %s", ", ".join(k for k in TECH_KEYS if k in current))
        except Exception as e:
            log.warning("could not trim the add-on options (%s); they are ignored, the page's settings count", e)
    return settings_doc.migrate(doc)  # as the page shows it: a document of an older version lacks newer parts


SUPERVISOR_INFO_URL = "http://supervisor/addons/self/info"


def supervisor_options(env: Mapping[str, str], fetch: Fetch | None = None):
    """The add-on's stored options, unchecked (allowed for every add-on, no hassio_api needed)."""
    def options() -> dict:
        token = env.get("SUPERVISOR_TOKEN")
        if not token:
            raise OSError("SUPERVISOR_TOKEN is not set")
        body = json.loads((fetch or _urllib_fetch)(SUPERVISOR_INFO_URL, {"Authorization": f"Bearer {token}"}))
        opts = (body.get("data") or {}).get("options") if body.get("result") == "ok" else None
        if not isinstance(opts, dict):
            raise OSError(body.get("message") or "no options in the answer")
        return opts
    return options


SUPERVISOR_OPTIONS_URL = "http://supervisor/addons/self/options"
SUPERVISOR_STATES_URL = "http://supervisor/core/api/states"
INGRESS_PORT = 8097  # config.yaml ingress_port; 8099 is the link server


def ha_sensors(env: Mapping[str, str], fetch: Fetch = None) -> Callable[[], list[str]]:
    """The sensor entity ids in HA, for the page's Family Link choice."""
    def sensors() -> list[str]:
        token = env.get("SUPERVISOR_TOKEN")
        if not token:
            return []
        states = json.loads((fetch or _urllib_fetch)(SUPERVISOR_STATES_URL, {"Authorization": f"Bearer {token}"}))
        return [s["entity_id"] for s in states if str(s.get("entity_id", "")).startswith("sensor.")]
    return sensors


def reexec(bus) -> None:
    """Start the add-on's process afresh (the container keeps running), so every part reads the saved
    settings. MQTT is closed first, so HA does not see the add-on go offline."""
    log.info("reloading with the new settings")
    try:
        bus.stop()
    except Exception:
        log.exception("closing MQTT failed")
    logging.shutdown()
    os.execv(sys.executable, [sys.executable, "-m", "tk_budget.main"])


def supervisor_trim(env: Mapping[str, str]):
    def trim(options: dict) -> None:
        token = env.get("SUPERVISOR_TOKEN")
        if not token:
            raise OSError("SUPERVISOR_TOKEN is not set")
        req = urllib.request.Request(SUPERVISOR_OPTIONS_URL, data=json.dumps({"options": options}).encode(),
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                                     method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8") or "{}")
        if body.get("result") != "ok":
            raise OSError(body.get("message") or "Supervisor refused")
    return trim


def _load_experimental(raw: object) -> dict[str, bool]:
    """Switches of the option section "experimental": a feature is on only for a real True; the kid's
    screenshot notification is off only for a real False. Missing section (options from before
    0.19.0): all features off."""
    raw = raw if isinstance(raw, dict) else {}
    out = {k: raw.get(k) is True for k in EXPERIMENTAL_DEFAULTS}
    out["screenshot_notify_kid"] = raw.get("screenshot_notify_kid") is not False
    return out


def _load_parents(raw: object) -> list[dict]:
    """Parents who answer requests in Telegram: name + numeric Telegram user id; invalid entries skipped."""
    out: list[dict] = []
    for item in raw if isinstance(raw, list) else []:
        name = str(item.get("name") or "").strip() if isinstance(item, dict) else ""
        try:
            tid = int(str(item.get("telegram_id")).strip()) if isinstance(item, dict) else None
        except ValueError:
            tid = None
        if not name or tid is None or any(p["telegram_id"] == tid for p in out):
            log.warning("ignoring parents entry %r", item)
            continue
        out.append({"name": name, "telegram_id": tid})
    return out


def _one_of(v: object, allowed: tuple[str, ...]) -> str:
    s = str(v or "").strip()
    return s if s in allowed else allowed[0]


def _dashboard_kids(raw: object) -> list[str]:
    """"Add to dashboard": kids in the given order, invalid names skipped with a warning."""
    out: list[str] = []
    for item in raw if isinstance(raw, list) else []:
        kid = str(item or "").strip()
        if not kid:
            continue
        if not discovery.valid_kid(kid):
            log.warning("ignoring dashboard kid %r", item)
        elif kid not in out:
            out.append(kid)
    return out




def _link_base_url(v: object) -> str:
    """Where dashboards reach the redirect server; missing = default, "" = relative links."""
    if v is None:
        return DEFAULT_LINK_BASE_URL
    return str(v).strip().rstrip("/")


def _load_familylink(raw: object) -> dict[str, str]:
    """kid -> HA sensor entity; invalid entries are skipped with a warning."""
    out: dict[str, str] = {}
    for item in raw if isinstance(raw, list) else []:
        kid = str(item.get("kid") or "").strip() if isinstance(item, dict) else ""
        entity = _blank_to_none(item.get("entity")) if isinstance(item, dict) else None
        if not discovery.valid_kid(kid) or not entity:
            log.warning("ignoring familylink entry %r", item)
            continue
        out[kid] = entity
    return out


def _load_game_lock(raw: object) -> tuple[dict[str, list[Target]], dict[str, list[PiholeEntry]]]:
    """kid -> what to switch or call when its time is up, and kid -> Pi-hole entries (they follow the
    login); invalid entries are skipped with a warning."""
    targets: dict[str, list[Target]] = {}
    pihole: dict[str, list[PiholeEntry]] = {}
    for item in raw if isinstance(raw, list) else []:
        try:
            kid, target = target_from_option(item)
        except ValueError as e:
            log.warning("ignoring game_lock entry %r: %s", item, e)
            continue
        (pihole if isinstance(target, PiholeEntry) else targets).setdefault(kid, []).append(target)
    return targets, pihole


def _load_pc_clients(raw: object) -> dict[str, list[str]]:
    """PC host name -> its Pi-hole clients (settings page: General, "PCs in Pi-hole")."""
    out: dict[str, list[str]] = {}
    for host, clients in (raw.items() if isinstance(raw, dict) else []):
        if not isinstance(clients, list):
            log.warning("ignoring pc_clients of %r: not a list", host)
            continue
        cleaned = list(dict.fromkeys(str(c).strip() for c in clients if c is not None and str(c).strip()))
        if cleaned:
            out[str(host)] = cleaned
    return out


def _urllib_fetch(url: str, headers: dict) -> str:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.read().decode("utf-8")


def resolve_broker(opts: Mapping, env: Mapping[str, str], fetch: Fetch = _urllib_fetch) -> dict:
    """Broker connection: add-on options if `broker_host` is set, else the Supervisor MQTT service."""
    if opts.get("broker_host"):
        return {"host": opts["broker_host"], "port": int(opts.get("broker_port") or 1883),
                "username": opts.get("broker_user"), "password": opts.get("broker_password")}
    unavailable = "tk-budget: MQTT service not available; install the Mosquitto add-on or set broker_host"
    token = env.get("SUPERVISOR_TOKEN")
    if not token:
        raise SystemExit(unavailable)
    try:
        body = json.loads(fetch(SUPERVISOR_MQTT_URL, {"Authorization": f"Bearer {token}"}))
        data = body["data"] if body.get("result") == "ok" else None
        if not data:
            raise ValueError(body.get("message", "no data"))
    except Exception as e:  # network error, bad JSON, error result
        raise SystemExit(f"{unavailable} ({e})") from None
    if data.get("ssl"):
        raise SystemExit("tk-budget: the MQTT service requires TLS, which is not supported yet; set broker_host")
    return {"host": data["host"], "port": int(data["port"]),
            "username": data.get("username"), "password": data.get("password")}


def start_links(lookup, port: int) -> LinkServer | None:
    """Start the redirect server; if the port cannot be bound, carry on without remote links."""
    srv = LinkServer(lookup, port)
    try:
        srv.start()
    except OSError as e:
        log.error("remote links disabled: cannot listen on port %s (%s)", port, e)
        return None
    return srv


def start_dashboard(opts: Mapping, env: Mapping[str, str], bus, service) -> threading.Thread | None:
    """Keep the add-on's dashboard current in the background for the kids whose switch "On dashboard"
    is on (a switch change updates it at once), plus the button "Update dashboard" to do it at once."""
    token = env.get("SUPERVISOR_TOKEN")
    if not token:
        log.error("dashboard disabled: SUPERVISOR_TOKEN is not set")
        announce_button(bus, enabled=False, on_press=lambda: None)
        return None
    style = opts["dashboard_style"]
    card_url = None
    if style == "app":
        card_url, _ = frontend.install_card()
        if card_url is None:
            log.error("dashboard: card style App needs Home Assistant's config folder; using Home Assistant cards")
            style = "builtin"
    keeper = DashboardKeeper(service.dashboard_kids, style, opts["dashboard_language"],
                             opts["dashboard_title"], connect=lambda: HaWebSocket(token),
                             kid_dashboards=opts.get("kid_dashboard", False), features=opts.get("experimental"),
                             removed=service.dashboard_kids_off, card_url=card_url)
    runner = DashboardRunner(keeper, dashboard.FIRST_S, dashboard.EVERY_S)
    announce_button(bus, enabled=True, on_press=runner.trigger)
    service.set_dashboard_listener(runner.trigger)
    t = runner.start()
    log.info("dashboard: %s cards (%s); switch \"On dashboard\" on for %s", opts["dashboard_style"],
             opts["dashboard_language"], ", ".join(service.dashboard_kids()) or "nobody yet")
    return t


def start_telegram(opts: Mapping, env: Mapping[str, str], service) -> TelegramWorker | None:
    """Requests to the parents and their answers, through HA's telegram_bot integration."""
    parents = opts["parents"]
    token = env.get("SUPERVISOR_TOKEN")
    if not parents:
        log.info("Telegram: no parents configured; kid requests are refused")
        return None
    if not token:
        log.error("Telegram disabled: SUPERVISOR_TOKEN is not set")
        return None
    worker = TelegramWorker(service, lambda: HaWebSocket(token), parents, opts["telegram_config_entry_id"])
    worker.start()
    log.info("Telegram: requests go to %s", ", ".join(p["name"] for p in parents))
    return worker


def start_game_lock(opts: Mapping, env: Mapping[str, str], service) \
        -> tuple[GameLockWorker | None, PiholeReconciler | None]:
    """When a kid's time is up: switch the configured HA entities or call actions (worker, needs the
    Supervisor token), and put the PCs the kid is at and its devices into Pi-hole groups (reconciler)."""
    targets = {k: ts for k, ts in opts["game_lock"].items() if ts}
    entries = {k: es for k, es in opts.get("pihole_lock", {}).items() if es}
    url = opts.get("pihole_url", "")
    if entries and not url:
        log.error("game lock: Pi-hole entries skipped, the Pi-hole address is empty")
        entries = {}
    token = env.get("SUPERVISOR_TOKEN")
    if targets and not token:
        log.error("game lock: entity and action entries disabled, SUPERVISOR_TOKEN is not set")
        targets = {}
    worker = GameLockWorker(lambda: HaWebSocket(token), targets) if targets else None
    rec = None
    if entries:
        pihole = PiHole(url, opts.get("pihole_password", ""), opts.get("pihole_verify_tls", False))
        rec = PiholeReconciler(pihole, entries, opts.get("pc_clients", {}))
    if not worker and not rec:
        return None, None

    def on_lock(kid: str, locked: bool) -> None:
        if worker:
            worker.set(kid, locked)
        if rec:
            rec.set_locked(kid, locked)

    if rec:
        service.set_presence_listener(rec.set_presence)
    service.set_game_lock_listener(on_lock)
    for runner in (worker, rec):
        if runner:
            runner.start()
    every = {**{k: [t.label() for t in v] for k, v in targets.items()}}
    for k, v in entries.items():
        every.setdefault(k, []).extend(e.label() for e in v)
    log.info("game lock: %s", "; ".join(f"{k}: {', '.join(v)}" for k, v in every.items()))
    return worker, rec


def start_settings_page(store: Store, service, bus) -> SettingsServer | None:
    """The page "Screen time settings" in HA's sidebar (ingress); a save reloads the add-on's process."""
    api = SettingsApi(store, service, on_change=lambda: threading.Timer(1.0, reexec, (bus,)).start(),
                      pihole=PiHole, sensors=ha_sensors(os.environ))
    srv = SettingsServer(api, INGRESS_PORT)
    try:
        srv.start()
    except OSError as e:
        log.error("settings page disabled: cannot listen on port %s (%s)", INGRESS_PORT, e)
        return None
    return srv


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    raw = read_raw_options(OPTIONS_PATH)
    opts = tech_options(raw)
    broker = resolve_broker(opts, os.environ)
    log.info("using MQTT broker %s:%s as %s", broker["host"], broker["port"], broker["username"] or "(anonymous)")
    store = Store(opts["db_path"])
    opts.update(options_from_doc(load_settings(store, raw, supervisor_trim(os.environ),
                                               supervisor_options(os.environ))))
    bus = PahoBus(broker["host"], broker["port"], broker["username"], broker["password"],
                  client_id="tk-budget", will_topic=discovery.STATUS_TOPIC, will_payload="offline")
    phone = opts["familylink"]
    service = BudgetService(bus, store, SystemClock(), phone_kids=phone.keys(), link_base=opts["link_base_url"],
                            lang=opts["dashboard_language"], parents=opts["parents"],
                            features=opts["experimental"], dashboard_kids=opts["dashboard_kids"],
                            play_groups=opts["play_groups"], advanced=opts["advanced"],
                            game_lock_modes=opts["game_lock_modes"])
    poller = PhonePoller(phone, os.environ, _urllib_fetch)
    service.start()
    start_links(service.connect_url, opts["link_port"])
    start_settings_page(store, service, bus)
    AgentUpdates(bus, opts["dashboard_language"]).start(enabled=opts["experimental"]["remote_update"])
    start_dashboard(opts, os.environ, bus, service)
    start_telegram(opts, os.environ, service)
    start_game_lock(opts, os.environ, service)
    log.info("tk-budget running; known kids: %s", ", ".join(store.kids()) or "none yet")
    log.info("Family Link kids: %s", ", ".join(phone) or "none")
    while True:
        time.sleep(TICK_S)
        try:
            for kid, minutes in poller.poll().items():
                service.set_phone_minutes(kid, minutes)
        except Exception:
            log.exception("family link update failed")
        try:
            service.tick()
        except Exception:
            log.exception("tick failed")


if __name__ == "__main__":
    main()
