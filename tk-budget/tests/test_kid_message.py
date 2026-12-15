"""Message to the kid from the parents' dashboard (add-on option experimental.messages)."""

import json

from tk_budget import cards, discovery
from tk_budget.main import load_options
from tk_budget.service import BudgetService
from tk_budget.store import Store
from tk_protocol import topics
from tk_protocol.bus import InMemoryBus
from tk_protocol.clock import FixedClock
from tk_protocol.payloads import Action, Sessions

from test_service import KID, MONDAY

PREFIX = f"homeassistant/{{}}/tk_{KID}/{{}}/config"
OBJS = (("text", "message"), ("button", "send_message"), ("sensor", "message_status"))


def make(tmp_path, on, lang="en"):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    svc = BudgetService(bus, store, FixedClock(MONDAY), lang=lang, features={"messages": on})
    svc.start()
    return bus, store


def login(bus, host, kind="wayland", count=1):
    bus.publish(topics.sessions(host, KID), Sessions(count=count, locked=0, state="active", kind=kind).to_json(),
                retain=True)


def state(bus):
    return json.loads(bus.retained[discovery.state_topic(KID)])


def actions(bus):
    return [Action.from_json(p) for t, p, _r in bus.published if t == topics.action(KID)]


def send(bus, text):
    bus.publish(discovery.set_topic(KID, "message"), text)
    bus.publish(discovery.set_topic(KID, "message_send"), "PRESS")


def test_option_off_by_default(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({"experimental": {}}))
    assert load_options(str(p))["experimental"]["messages"] is False


def test_switched_on_announces_entities_on_the_parents_device(tmp_path):
    bus, _ = make(tmp_path, True)
    for component, obj in OBJS:
        cfg = json.loads(bus.retained[PREFIX.format(component, obj)])
        assert cfg["device"]["identifiers"] == discovery._parents_device(KID)["identifiers"]
    text = json.loads(bus.retained[PREFIX.format("text", "message")])
    assert text["max"] == 255 and text["command_topic"] == discovery.set_topic(KID, "message")


def test_switched_off_removes_entities_and_ignores_send(tmp_path):
    bus, _ = make(tmp_path, False)
    for component, obj in OBJS:
        assert bus.retained.get(PREFIX.format(component, obj), "") == ""
    login(bus, "pc1")
    send(bus, "hello")
    assert actions(bus) == []


def test_send_to_logged_in_pcs(tmp_path):
    bus, store = make(tmp_path, True)
    login(bus, "pc1")
    login(bus, "pc2", kind="tty")          # no desktop: no notification there
    login(bus, "pc3", count=0)
    send(bus, "  Dinner in 10 minutes ")
    (a,) = actions(bus)
    assert (a.op, a.title, a.text) == ("message", "Message from your parents", "Dinner in 10 minutes")
    assert a.ts == MONDAY.isoformat()
    s = state(bus)
    assert s["message"] == "Dinner in 10 minutes"       # kept for the next send
    assert s["message_status"] == f"sent to pc1 · {MONDAY:%H:%M}"
    assert [t for t, *_ in bus.published].count(topics.action(KID)) == 1
    assert not [r for t, _p, r in bus.published if t == topics.action(KID) and r]   # never retained


def test_not_logged_in_or_empty_sends_nothing(tmp_path):
    bus, _ = make(tmp_path, True, lang="de")
    send(bus, "Essen")
    assert actions(bus) == [] and state(bus)["message_status"] == f"nicht angemeldet · {MONDAY:%H:%M}"
    login(bus, "pc1")
    send(bus, "   ")
    assert actions(bus) == [] and state(bus)["message_status"] == "leere Nachricht"
    send(bus, "Essen")
    assert actions(bus)[0].title == "Nachricht von deinen Eltern"


def test_message_is_cut_to_255_characters(tmp_path):
    bus, _ = make(tmp_path, True)
    login(bus, "pc1")
    send(bus, "x" * 400)
    assert len(actions(bus)[0].text) == 255


def test_experimental_card_has_message_field_and_button():
    ids = cards.default_ids(KID)
    for style in ("builtin", "mushroom"):
        c = json.dumps(cards.experimental_card(KID, ids.get, style, "en", {"messages": True}))
        for obj in ("message", "send_message", "message_status"):
            assert ids[obj] in c
        assert cards.experimental_card(KID, ids.get, style, "en", {"messages": False}) is None
