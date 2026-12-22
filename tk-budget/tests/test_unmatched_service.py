"""Played without play time in the service (spec 2026-12-22-unmatched-games-design.md)."""

from datetime import timedelta

from tk_budget import discovery
from tk_budget import settings_doc as sd
from tk_budget.play_groups import DEFAULT_PLAY_GROUPS
from tk_budget.service import BudgetService
from tk_budget.store import Store
from tk_protocol import topics
from tk_protocol.bus import InMemoryBus
from tk_protocol.clock import FixedClock
from tk_protocol.payloads import Unmatched, encode_programs

from test_service import KID, MONDAY, env, report, state  # noqa: F401

GAME = ("/opt/g/game", "game")


def send(bus, items, host="pc1", kid=KID):
    bus.publish(topics.unmatched(host, kid), Unmatched(programs=encode_programs(items)).to_json())


def test_report_recorded_and_sensor_on(env):
    bus, store, clock, svc = env
    send(bus, [GAME])
    assert [r["exe"] for r in store.unmatched(KID)] == ["/opt/g/game"]
    s = state(bus)
    assert s["playing_unmatched"] is True and s["unmatched_programs"] == "game (pc1)"


def test_empty_report_turns_sensor_off(env):
    bus, store, clock, svc = env
    send(bus, [GAME])
    send(bus, [])
    assert state(bus)["playing_unmatched"] is False and state(bus)["unmatched_programs"] == ""
    assert len(store.unmatched(KID)) == 1  # the row stays for the list


def test_sensor_falls_without_reports(env):
    bus, store, clock, svc = env
    send(bus, [GAME])
    clock.set(clock.now() + timedelta(seconds=121))
    svc.tick()
    assert state(bus)["playing_unmatched"] is False


def test_sensor_stays_with_fresh_reports(env):
    bus, store, clock, svc = env
    send(bus, [GAME])
    clock.set(clock.now() + timedelta(seconds=100))
    svc.tick()
    assert state(bus)["playing_unmatched"] is True


def test_two_pcs(env):
    bus, store, clock, svc = env
    send(bus, [GAME], host="pc1")
    send(bus, [("/opt/h/other", "other")], host="pc2")
    assert state(bus)["unmatched_programs"] == "game (pc1), other (pc2)"


def test_ignored_while_play_time_off(tmp_path):
    bus, store = InMemoryBus(), Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    svc = BudgetService(bus, store, FixedClock(MONDAY), advanced=dict.fromkeys(sd.ADVANCED_FEATURES, False))
    svc.start()
    report(bus, "pc1", 60)
    send(bus, [GAME])
    assert store.unmatched(KID) == [] and state(bus)["playing_unmatched"] is False


def test_unknown_kid_ignored(env):
    bus, store, clock, svc = env
    send(bus, [GAME], kid="kid-z")
    assert store.unmatched("kid-z") == []


def test_malformed_payload_logged(env, caplog):
    bus, store, clock, svc = env
    bus.publish(topics.unmatched("pc1", KID), "not json")
    assert "unmatched" in caplog.text and store.unmatched(KID) == []


def test_old_rows_expire_on_tick(env):
    bus, store, clock, svc = env
    send(bus, [GAME])
    clock.set(clock.now() + timedelta(days=15))
    svc.tick()
    assert store.unmatched(KID) == []


def test_sensor_entity_on_parents_device():
    by_id = {p["unique_id"]: (t, p) for t, p in discovery.entities(KID, "en")}
    topic, p = by_id[f"tk_{KID}_playing_unmatched"]
    assert topic.startswith("homeassistant/binary_sensor/")
    assert p["value_template"] == "{{ 'ON' if value_json.playing_unmatched else 'OFF' }}"
    assert p["device"] == discovery._parents_device(KID)
    assert "unmatched_programs" in p["json_attributes_template"]


def test_entity_only_with_play_time():
    assert not discovery.kept("playing_unmatched", {"play_time": False})
    assert discovery.kept("playing_unmatched", {"play_time": True})


def test_switch_play_group(tmp_path):
    bus, store = InMemoryBus(), Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    svc = BudgetService(bus, store, FixedClock(MONDAY), play_groups=DEFAULT_PLAY_GROUPS)
    svc.start()
    report(bus, "pc1", 60)
    assert state(bus)["play_groups"]["wine"] is False
    svc.switch_play_group(KID, "wine")
    assert state(bus)["play_groups"]["wine"] is True


def test_ignored_program_does_not_raise_the_sensor(env):
    bus, store, clock, svc = env
    store.ignore_unmatched(KID, "/opt/g/game")
    send(bus, [GAME, ("/opt/h/other", "other")])
    assert state(bus)["unmatched_programs"] == "other (pc1)"
    send(bus, [GAME])
    assert state(bus)["playing_unmatched"] is False
