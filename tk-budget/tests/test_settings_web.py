"""The page "Screen time settings" over HTTP (spec 2026-12-15-settings-page-design.md)."""

import json
import urllib.error
import urllib.request

import pytest

from tk_budget import settings_doc as sd
from tk_budget.settings_web import SettingsApi, SettingsServer
from tk_budget.store import Store

from test_settings_doc import OLD


class FakeService:
    def __init__(self):
        self.removed = []

    def remove_kid(self, kid):
        self.removed.append(kid)

    def switch_play_group(self, kid, slug):
        self.switched = getattr(self, "switched", []) + [(kid, slug)]


@pytest.fixture
def web(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    store.set_config(sd.migrate(OLD))
    store.add_kid("kid-c")
    changes, svc = [], FakeService()
    api = SettingsApi(store, svc, on_change=lambda: changes.append(1),
                      pihole=lambda url, pw, tls: type("P", (), {"choices": lambda self: {
                          "groups": ["block-games"], "clients": [{"client": "pc1", "label": "pc1"}]}})(),
                      sensors=lambda: ["sensor.kid_a_daily_screen_time"])
    srv = SettingsServer(api, 0, allowed=("127.0.0.1",))
    srv.start()
    yield f"http://127.0.0.1:{srv.port}/", store, changes, svc, srv
    srv.stop()


def call(base, method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if r.headers.get_content_type() == "application/json" else raw)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


def test_page_and_config(web):
    base, *_ = web
    status, page = call(base, "GET", "")
    assert status == 200 and "api/config" in page and 'id="tabs"' in page
    status, cfg = call(base, "GET", "api/config")
    assert status == 200 and cfg["lang"] == "de"
    assert list(cfg["view"]["kids"]) == ["kid-a", "kid-b", "kid-c"]
    assert "secret" not in json.dumps(cfg)


def test_save_kid_and_invalid_save_changes_nothing(web):
    base, store, changes, *_ = web
    status, body = call(base, "PUT", "api/kid/kid-a", {"familylink": "", "game_lock": [{"entity": "switch.x"}]})
    assert status == 200 and body == {"ok": True} and changes == [1]
    assert store.get_config()["familylink"] == []
    before = store.get_config()
    status, body = call(base, "PUT", "api/kid/kid-a", {"familylink": "", "game_lock": [{"action": "nope"}]})
    assert status == 400 and body["field"] == "game_lock.0" and body["error"]
    assert store.get_config() == before and changes == [1]


def test_save_general(web):
    base, store, changes, *_ = web
    g = call(base, "GET", "api/config")[1]["view"]["general"]
    g.pop("pihole_has_password")
    g.update(pihole_password="", dashboard_language="en")
    assert call(base, "PUT", "api/general", g)[0] == 200
    doc = store.get_config()
    assert doc["dashboard_language"] == "en" and doc["pihole_password"] == "secret"


def test_remove_kid(web):
    base, store, changes, svc, _ = web
    assert call(base, "DELETE", "api/kid/kid-a")[0] == 200
    assert svc.removed == ["kid-a"] and changes == [1]
    assert all(e["kid"] != "kid-a" for e in store.get_config()["game_lock"])
    assert call(base, "DELETE", "api/kid/Bad%20Name")[0] == 400


def test_pihole_and_sensors(web):
    base, *_ = web
    assert call(base, "GET", "api/pihole")[1]["groups"] == ["block-games"]
    assert call(base, "GET", "api/sensors")[1] == {"sensors": ["sensor.kid_a_daily_screen_time"]}


def test_foreign_peer_refused(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    store.set_config(sd.migrate({}))
    srv = SettingsServer(SettingsApi(store, FakeService(), on_change=lambda: None), 0, allowed=("172.30.32.2",))
    srv.start()
    try:
        assert call(f"http://127.0.0.1:{srv.port}/", "GET", "api/config")[0] == 403
    finally:
        srv.stop()


def test_save_general_on_settings_saved_before_the_advanced_features(web):
    """0.24 stored its document without "advanced": saving keeps every feature on (an existing install)."""
    base, store, changes, *_ = web
    doc = store.get_config()
    doc.pop("advanced")
    store.set_config(doc)
    g = call(base, "GET", "api/config")[1]["view"]["general"]
    g.pop("pihole_has_password")
    g.pop("advanced", None)
    g.update(pihole_password="", dashboard_style="app")
    assert call(base, "PUT", "api/general", g)[0] == 200
    saved = store.get_config()
    assert saved["dashboard_style"] == "app" and all(saved["advanced"].values())


# --- played without play time --------------------------------------------------------------------

def _use_default_groups(store):
    doc = store.get_config()
    doc["play_groups"] = sd._default_play_groups()
    store.set_config(doc)


def _seen(store, items, kid="kid-c", host="pc1"):
    from datetime import datetime
    _use_default_groups(store)
    store.record_unmatched(kid, host, items, datetime(2026, 12, 22, 18, 0))


def _groups(store):
    return {g["name"]: g for g in store.get_config()["play_groups"]}


def test_get_unmatched_rows(web):
    base, store, changes, svc, _ = web
    _seen(store, [("/opt/g/game", "game"), ("/usr/bin/wine64-preloader", "HK.exe")])
    status, body = call(base, "GET", "api/unmatched")
    rows = {r["exe"]: r for r in body["rows"]}
    assert status == 200 and set(rows) == {"/opt/g/game", "/usr/bin/wine64-preloader"}
    assert rows["/opt/g/game"]["mask"] == ".*/game" and rows["/opt/g/game"]["group"] is None
    assert rows["/opt/g/game"]["kid"] == "kid-c" and rows["/opt/g/game"]["host"] == "pc1"
    assert rows["/usr/bin/wine64-preloader"]["mask"] is None and rows["/usr/bin/wine64-preloader"]["group"] == "Wine"


def test_rows_hidden_once_masked(web):
    base, store, changes, svc, _ = web
    _seen(store, [("/opt/g/game", "game")])
    assert call(base, "PUT", "api/unmatched/add", {"kid": "kid-c", "exe": "/opt/g/game", "group": "Steam"})[0] == 200
    assert call(base, "GET", "api/unmatched")[1]["rows"] == []


def test_add_to_existing_group(web):
    base, store, changes, svc, _ = web
    _seen(store, [("/opt/g/game", "game")])
    for _ in range(2):
        call(base, "PUT", "api/unmatched/add", {"kid": "kid-c", "exe": "/opt/g/game", "group": "Steam"})
    assert _groups(store)["Steam"]["masks"].split(";").count(".*/game") == 1
    assert changes  # saved and reloaded like the tab General


def test_add_creates_group(web):
    base, store, changes, svc, _ = web
    _seen(store, [("/opt/h/hk", "hk")])
    assert call(base, "PUT", "api/unmatched/add", {"kid": "kid-c", "exe": "/opt/h/hk", "group": "Heroic"})[0] == 200
    assert _groups(store)["Heroic"] == {"name": "Heroic", "masks": ".*/hk", "default": False}


def test_add_rejects_runner_and_bad_group(web):
    base, store, changes, svc, _ = web
    _use_default_groups(store)
    assert call(base, "PUT", "api/unmatched/add",
                {"kid": "kid-c", "exe": "/usr/bin/wine64-preloader", "group": "Wine"})[0] == 400
    assert call(base, "PUT", "api/unmatched/add", {"kid": "kid-c", "exe": "/opt/g/game", "group": "a;b"})[0] == 400


def test_ignore(web):
    base, store, changes, svc, _ = web
    _seen(store, [("/opt/g/game", "game")])
    assert call(base, "PUT", "api/unmatched/ignore", {"kid": "kid-c", "exe": "/opt/g/game"})[0] == 200
    assert call(base, "GET", "api/unmatched")[1]["rows"] == []


def test_play_switches_group(web):
    base, store, changes, svc, _ = web
    _use_default_groups(store)
    assert call(base, "PUT", "api/unmatched/play", {"kid": "kid-c", "group": "Wine"})[0] == 200
    assert svc.switched == [("kid-c", "wine")]
    assert call(base, "PUT", "api/unmatched/play", {"kid": "kid-c", "group": "Nope"})[0] == 400


def test_no_rows_while_play_time_off(web):
    base, store, changes, svc, _ = web
    _seen(store, [("/opt/g/game", "game")])
    doc = store.get_config()
    doc["advanced"] = {**doc.get("advanced", {}), "play_time": False}
    store.set_config(doc)
    assert call(base, "GET", "api/unmatched")[1]["rows"] == []


def test_page_has_the_unmatched_list_and_mask_chips(web):
    base, *_ = web
    status, page = call(base, "GET", "")
    assert status == 200
    for needle in ("api/unmatched", "api/unmatched/add", "api/unmatched/ignore", "api/unmatched/play",
                   '"Played without play time"', '"Gespielt ohne Spielzeit"', 'class: "chip"', "maskChips("):
        assert needle in page, needle


def test_add_switches_the_group_on_for_the_kid(web):
    base, store, changes, svc, _ = web
    _seen(store, [("/opt/h/hk", "hk")])
    call(base, "PUT", "api/unmatched/add", {"kid": "kid-c", "exe": "/opt/h/hk", "group": "New Shooter"})
    assert store.get_setting("kid-c", "play_group_new_shooter") == "ON"
