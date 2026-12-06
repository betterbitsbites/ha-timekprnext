"""Day unlock (spec 2026-12-06-day-unlock-design.md): free minutes and no play until a parent unlocks."""

from datetime import timedelta

from tk_budget import discovery

from test_service import KID, MONDAY, env, remaining, report, state  # noqa: F401


def locked_env(env):
    """Gate switched on earlier (stored directly), so today is locked."""
    bus, store, clock, svc = env
    store.set_setting(KID, "day_unlock", "ON")
    svc.republish(KID)
    return env


def test_locked_day_gives_free_minutes_and_no_play(env):
    bus, store, clock, svc = locked_env(env)          # weekly 600, no play limit on
    report(bus, "pc1", 3 * 60)
    r = remaining(bus)
    assert (r.limited, r.total_s, r.play_limited, r.play_s) == (True, 2 * 60, True, 0)
    assert state(bus)["day_locked"] is True and state(bus)["limited_by"] == "Day unlock"


def test_free_minutes_shared_and_never_negative(env):
    bus, store, clock, svc = locked_env(env)
    report(bus, "pc1", 4 * 60)
    report(bus, "pc2", 4 * 60)
    assert remaining(bus).total_s == 0
    assert state(bus)["today_s"] == 8 * 60            # statistics unchanged


def test_unlocked_day_runs_as_before(env):
    bus, store, clock, svc = locked_env(env)
    svc._unlock_day(KID)
    assert remaining(bus).total_s == 600 * 60 and remaining(bus).play_limited is False
    assert state(bus)["day_locked"] is False


def test_free_minutes_setting(env):
    bus, store, clock, svc = locked_env(env)
    assert state(bus)["day_unlock_free_min"] == 5
    bus.publish(discovery.set_topic(KID, "day_unlock_free_min"), "15")
    assert remaining(bus).total_s == 15 * 60
    bus.publish(discovery.set_topic(KID, "day_unlock_free_min"), "500")
    assert state(bus)["day_unlock_free_min"] == 120


def test_switching_on_mid_day_does_not_lock_today(env):
    bus, store, clock, svc = env
    bus.publish(discovery.set_topic(KID, "day_unlock"), "ON")
    assert state(bus)["day_unlock"] is True and state(bus)["day_locked"] is False
    clock.set(MONDAY + timedelta(days=1))
    svc.tick()
    assert state(bus)["day_locked"] is True


def test_past_days_are_not_gated(env):
    bus, store, clock, svc = locked_env(env)
    assert svc._snapshot(KID, MONDAY.date()).locked is True
    assert svc._snapshot(KID, MONDAY.date() - timedelta(days=1)).locked is False


def test_grants_wait_for_unlock(env):
    bus, store, clock, svc = locked_env(env)
    svc.grant_learning(KID, 30)
    assert remaining(bus).total_s == 5 * 60


def test_gate_entities_discovered():
    by_id = {p["unique_id"]: (t, p) for t, p in discovery.entities(KID)}
    assert by_id[f"tk_{KID}_day_unlock"][0].startswith("homeassistant/switch/")
    num = by_id[f"tk_{KID}_day_unlock_free_min"][1]
    assert (num["min"], num["max"], num["step"]) == (0, 120, 5)
    assert by_id[f"tk_{KID}_day_locked"][0].startswith("homeassistant/binary_sensor/")
