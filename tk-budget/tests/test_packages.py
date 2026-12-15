"""Package management for a kid from the parents' dashboard (add-on option experimental.package_manager)."""

import json
from datetime import datetime, timedelta

import pytest

from tk_budget import cards, discovery
from tk_budget.main import load_options
from tk_budget.service import BudgetService
from tk_budget.store import Store
from tk_protocol import topics
from tk_protocol.bus import InMemoryBus
from tk_protocol.clock import FixedClock
from tk_protocol.payloads import Sessions, Settings

from test_service import KID, MONDAY

PREFIX = f"homeassistant/{{}}/tk_{KID}/{{}}/config"
OBJS = (("switch", "packages"), ("select", "packages_duration"), ("sensor", "packages_status"))


def make(tmp_path, on=True, lang="en"):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    clock = FixedClock(MONDAY)
    svc = BudgetService(bus, store, clock, lang=lang, features={"package_manager": on})
    svc.start()
    return bus, clock, svc


def settings(bus):
    return Settings.from_json(bus.retained[topics.settings(KID)])


def state(bus):
    return json.loads(bus.retained[discovery.state_topic(KID)])


def setv(bus, key, value):
    bus.publish(discovery.set_topic(KID, key), value)


def report(bus, host, packages):
    bus.publish(topics.sessions(host, KID), Sessions(count=1, locked=0, state="active", kind="wayland",
                                                     packages=packages).to_json(), retain=True)


def test_option_off_by_default(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({"experimental": {}}))
    assert load_options(str(p))["experimental"]["package_manager"] is False


def test_entities_on_the_parents_device_only_when_on(tmp_path):
    bus, *_ = make(tmp_path)
    for component, obj in OBJS:
        cfg = json.loads(bus.retained[PREFIX.format(component, obj)])
        assert cfg["device"]["identifiers"] == discovery._parents_device(KID)["identifiers"]
    sel = json.loads(bus.retained[PREFIX.format("select", "packages_duration")])
    assert sel["options"] == ["1 h", "2 h", "4 h", "until midnight", "unlimited"]
    (tmp_path / "off").mkdir()
    bus2, *_ = make(tmp_path / "off", on=False)
    for component, obj in OBJS:
        assert bus2.retained.get(PREFIX.format(component, obj), "") == ""


def test_switch_on_for_the_default_two_hours(tmp_path):
    bus, clock, _ = make(tmp_path)
    assert settings(bus).packages is False
    setv(bus, "packages", "ON")
    s = settings(bus)
    assert s.packages is True and s.packages_until == int((MONDAY + timedelta(hours=2)).timestamp())
    st = state(bus)
    assert (st["packages"], st["packages_duration"]) == ("ON", "2 h")
    assert st["packages_status"] == f"allowed until {MONDAY + timedelta(hours=2):%H:%M}"


@pytest.mark.parametrize("label,until", [
    ("until midnight", lambda: datetime.combine(MONDAY.date() + timedelta(days=1), datetime.min.time())),
    ("unlimited", lambda: None), ("1 h", lambda: MONDAY + timedelta(hours=1))])
def test_durations(tmp_path, label, until):
    bus, clock, _ = make(tmp_path)
    setv(bus, "packages_duration", label)
    assert settings(bus).packages is False          # choosing a duration alone allows nothing
    setv(bus, "packages", "ON")
    end = until()
    assert settings(bus).packages_until == (0 if end is None else int(end.timestamp()))
    if end is None:
        assert state(bus)["packages_status"] == "allowed, no end"


def test_duration_change_while_on_restarts_from_now(tmp_path):
    bus, clock, _ = make(tmp_path)
    setv(bus, "packages", "ON")
    clock.set(MONDAY + timedelta(minutes=30))
    setv(bus, "packages_duration", "4 h")
    assert settings(bus).packages_until == int((MONDAY + timedelta(minutes=30, hours=4)).timestamp())


def test_switch_off_and_end_by_tick(tmp_path):
    bus, clock, svc = make(tmp_path)
    setv(bus, "packages", "ON")
    setv(bus, "packages", "OFF")
    assert settings(bus).packages is False and state(bus)["packages_status"] == "off"
    setv(bus, "packages", "ON")
    clock.set(MONDAY + timedelta(hours=2))
    svc.tick()
    assert settings(bus).packages is False and state(bus)["packages"] == "OFF"


def test_status_names_pcs_not_set_up_or_too_old(tmp_path):
    bus, clock, _ = make(tmp_path, lang="de")
    report(bus, "pc1", "on")
    report(bus, "pc2", "missing")
    report(bus, "pc3", "")
    setv(bus, "packages_duration", "unbegrenzt")
    setv(bus, "packages", "ON")
    assert state(bus)["packages_status"] == ("erlaubt, ohne Ende · pc2: nicht eingerichtet"
                                             " · pc3: Agent vor 0.22.17")


def test_option_off_sends_off_and_ignores_the_switch(tmp_path):
    bus, *_ = make(tmp_path, on=False)
    setv(bus, "packages", "ON")
    assert settings(bus).packages is False


def test_experimental_card_shows_switch_duration_status():
    ids = cards.default_ids(KID)
    for style in ("builtin", "mushroom"):
        c = json.dumps(cards.experimental_card(KID, ids.get, style, "en", {"package_manager": True}))
        for obj in ("packages", "packages_duration", "packages_status"):
            assert ids[obj] in c
        assert cards.experimental_card(KID, ids.get, style, "en", {"package_manager": False}) is None
