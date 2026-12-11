import json
from pathlib import Path

from tk_budget import ADDON_VERSION, AGENT_VERSION
from tk_budget.agent_update import (BUTTON_TOPIC, PRESS_TOPIC, SENSOR_TOPIC, STATE_TOPIC, AgentUpdates)
from tk_protocol import topics
from tk_protocol.bus import InMemoryBus
from tk_protocol.payloads import AgentUpdate, AgentUpdateResult

ROOT = Path(__file__).resolve().parents[2]
OLD = "0.7.3"


def test_versions_match_the_packages():
    assert f'version: "{ADDON_VERSION}"' in (ROOT / "tk-budget/config.yaml").read_text()
    assert f'__version__ = "{AGENT_VERSION}"' in (ROOT / "tk-agent/tk_agent/__init__.py").read_text()
    assert f'pkgver={ADDON_VERSION}' in (ROOT / "tk-agent/packaging/PKGBUILD").read_text()
    assert AGENT_VERSION == ADDON_VERSION


def pc(bus, host, version=OLD, status="online"):
    bus.publish(topics.status(host), status, retain=True)
    if version is not None:
        bus.publish(topics.version(host), version, retain=True)


def setup(lang="en"):
    bus = InMemoryBus()
    up = AgentUpdates(bus, lang)
    up.start(enabled=True)
    return bus, up


def press(bus):
    bus.publish(PRESS_TOPIC, "PRESS")


def asked(bus):
    return {t.split("/")[1]: AgentUpdate.from_json(p) for t, p, _ in bus.published
            if t.endswith("/update") and t != PRESS_TOPIC}


def state(bus):
    return json.loads(bus.retained[STATE_TOPIC])


def answer(bus, host, st, detail=""):
    bus.publish(topics.agent_update_result(host), AgentUpdateResult(tag=f"v{ADDON_VERSION}", state=st,
                                                                     detail=detail).to_json())


def test_discovery_on_the_addon_device():
    bus, _ = setup()
    button, sensor = json.loads(bus.retained[BUTTON_TOPIC]), json.loads(bus.retained[SENSOR_TOPIC])
    assert button["command_topic"] == PRESS_TOPIC and button["default_entity_id"] == "button.tk_budget_update_agents"
    assert sensor["state_topic"] == STATE_TOPIC and sensor["default_entity_id"] == "sensor.tk_budget_agent_update"
    assert button["device"]["identifiers"] == ["tk_budget"] == sensor["device"]["identifiers"]


def test_disabled_removes_the_entities_and_ignores_presses():
    bus = InMemoryBus()
    pc(bus, "pc1")
    AgentUpdates(bus, "en").start(enabled=True)
    AgentUpdates(bus, "en").start(enabled=False)
    assert BUTTON_TOPIC not in bus.retained and SENSOR_TOPIC not in bus.retained
    bus2 = InMemoryBus()
    pc(bus2, "pc1")
    AgentUpdates(bus2, "en").start(enabled=False)
    press(bus2)
    assert asked(bus2) == {}


def test_press_asks_only_online_pcs_with_another_version():
    bus, _ = setup()
    pc(bus, "pc1")
    pc(bus, "pc2", version=AGENT_VERSION)
    pc(bus, "pc3", status="offline")
    pc(bus, "pc4", version=None)  # agent before 0.7.3: no version topic
    press(bus)
    assert asked(bus) == {"pc1": AgentUpdate(tag=f"v{ADDON_VERSION}", version=AGENT_VERSION)}
    hosts = state(bus)["hosts"]
    assert hosts["pc1"].startswith("asked") and hosts["pc2"].startswith("up to date")
    assert "setup-kid-pc.sh" in hosts["pc4"] and "pc3" not in hosts


def test_answers_and_the_new_version_show_up():
    bus, _ = setup("de")
    pc(bus, "pc1")
    press(bus)
    answer(bus, "pc1", "started", "installing agent x")
    assert state(bus)["hosts"]["pc1"].startswith("installiert")
    pc(bus, "pc1", version=AGENT_VERSION)
    assert state(bus)["hosts"]["pc1"] == f"aktuell ({AGENT_VERSION})"
    assert state(bus)["summary"] == f"pc1 aktuell ({AGENT_VERSION})"


def test_failure_and_skip_carry_the_reason():
    bus, _ = setup()
    pc(bus, "pc1")
    pc(bus, "pc2")
    press(bus)
    answer(bus, "pc1", "failed", "HTTP Error 404")
    answer(bus, "pc2", "skipped", "installed as a package: update it with makepkg")
    hosts = state(bus)["hosts"]
    assert hosts["pc1"] == "failed: HTTP Error 404" and hosts["pc2"] == "skipped: installed as a package: update it with makepkg"


def test_old_agent_answering_nothing_stays_asked():
    bus, _ = setup()
    pc(bus, "pc1")
    press(bus)
    assert state(bus)["hosts"]["pc1"].startswith("asked")


def test_summary_before_any_press_lists_the_versions():
    bus, _ = setup()
    pc(bus, "pc1")
    pc(bus, "pc2", version=AGENT_VERSION)
    assert state(bus)["summary"] == f"pc1 {OLD} → {AGENT_VERSION} · pc2 up to date ({AGENT_VERSION})"
