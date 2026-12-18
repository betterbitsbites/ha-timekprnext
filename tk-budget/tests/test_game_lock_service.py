"""Game lock state in the service (spec 2026-12-14-game-lock-switches-design.md)."""

from tk_budget import discovery
from tk_protocol import topics
from tk_protocol.payloads import Cmd

from test_service import KID, env, play_report, report, set_play, state  # noqa: F401


def lock_calls(svc):
    calls = []
    svc.set_game_lock_listener(lambda kid, locked: calls.append((kid, locked)))
    return calls


def test_game_lock_follows_play_and_total(env):
    bus, store, clock, svc = env
    calls = lock_calls(svc)
    assert calls == [(KID, False)]                     # current state reported once on registration
    set_play(bus, weekly=30)
    play_report(bus, "pc1", 1800)
    play_report(bus, "pc1", 1800)                      # unchanged: no second call
    assert calls == [(KID, False), (KID, True)]
    assert state(bus)["game_lock"] is True
    bus.publish(topics.cmd(KID), Cmd(op="adjust_play", minutes=15).to_json())
    assert calls[-1] == (KID, False) and state(bus)["game_lock"] is False
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "15")
    report(bus, "pc1", 2400)                           # total (15 min + 15 from adjust_play) used up
    assert calls[-1] == (KID, True)


def test_unlimited_kid_is_never_locked(env):
    bus, store, clock, svc = env
    calls = lock_calls(svc)
    bus.publish(discovery.set_topic(KID, "limit_active"), "OFF")
    report(bus, "pc1", 99999)
    assert calls == [(KID, False)] and state(bus)["game_lock"] is False


def test_day_gate_locks_and_unlock_frees(env):
    bus, store, clock, svc = env
    calls = lock_calls(svc)
    store.set_setting(KID, "day_unlock", "ON")
    svc.republish(KID)
    assert calls[-1] == (KID, True)
    bus.publish(discovery.set_topic(KID, "unlock_day"), "PRESS")
    assert calls[-1] == (KID, False)


def test_game_lock_sensor_on_parents_device():
    by_id = {p["unique_id"]: (t, p) for t, p in discovery.entities(KID, "en")}
    topic, p = by_id[f"tk_{KID}_game_lock"]
    assert topic.startswith("homeassistant/binary_sensor/")
    assert p["value_template"] == "{{ 'ON' if value_json.game_lock else 'OFF' }}"
    assert p["device"] == discovery._parents_device(KID)


def test_game_lock_switch_off_lifts_the_lock_and_on_restores_it(env):
    bus, store, clock, svc = env
    calls = lock_calls(svc)
    set_play(bus, weekly=30)
    play_report(bus, "pc1", 1800)
    assert calls[-1] == (KID, True) and state(bus)["game_lock_active"] is True
    rev = state(bus)["rev"]
    bus.publish(discovery.set_topic(KID, "game_lock_active"), "OFF")
    assert calls[-1] == (KID, False) and state(bus)["game_lock"] is False
    assert state(bus)["game_lock_active"] is False and state(bus)["rev"] == rev  # nothing for the PCs
    bus.publish(discovery.set_topic(KID, "game_lock_active"), "ON")
    assert calls[-1] == (KID, True)


def test_game_lock_switch_on_parents_device():
    by_id = {p["unique_id"]: (t, p) for t, p in discovery.entities(KID, "en")}
    topic, p = by_id[f"tk_{KID}_game_lock_active"]
    assert topic.startswith("homeassistant/switch/") and p["device"] == discovery._parents_device(KID)
    assert not discovery.kept("game_lock_active", {"game_lock": False})
