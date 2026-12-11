import json
import sys
import time
import types

import pytest

from tk_budget import cards, dashboard


class FakeHa:
    """HA WebSocket API stand-in: entity registry plus storage dashboards."""

    def __init__(self, kids=("kid-a",), dashboards=None):
        self.registry = []
        for kid in kids:
            for obj, eid in cards.default_ids(kid, phone=False).items():
                self.registry.append({"platform": "mqtt", "unique_id": f"tk_{kid}_{obj}", "entity_id": eid})
        self.dashboards = dashboards if dashboards is not None else {}
        self.configs = {}
        self.calls = []

    def __call__(self, type_, **kw):
        self.calls.append(type_)
        if type_ == "config/entity_registry/list":
            return self.registry
        if type_ == "lovelace/dashboards/list":
            return [{"id": f"id-{u}", "url_path": u, **d} for u, d in self.dashboards.items()]
        if type_ == "lovelace/dashboards/create":
            self.dashboards[kw["url_path"]] = kw
            return kw
        if type_ == "lovelace/dashboards/update":
            url = kw.pop("dashboard_id").removeprefix("id-")
            self.dashboards[url].update(kw)
            return self.dashboards[url]
        if type_ == "lovelace/dashboards/delete":
            url = kw["dashboard_id"].removeprefix("id-")
            del self.dashboards[url]
            self.configs.pop(url, None)
            return None
        if type_ == "lovelace/config":
            if kw["url_path"] not in self.configs:
                raise dashboard.HaError("config_not_found")
            return self.configs[kw["url_path"]]
        if type_ == "lovelace/config/save":
            self.configs[kw["url_path"]] = kw["config"]
            return None
        raise AssertionError(type_)


def view_cards(config):
    """All cards of the parents' dashboard's view, section by section."""
    return [c for s in config["views"][0]["sections"] for c in s["cards"]]


def test_creates_dashboard_with_one_card_per_kid():
    ha = FakeHa(kids=("kid-a", "kid-b"))
    res = dashboard.sync(ha, ["kid-a", "kid-b"], style="mushroom", lang="de")
    assert res.added == ["kid-a", "kid-b"] and res.missing == []
    d = ha.dashboards[dashboard.URL_PATH]
    assert d["title"] == "Bildschirmzeit" and d["show_in_sidebar"] is True
    titles = [c["cards"][0]["title"] for c in view_cards(ha.configs[dashboard.URL_PATH])
              if c["type"] == "vertical-stack"]
    assert titles == ["Bildschirmzeit kid-a", "Bildschirmzeit kid-b"]


def test_unchanged_config_is_not_saved_again():
    ha = FakeHa()
    dashboard.sync(ha, ["kid-a"])
    ha.calls.clear()
    res = dashboard.sync(ha, ["kid-a"])
    assert "lovelace/config/save" not in ha.calls and "lovelace/dashboards/create" not in ha.calls
    assert res.changed is False


def test_kid_without_entities_is_reported_and_skipped():
    ha = FakeHa(kids=("kid-a",))
    res = dashboard.sync(ha, ["kid-a", "kid-z"])
    assert res.added == ["kid-a"] and res.missing == ["kid-z"]
    sections = ha.configs[dashboard.URL_PATH]["views"][0]["sections"]
    assert len(sections) == 3  # kids overview, kid-a, hint


def test_uses_entity_ids_from_registry():
    ha = FakeHa()
    for e in ha.registry:
        if e["unique_id"] == "tk_kid-a_adjust_plus_15":
            e["entity_id"] = "button.screen_time_kid_a_15_min"
    dashboard.sync(ha, ["kid-a"], style="builtin")
    assert "button.screen_time_kid_a_15_min" in repr(ha.configs[dashboard.URL_PATH])


def test_no_kids_touches_nothing():
    ha = FakeHa()
    res = dashboard.sync(ha, [])
    assert ha.calls == ["lovelace/dashboards/list"] and res.changed is False  # only looks


def test_title_follows_language_unless_set():
    ha = FakeHa()
    dashboard.sync(ha, ["kid-a"], lang="en")
    assert ha.dashboards[dashboard.URL_PATH]["title"] == "Screen time"
    ha2 = FakeHa()
    dashboard.sync(ha2, ["kid-a"], title="Kids")
    assert ha2.dashboards[dashboard.URL_PATH]["title"] == "Kids"


def test_existing_dashboard_is_reused():
    ha = FakeHa(dashboards={dashboard.URL_PATH: {"title": "old"}})
    dashboard.sync(ha, ["kid-a"])
    assert "lovelace/dashboards/create" not in ha.calls
    assert dashboard.URL_PATH in ha.configs


def test_invalid_style_raises():
    with pytest.raises(ValueError):
        dashboard.sync(FakeHa(), ["kid-a"], style="fancy")


# --- background keeper and WebSocket client ------------------------------------------------------

class Closing(FakeHa):
    closed = 0

    def close(self):
        self.closed += 1


def test_keeper_logs_errors_once_and_recovers(caplog):
    ha = Closing()
    fail = [True]

    def connect():
        if fail[0]:
            raise OSError("connection refused")
        return ha

    k = dashboard.DashboardKeeper(["kid-a"], "builtin", "en", None, connect)
    caplog.set_level("INFO")
    assert k.run_once() is None and k.run_once() is None
    assert sum("dashboard update failed" in r.message for r in caplog.records) == 1
    fail[0] = False
    res = k.run_once()
    assert res.added == ["kid-a"] and ha.closed == 1
    assert any("cards for kid-a" in r.message for r in caplog.records)


class FakeSocket:
    def __init__(self, replies):
        self.replies = [json.dumps(r) for r in replies]
        self.sent = []

    def recv(self):
        return self.replies.pop(0)

    def send(self, s):
        self.sent.append(json.loads(s))

    def close(self):
        pass


def ws_with(monkeypatch, replies):
    sock = FakeSocket(replies)
    monkeypatch.setitem(sys.modules, "websocket", types.SimpleNamespace(create_connection=lambda url, timeout: sock))
    return sock


def test_ws_auth_and_call(monkeypatch):
    sock = ws_with(monkeypatch, [{"type": "auth_required"}, {"type": "auth_ok"},
                                 {"type": "event", "id": 9},
                                 {"id": 1, "type": "result", "success": True, "result": [1, 2]},
                                 {"id": 2, "type": "result", "success": False,
                                  "error": {"code": "config_not_found", "message": "No config"}}])
    ws = dashboard.HaWebSocket("tok")
    assert sock.sent[0] == {"type": "auth", "access_token": "tok"}
    assert ws("lovelace/dashboards/list") == [1, 2]
    assert sock.sent[1] == {"id": 1, "type": "lovelace/dashboards/list"}
    with pytest.raises(dashboard.HaError, match="config_not_found"):
        ws("lovelace/config", url_path="screen-time")


def test_ws_auth_failure(monkeypatch):
    ws_with(monkeypatch, [{"type": "auth_required"}, {"type": "auth_invalid", "message": "bad token"}])
    with pytest.raises(dashboard.HaError, match="bad token"):
        dashboard.HaWebSocket("tok")


# --- "Update dashboard" button -------------------------------------------------------------------

from tk_protocol.bus import InMemoryBus  # noqa: E402


def test_button_announced_and_press_triggers():
    bus = InMemoryBus()
    pressed = []
    dashboard.announce_button(bus, enabled=True, on_press=lambda: pressed.append(1))
    cfg = json.loads(bus.retained[dashboard.BUTTON_DISCOVERY_TOPIC])
    assert cfg["command_topic"] == dashboard.PRESS_TOPIC and cfg["entity_category"] == "config"
    assert cfg["unique_id"] == dashboard.BUTTON_UNIQUE_ID and cfg["name"] == "Update dashboard"
    bus.publish(dashboard.PRESS_TOPIC, "PRESS")
    assert pressed == [1]


def test_button_removed_without_kids():
    bus = InMemoryBus()
    bus.publish(dashboard.BUTTON_DISCOVERY_TOPIC, "{}", retain=True)
    dashboard.announce_button(bus, enabled=False, on_press=lambda: pytest.fail("subscribed"))
    assert dashboard.BUTTON_DISCOVERY_TOPIC not in bus.retained
    bus.publish(dashboard.PRESS_TOPIC, "PRESS")


def test_press_is_not_replayed_from_retained():
    bus = InMemoryBus()
    bus.publish(dashboard.PRESS_TOPIC, "PRESS", retain=True)
    pressed = []
    dashboard.announce_button(bus, enabled=True, on_press=lambda: pressed.append(1))
    assert pressed == []


def test_button_card_on_dashboard_when_registered():
    ha = FakeHa()
    ha.registry.append({"platform": "mqtt", "unique_id": dashboard.BUTTON_UNIQUE_ID,
                        "entity_id": "button.tk_budget_update_dashboard"})
    dashboard.sync(ha, ["kid-a"])
    *_, hint, last = view_cards(ha.configs[dashboard.URL_PATH])
    assert last["entity"] == "button.tk_budget_update_dashboard"
    assert "Update dashboard" in hint["content"]


def test_runner_runs_on_trigger_without_waiting():
    runs = []

    class K:
        def run_once(self, manual=False):
            runs.append(manual)

    r = dashboard.DashboardRunner(K(), first_s=3600, every_s=3600)
    r.start()
    r.trigger()
    for _ in range(200):
        if runs:
            break
        time.sleep(0.01)
    assert runs == [True]


def test_keeper_logs_manual_run_even_if_unchanged(caplog):
    ha = Closing()
    k = dashboard.DashboardKeeper(["kid-a"], "builtin", "en", None, lambda: ha)
    k.run_once()
    caplog.set_level("INFO")
    caplog.clear()
    k.run_once(manual=True)
    assert any("cards for kid-a" in r.message for r in caplog.records)


@pytest.mark.parametrize("lang, words", [("de", "alle 5 Minuten automatisch"), ("en", "every 5 minutes")])
def test_hint_says_renewed_every_5_minutes(lang, words):
    ha = FakeHa()
    dashboard.sync(ha, ["kid-a"], lang=lang)
    hint = view_cards(ha.configs[dashboard.URL_PATH])[-1]
    assert hint["type"] == "markdown" and words in hint["content"]
    assert "Update dashboard" not in hint["content"]  # no button registered yet
    assert dashboard.EVERY_S == 300


# --- kid dashboards ------------------------------------------------------------------------------

def test_kid_dashboard_created_and_template_free():
    ha = FakeHa(kids=("kid_a", "kid-b"))
    ha.registry = [r for r in ha.registry if not r["unique_id"].startswith("tk_kid-b_")]  # kid-b: no entities
    res = dashboard.sync(ha, ["kid_a", "kid-b"], lang="de", kid_dashboards=True)
    assert res.added == ["kid_a"] and res.missing == ["kid-b"]
    d = ha.dashboards["kid-a-tk-budget"]
    assert d["title"] == "Bildschirmzeit kid_a" and d["icon"] == "mdi:account-child" and d["require_admin"] is False
    assert "kid-b-tk-budget" not in ha.dashboards
    view_cards = ha.configs["kid-a-tk-budget"]["views"][0]["cards"]
    assert len(view_cards) == 1 and view_cards[0] == cards.card(
        "kid_a", cards.default_ids("kid_a").get, "kid", "de")
    text = json.dumps(ha.configs["kid-a-tk-budget"])
    assert "{{" not in text and "{%" not in text
    ha.calls.clear()
    dashboard.sync(ha, ["kid_a", "kid-b"], lang="de", kid_dashboards=True)
    assert "lovelace/config/save" not in ha.calls                    # unchanged: not saved again


def test_kid_dashboard_replaces_old_screen_time_kid_dashboard():
    ha = FakeHa(kids=("kid_a",), dashboards={"screen-time-kid-a": {"title": "kid_a"}, "mine": {"title": "x"}})
    ha.configs["screen-time-kid-a"] = {"title": "kid_a"}
    res = dashboard.sync(ha, ["kid_a"], kid_dashboards=True)
    assert set(ha.dashboards) == {dashboard.URL_PATH, "kid-a-tk-budget", "mine"}
    assert res.changed is True


def test_kid_dashboard_off_by_default():
    ha = FakeHa()
    dashboard.sync(ha, ["kid-a"])
    assert set(ha.dashboards) == {dashboard.URL_PATH}


def test_dashboard_appends_experimental_card():
    ha = FakeHa(kids=("kid-a", "kid-b"))
    features = {"end_sessions": True}
    dashboard.sync(ha, ["kid-a", "kid-b"], lang="de", features=features, kid_dashboards=True)
    kid_sections = ha.configs[dashboard.URL_PATH]["views"][0]["sections"][1:-1]
    exp_a = cards.experimental_card("kid-a", cards.default_ids("kid-a").get, "builtin", "de", features)
    exp_b = cards.experimental_card("kid-b", cards.default_ids("kid-b").get, "builtin", "de", features)
    main_a = cards.card("kid-a", cards.default_ids("kid-a").get, "builtin", "de")
    main_b = cards.card("kid-b", cards.default_ids("kid-b").get, "builtin", "de")
    # one stack per kid, in its own column: the experimental card stays below its kid's card
    full = {"columns": "full"}
    assert [s["cards"] for s in kid_sections] == [
        [{"type": "vertical-stack", "cards": [main_a, exp_a], "grid_options": full}],
        [{"type": "vertical-stack", "cards": [main_b, exp_b], "grid_options": full}]]
    for kid in ("kid-a", "kid-b"):
        assert "Experimentell" not in json.dumps(ha.configs[f"{kid}-tk-budget"])


def test_dashboard_without_features_has_no_experimental_card():
    ha = FakeHa()
    dashboard.sync(ha, ["kid-a"], lang="en")
    assert "Experimental" not in json.dumps(ha.configs[dashboard.URL_PATH])


# --- switch "On dashboard": kids come and go -----------------------------------------------------

def test_sync_without_kids_creates_nothing():
    ha = FakeHa()
    dashboard.sync(ha, [])
    assert "lovelace/dashboards/create" not in ha.calls and ha.configs == {}


def test_sync_without_kids_empties_the_existing_dashboard():
    ha = FakeHa()
    dashboard.sync(ha, ["kid-a"])
    dashboard.sync(ha, [])
    assert [c for c in view_cards(ha.configs[dashboard.URL_PATH]) if c["type"] != "markdown"] == []


def test_sync_deletes_the_kid_dashboard_of_a_kid_switched_off():
    ha = FakeHa(kids=("kid-a", "kid-b"))
    dashboard.sync(ha, ["kid-a", "kid-b"], kid_dashboards=True)
    assert dashboard.kid_url_path("kid-b") in ha.dashboards
    res = dashboard.sync(ha, ["kid-a"], kid_dashboards=True, removed=["kid-b"])
    assert dashboard.kid_url_path("kid-b") not in ha.dashboards and res.changed
    assert dashboard.kid_url_path("kid-a") in ha.dashboards


def test_keeper_reads_the_kids_at_each_run():
    ha = Closing(kids=("kid-a", "kid-b"))
    on = [["kid-a"]]
    k = dashboard.DashboardKeeper(lambda: on[0], "builtin", "en", None, lambda: ha)
    assert k.run_once().added == ["kid-a"]
    on[0] = ["kid-a", "kid-b"]
    assert k.run_once().added == ["kid-a", "kid-b"]
    on[0] = []
    k.run_once()  # every switch off: the dashboard stays, without cards
    assert [c for c in view_cards(ha.configs[dashboard.URL_PATH]) if c["type"] != "markdown"] == []


def test_kid_dashboard_has_a_friendly_title_and_keeps_it_current():
    ha = FakeHa(kids=("kid_a",))
    ha.dashboards["kid-a-tk-budget"] = {"url_path": "kid-a-tk-budget", "title": "kid_a-tk-budget"}
    dashboard.sync(ha, ["kid_a"], kid_dashboards=True, lang="de")
    assert ha.dashboards["kid-a-tk-budget"]["title"] == "Bildschirmzeit kid_a"


def overview(config):
    first = config["views"][0]["sections"][0]
    return first if first["cards"][0].get("heading") in ("Kids", "Kinder") else None


def test_kids_overview_on_top_over_the_whole_width():
    ha = FakeHa(kids=("kid-a", "kid-b"))
    dashboard.sync(ha, ["kid-a"], removed=["kid-b"], lang="de")
    view = ha.configs[dashboard.URL_PATH]["views"][0]
    assert view["type"] == "sections"
    ov = overview(ha.configs[dashboard.URL_PATH])
    assert ov["column_span"] == view["max_columns"]
    tiles = ov["cards"][1]["cards"]
    assert [x["entity"] for x in tiles] == ["switch.tk_kid_a_on_dashboard", "switch.tk_kid_b_on_dashboard"]
    assert [x["name"] for x in tiles] == ["kid-a", "kid-b"]
    assert all(x["tap_action"] == {"action": "toggle"} and "agents" in x["state_content"] for x in tiles)
    # then one column per kid that is on
    kid_sections = view["sections"][1:-1]
    assert len(kid_sections) == 1 and kid_sections[0]["cards"][0]["type"] == "vertical-stack"


def test_kids_overview_keeps_the_dashboard_when_every_kid_is_off():
    ha = FakeHa(kids=("kid-a",))
    dashboard.sync(ha, [], removed=["kid-a"])
    ov = overview(ha.configs[dashboard.URL_PATH])
    assert [x["entity"] for x in ov["cards"][1]["cards"]] == ["switch.tk_kid_a_on_dashboard"]


def with_update_entities(ha):
    ha.registry += [{"platform": "mqtt", "unique_id": "tk_budget_update_agents", "entity_id": "button.tk_budget_update_agents"},
                    {"platform": "mqtt", "unique_id": "tk_budget_agent_update", "entity_id": "sensor.tk_budget_agent_update"}]
    return ha


def test_kids_overview_has_the_agent_update_row_when_on():
    ha = with_update_entities(FakeHa(kids=("kid-a",)))
    dashboard.sync(ha, ["kid-a"], lang="de", features={"remote_update": True})
    ov = overview(ha.configs[dashboard.URL_PATH])
    row = ov["cards"][2]
    button, sensor = row["cards"]
    assert button["entity"] == "button.tk_budget_update_agents"
    assert button["tap_action"]["action"] == "perform-action" and button["tap_action"]["perform_action"] == "button.press"
    assert button["tap_action"]["target"] == {"entity_id": "button.tk_budget_update_agents"}
    assert "confirmation" in button["tap_action"]
    assert sensor["entity"] == "sensor.tk_budget_agent_update"


def test_kids_overview_without_the_update_row_when_off_or_missing():
    ha = with_update_entities(FakeHa(kids=("kid-a",)))
    dashboard.sync(ha, ["kid-a"], features={"remote_update": False})
    assert len(overview(ha.configs[dashboard.URL_PATH])["cards"]) == 2
    ha = FakeHa(kids=("kid-a",))
    dashboard.sync(ha, ["kid-a"], features={"remote_update": True})
    assert len(overview(ha.configs[dashboard.URL_PATH])["cards"]) == 2
