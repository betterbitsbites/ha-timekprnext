import json
import logging
import socket

import pytest

from tk_budget.main import SUPERVISOR_MQTT_URL, load_options, resolve_broker, start_links

SERVICE = {"result": "ok", "data": {"host": "core-mosquitto", "port": 1883, "ssl": False,
                                    "protocol": "3.1.1", "username": "addons", "password": "secret"}}


class FakeFetch:
    def __init__(self, response=SERVICE):
        self.response = response
        self.calls = []

    def __call__(self, url, headers):
        self.calls.append((url, headers))
        return json.dumps(self.response)


def opts(**over):
    base = {"db_path": "/data/x.db"}
    base.update(over)
    return base


def test_options_override_wins():
    fetch = FakeFetch()
    b = resolve_broker(opts(broker_host="mq.lan", broker_port=1884, broker_user="u", broker_password="p"),
                       {"SUPERVISOR_TOKEN": "t"}, fetch)
    assert b == {"host": "mq.lan", "port": 1884, "username": "u", "password": "p"}
    assert fetch.calls == []


def test_supervisor_service_used_when_no_override():
    fetch = FakeFetch()
    b = resolve_broker(opts(), {"SUPERVISOR_TOKEN": "tok"}, fetch)
    assert b == {"host": "core-mosquitto", "port": 1883, "username": "addons", "password": "secret"}
    assert fetch.calls == [(SUPERVISOR_MQTT_URL, {"Authorization": "Bearer tok"})]


def test_no_token_and_no_override_exits():
    with pytest.raises(SystemExit, match="MQTT service not available"):
        resolve_broker(opts(), {}, FakeFetch())


def test_ssl_service_rejected():
    svc = {"result": "ok", "data": dict(SERVICE["data"], ssl=True)}
    with pytest.raises(SystemExit, match="TLS"):
        resolve_broker(opts(), {"SUPERVISOR_TOKEN": "t"}, FakeFetch(svc))


def test_service_error_exits():
    with pytest.raises(SystemExit, match="MQTT service not available"):
        resolve_broker(opts(), {"SUPERVISOR_TOKEN": "t"}, FakeFetch({"result": "error", "message": "no"}))


def test_empty_option_strings_mean_unset(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps(opts(broker_host="", broker_user="", broker_password="")))
    o = load_options(str(p))
    assert o["broker_host"] is None and o["broker_user"] is None and o["broker_password"] is None
    fetch = FakeFetch()
    assert resolve_broker(o, {"SUPERVISOR_TOKEN": "t"}, fetch)["host"] == "core-mosquitto"


def test_options_without_kids_and_leftover_kids_ignored(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({"db_path": "/data/x.db"}))
    assert "kids" not in load_options(str(p))
    p.write_text(json.dumps({"db_path": "/data/x.db", "kids": ["kid-a"]}))
    assert "kids" not in load_options(str(p))


def test_familylink_option_mapped_and_filtered(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({"familylink": [
        {"kid": "kid-a", "entity": " sensor.x "},
        {"kid": "Bad Kid", "entity": "sensor.y"},
        {"kid": "kid-b", "entity": "  "},
    ]}))
    assert load_options(str(p))["familylink"] == {"kid-a": "sensor.x"}
    p.write_text(json.dumps({}))
    assert load_options(str(p))["familylink"] == {}


def test_link_port_option(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({}))
    assert load_options(str(p))["link_port"] == 8099
    p.write_text(json.dumps({"link_port": 8123}))
    assert load_options(str(p))["link_port"] == 8123


def test_config_yaml_maps_link_port():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "config.yaml").read_text()
    assert "version:" in text
    # Inside the add-on the port stays 8099 (saved options keep link_port: 8099);
    # only the host side moves to the less common 8199.
    assert "link_port: 8099" in text and "link_port: port" in text
    assert '"8099/tcp": 8199' in text and "ports_description:" in text


def test_start_links_bind_failure_is_logged_not_fatal(caplog):
    with socket.socket() as busy:
        busy.bind(("0.0.0.0", 0))
        busy.listen()
        with caplog.at_level(logging.ERROR, logger="tk_budget"):
            assert start_links(lambda kid, host: None, busy.getsockname()[1]) is None
    assert any("remote links disabled" in r.getMessage() for r in caplog.records)


def test_link_base_url_option(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({}))
    assert load_options(str(p))["link_base_url"] == "http://homeassistant.local:8199"
    p.write_text(json.dumps({"link_base_url": " http://192.168.1.5:8199/ "}))
    assert load_options(str(p))["link_base_url"] == "http://192.168.1.5:8199"
    p.write_text(json.dumps({"link_base_url": ""}))
    assert load_options(str(p))["link_base_url"] == ""


def test_link_base_url_default_is_the_host_port():
    assert DEFAULT_LINK_BASE_URL == "http://homeassistant.local:8199"
    assert _sd.migrate({})["link_base_url"] == DEFAULT_LINK_BASE_URL


# --- "Add to dashboard" --------------------------------------------------------------------------

def test_dashboard_options(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({}))
    o = load_options(str(p))
    assert (o["dashboard_kids"], o["dashboard_style"], o["dashboard_language"], o["dashboard_title"]) == \
        ([], "builtin", "en", None)
    p.write_text(json.dumps({"dashboard_kids": [" kid-a ", "kid-a", "Bad Name", ""], "dashboard_style": "mushroom",
                             "dashboard_language": "de", "dashboard_title": " Kids "}))
    o = load_options(str(p))
    assert (o["dashboard_kids"], o["dashboard_style"], o["dashboard_language"], o["dashboard_title"]) == \
        (["kid-a"], "mushroom", "de", "Kids")
    p.write_text(json.dumps({"dashboard_style": "fancy", "dashboard_language": "fr"}))
    o = load_options(str(p))
    assert (o["dashboard_style"], o["dashboard_language"]) == ("builtin", "en")


def test_dockerfile_has_websocket_client():
    from pathlib import Path
    assert "websocket-client" in (Path(__file__).resolve().parents[1] / "Dockerfile").read_text()


def test_parent_options(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({}))
    o = load_options(str(p))
    assert (o["parents"], o["telegram_config_entry_id"], o["kid_dashboard"]) == ([], None, False)
    p.write_text(json.dumps({
        "parents": [{"name": " Parent A ", "telegram_id": 111}, {"name": "Parent B", "telegram_id": "222"},
                    {"name": "", "telegram_id": 333}, {"name": "No id", "telegram_id": ""},
                    {"name": "Bad id", "telegram_id": "abc"}, "junk", {"name": "Twice", "telegram_id": 111}],
        "telegram_config_entry_id": " 01JABC ", "kid_dashboard": True}))
    o = load_options(str(p))
    assert o["parents"] == [{"name": "Parent A", "telegram_id": 111}, {"name": "Parent B", "telegram_id": 222}]
    assert (o["telegram_config_entry_id"], o["kid_dashboard"]) == ("01JABC", True)


def test_config_yaml_version():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "config.yaml").read_text()
    assert 'version: "0.27.6"' in text


def test_start_telegram_needs_parents_and_token():
    from tk_budget.main import start_telegram

    class Svc:
        import queue
        outbox = queue.Queue()

    assert start_telegram({"parents": [], "telegram_config_entry_id": None}, {"SUPERVISOR_TOKEN": "t"}, Svc()) is None
    assert start_telegram({"parents": [{"name": "A", "telegram_id": 1}], "telegram_config_entry_id": None},
                          {}, Svc()) is None


EXPERIMENTAL_KEYS = ["remote_connect", "end_sessions", "screenshot", "screenshot_notify_kid", "remote_update", "window_title", "messages", "package_manager"]


def _experimental(tmp_path, raw):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({} if raw is ... else {"experimental": raw}))
    return load_options(str(p))["experimental"]


def test_experimental_defaults_when_missing(tmp_path):
    off = {"remote_connect": False, "end_sessions": False, "screenshot": False, "screenshot_notify_kid": True,
           "remote_update": False, "window_title": False, "messages": False, "package_manager": False}
    assert _experimental(tmp_path, ...) == off
    assert _experimental(tmp_path, None) == off


def test_experimental_only_true_counts(tmp_path):
    got = _experimental(tmp_path, {"remote_connect": True, "end_sessions": "yes", "screenshot": 1,
                                   "screenshot_notify_kid": False, "remote_update": True})
    assert got == {"remote_connect": True, "end_sessions": False, "screenshot": False,
                   "screenshot_notify_kid": False, "remote_update": True, "window_title": False, "messages": False, "package_manager": False}


def test_experimental_defaults_and_page_labels():
    from pathlib import Path
    assert EXPERIMENTAL_DEFAULTS == {"remote_connect": False, "end_sessions": False, "screenshot": False,
                                     "screenshot_notify_kid": True, "remote_update": False, "window_title": False,
                                     "messages": False, "package_manager": False}
    assert list(EXPERIMENTAL_DEFAULTS) == EXPERIMENTAL_KEYS
    page = (Path(__file__).resolve().parents[1] / "tk_budget" / "web" / "settings.html").read_text()
    for k in EXPERIMENTAL_KEYS:
        assert page.count(f" {k}: ") == 2, k   # an English and a German label


class DashService:
    def __init__(self):
        self.listener = None

    def set_dashboard_listener(self, fn):
        self.listener = fn

    def dashboard_kids(self):
        return []

    def dashboard_kids_off(self):
        return []


def test_dashboard_runs_with_no_kid_on_and_follows_the_switch(monkeypatch):
    from tk_budget import dashboard, main
    from tk_protocol.bus import InMemoryBus
    started = []
    monkeypatch.setattr(dashboard.DashboardRunner, "start", lambda self: started.append(self) or "thread")
    svc = DashService()
    opts = {"dashboard_kids": [], "dashboard_style": "builtin", "dashboard_language": "en", "dashboard_title": None}
    assert main.start_dashboard(opts, {"SUPERVISOR_TOKEN": "t"}, InMemoryBus(), svc) == "thread"
    assert svc.listener == started[0].trigger


def test_dashboard_needs_the_supervisor_token():
    from tk_budget import main
    from tk_protocol.bus import InMemoryBus
    svc = DashService()
    opts = {"dashboard_kids": ["kid-a"], "dashboard_style": "builtin", "dashboard_language": "en",
            "dashboard_title": None}
    assert main.start_dashboard(opts, {}, InMemoryBus(), svc) is None and svc.listener is None


def test_config_yaml_only_technical_options_and_the_page():
    """From 0.23.0 the add-on's configuration holds only the technical options; the rest is on the
    page "Screen time settings" (ingress)."""
    from pathlib import Path
    import yaml
    root = Path(__file__).resolve().parents[1]
    cfg = yaml.safe_load((root / "config.yaml").read_text())
    assert tuple(cfg["schema"]) == TECH_KEYS
    assert cfg["options"] == {"db_path": "/data/tk-budget.db", "link_port": 8099}
    assert (cfg["ingress"], cfg["ingress_port"], cfg["panel_title"]) == (True, INGRESS_PORT, "Screen time settings")
    assert cfg["panel_icon"].startswith("mdi:") and cfg["panel_admin"] is True and "hassio_api" not in cfg
    for lang in ("en", "de"):
        tr = yaml.safe_load((root / "translations" / f"{lang}.yaml").read_text())["configuration"]
        assert set(tr) == set(TECH_KEYS)


# --- settings from the database (spec 2026-12-15-settings-page-design.md) ------------------------------

from tk_budget import settings_doc as _sd  # noqa: E402
from tk_budget.main import INGRESS_PORT, TECH_KEYS, load_settings, options_from_doc  # noqa: E402
from tk_budget.settings_doc import DEFAULT_LINK_BASE_URL, EXPERIMENTAL_DEFAULTS  # noqa: E402
from tk_budget.store import Store  # noqa: E402

FULL = {"db_path": "/data/x.db", "link_port": 8099, "broker_host": "", "dashboard_language": "de",
        "familylink": [{"kid": "kid-a", "entity": "sensor.x"}], "pihole_url": "http://pi.hole",
        "pihole_password": "pw", "game_lock": [{"kid": "kid-a", "pihole_client": "c", "pihole_group": "g"}]}


def test_first_start_migrates_once_and_trims_the_options(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    posted = []
    doc = load_settings(store, FULL, trim=posted.append)
    assert store.get_config() == doc and doc["pihole_password"] == "pw"
    assert posted == [{k: FULL[k] for k in TECH_KEYS if k in FULL}]
    # the next start: the database wins, nothing is migrated or trimmed again
    posted.clear()
    store.set_config(_sd.apply_kid(doc, "kid-a", {"familylink": "", "game_lock": []}))
    again = load_settings(store, {"db_path": "/data/x.db", "link_port": 8099}, trim=posted.append)
    assert again["familylink"] == [] and posted == []


def test_trim_failure_keeps_the_database_and_is_retried(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))

    def fail(_):
        raise OSError("supervisor down")

    load_settings(store, FULL, trim=fail)
    assert store.get_config()["familylink"] == FULL["familylink"]
    posted = []
    load_settings(store, {**FULL, "familylink": []}, trim=posted.append)   # old keys still there: retry
    assert posted and store.get_config()["familylink"] == FULL["familylink"]  # the database still wins


def test_options_from_doc_equals_the_old_options(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps(FULL))
    old = load_options(str(p))
    new = options_from_doc(_sd.migrate(FULL))
    for k, v in new.items():
        assert old[k] == v, k


def test_migration_reads_the_options_from_the_supervisor(tmp_path):
    """From 0.23.0 options.json has only the technical options; the old settings come from
    /addons/self/info, which returns the stored options unchecked."""
    store = Store(str(tmp_path / "db.sqlite"))
    posted = []
    doc = load_settings(store, {"db_path": "/data/x.db", "link_port": 8099}, trim=posted.append,
                        fetch_raw=lambda: FULL)
    assert doc["familylink"] == FULL["familylink"] and store.get_config() == doc
    assert posted == [{"db_path": "/data/x.db", "link_port": 8099, "broker_host": ""}]


def test_supervisor_unreachable_on_the_first_start_stores_nothing(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))

    def down():
        raise OSError("no supervisor")

    doc = load_settings(store, {"db_path": "/data/x.db"}, trim=lambda o: None, fetch_raw=down)
    assert store.get_config() is None and doc["game_lock"] == []   # defaults for now, retried next start


def test_trim_only_while_old_settings_are_stored(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    store.set_config(_sd.migrate({}))
    posted = []
    load_settings(store, {"db_path": "/d"}, trim=posted.append, fetch_raw=lambda: {"db_path": "/d", "link_port": 8099})
    assert posted == []


def test_supervisor_options_reads_info():
    from tk_budget.main import supervisor_options
    seen = []

    def fetch(url, headers):
        seen.append((url, headers))
        return json.dumps({"result": "ok", "data": {"options": {"familylink": []}}}).encode()

    assert supervisor_options({"SUPERVISOR_TOKEN": "t"}, fetch)() == {"familylink": []}
    assert seen == [("http://supervisor/addons/self/info", {"Authorization": "Bearer t"})]
    with pytest.raises(OSError):
        supervisor_options({}, fetch)()
    with pytest.raises(OSError):
        supervisor_options({"SUPERVISOR_TOKEN": "t"}, lambda u, h: b'{"result": "error", "message": "no"}')()


def test_ha_sensors_lists_sensor_entities():
    from tk_budget.main import ha_sensors
    states = [{"entity_id": "sensor.kid_a_daily_screen_time"}, {"entity_id": "switch.x"}, {"state": "1"}]
    assert ha_sensors({"SUPERVISOR_TOKEN": "t"}, lambda u, h: json.dumps(states).encode())() == \
        ["sensor.kid_a_daily_screen_time"]
    assert ha_sensors({}, None)() == []


def test_reexec_closes_mqtt_and_restarts_the_process(monkeypatch):
    import sys as _sys
    from tk_budget import main
    calls = []

    class Bus:
        def stop(self):
            calls.append("stop")

    monkeypatch.setattr(main.os, "execv", lambda exe, argv: calls.append(argv))
    main.reexec(Bus())
    assert calls == ["stop", [_sys.executable, "-m", "tk_budget.main"]]


def test_settings_page_port_taken_is_logged_not_fatal(monkeypatch, tmp_path):
    from tk_budget import main
    monkeypatch.setattr(main.SettingsServer, "start", lambda self: (_ for _ in ()).throw(OSError("in use")))
    assert main.start_settings_page(Store(str(tmp_path / "db.sqlite")), object(), object()) is None


def test_game_lock_modes_only_with_the_feature():
    doc = _sd.migrate({"advanced": {"game_lock": True}, "game_lock_mode": {"kid-a": "running", "kid-b": "x"}})
    assert options_from_doc(doc)["game_lock_modes"] == {"kid-a": "running"}
    doc["advanced"]["game_lock"] = False
    assert options_from_doc(doc)["game_lock_modes"] == {}


def test_stored_settings_are_migrated_at_start(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    store.set_config({**_sd.migrate({}), "play_groups": [{"name": "Steam", "masks": ".*/x", "default": True}],
                      "play_groups_offered": ["Steam"]})
    doc = load_settings(store, {"db_path": "/d"}, trim=lambda o: None)
    assert "Windows games" in [g["name"] for g in doc["play_groups"]]
