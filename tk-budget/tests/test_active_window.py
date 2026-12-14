"""Active window on the parents' dashboard (add-on option experimental.window_title)."""

import json

from tk_budget import cards, discovery
from tk_budget.main import load_options
from tk_budget.service import BudgetService
from tk_budget.store import Store
from tk_protocol import topics
from tk_protocol.bus import InMemoryBus
from tk_protocol.clock import FixedClock
from tk_protocol.payloads import Sessions, Settings

from test_service import KID, MONDAY

CONFIG_TOPIC = f"homeassistant/sensor/tk_{KID}/active_window/config"


def make(tmp_path, on):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    svc = BudgetService(bus, store, FixedClock(MONDAY), features={"window_title": on})
    svc.start()
    return bus, svc


def report(bus, host, window, app="", state="active"):
    bus.publish(topics.sessions(host, KID), Sessions(count=1, locked=0, state=state, kind="wayland",
                                                     window=window, window_app=app).to_json(), retain=True)


def state(bus):
    return json.loads(bus.retained[discovery.state_topic(KID)])


def test_option_off_by_default(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({"experimental": {}}))
    assert load_options(str(p))["experimental"]["window_title"] is False


def test_switched_on_announces_sensor_and_tells_agents(tmp_path):
    bus, _ = make(tmp_path, True)
    cfg = json.loads(bus.retained[CONFIG_TOPIC])
    assert cfg["name"] == "Active window" and cfg["unique_id"] == f"tk_{KID}_active_window"
    assert cfg["device"]["identifiers"] == discovery._parents_device(KID)["identifiers"]
    assert cfg["value_template"] == "{{ value_json.window or 'none' }}"
    assert Settings.from_json(bus.retained[topics.settings(KID)]).window_title is True


def test_window_of_the_first_pc_with_one(tmp_path):
    bus, _ = make(tmp_path, True)
    report(bus, "pc2", "Minecraft 1.21", "java")
    report(bus, "pc1", "")
    s = state(bus)
    assert (s["window"], s["window_app"], s["window_host"]) == ("Minecraft 1.21", "java", "pc2")
    assert s["window_by_host"] == {"pc2": {"window": "Minecraft 1.21", "app": "java"}}
    assert [w["window"] for w in s["where"]] == ["", "Minecraft 1.21"]


def test_switched_off_removes_sensor_and_hides_titles(tmp_path):
    bus, _ = make(tmp_path, False)
    assert bus.retained.get(CONFIG_TOPIC, "") == ""
    assert Settings.from_json(bus.retained[topics.settings(KID)]).window_title is False
    report(bus, "pc1", "left over from before", "x")   # an agent that has not seen the new settings yet
    s = state(bus)
    assert s["window"] == "" and s["window_by_host"] == {} and s["where"][0]["window"] == ""


def test_experimental_card_shows_the_window(tmp_path):
    ids = cards.default_ids(KID)
    assert ids["active_window"] == f"sensor.tk_{KID.replace('-', '_')}_active_window"
    for style in ("builtin", "mushroom"):
        c = cards.experimental_card(KID, ids.get, style, "en", {"window_title": True})
        assert ids["active_window"] in json.dumps(c)
        assert cards.experimental_card(KID, ids.get, style, "en", {"window_title": False}) is None
