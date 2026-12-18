"""Approve or deny the open request from Home Assistant (2026-12-17), e.g. from the app card's banner;
the same decision as a parent's Telegram answer, decided by "Home Assistant"."""
from tk_budget import discovery

from test_bonus_service import KID, ask, penv, set_play  # noqa: F401


def press(bus, key):
    bus.publish(discovery.set_topic(KID, key), "PRESS")


def test_buttons_are_on_the_parents_device():
    ents = {t.split("/")[-2]: p for t, p in discovery.entities(KID)}
    for obj in ("request_approve", "request_deny"):
        assert ents[obj]["device"]["identifiers"] != ents["request_send"]["device"]["identifiers"], obj
        assert discovery.kept(obj, {"bonus": True}) and discovery.kept(obj, {"day_unlock": True})
        assert not discovery.kept(obj, {})


def test_approve_redeems_the_requested_minutes(penv):
    bus, store, clock, svc = penv
    set_play(bus, weekly=120)
    svc.book(KID, 60, "direct", "", "Parent A")
    ask(bus, "redeem bonus", 30)
    press(bus, "request_approve")
    r = store.latest_request(KID)
    assert (r["state"], r["granted_min"], r["decided_by"]) == ("approved", 30, "Home Assistant")
    assert store.bonus_balance_s(KID) == 30 * 60


def test_deny_rejects(penv):
    bus, store, clock, svc = penv
    ask(bus, "credit bonus", 30, "chores")
    press(bus, "request_deny")
    r = store.latest_request(KID)
    assert (r["state"], r["decided_by"]) == ("rejected", "Home Assistant")


def test_nothing_open_does_nothing(penv):
    bus, store, clock, svc = penv
    press(bus, "request_approve")
    press(bus, "request_deny")
    assert store.latest_request(KID) is None


def test_request_pending_only_while_open(penv):
    from test_bonus_service import state
    bus, store, clock, svc = penv
    assert state(bus)["request_pending"] is False
    ask(bus, "credit bonus", 30, "chores")
    assert state(bus)["request_pending"] is True
    press(bus, "request_deny")
    assert state(bus)["request_pending"] is False and state(bus)["request"]  # the outcome stays as text
