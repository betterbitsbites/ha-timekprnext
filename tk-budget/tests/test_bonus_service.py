"""Bonus account, learning time, rollover, requests (spec 2026-12-05-bonus-design.md)."""

from datetime import timedelta

from test_service import KID, MONDAY, env, remaining, report, set_daily, set_play, state  # noqa: F401


# --- learning time -------------------------------------------------------------------------------

def test_learning_raises_today_only(env):
    bus, store, clock, svc = env                     # weekly 600 min, Monday
    set_daily(bus, 60)
    report(bus, "pc1", 60 * 60)                      # daily used up
    svc.grant_learning(KID, 30)
    assert remaining(bus).total_s == 30 * 60
    assert state(bus)["learn_today_min"] == 30
    clock.set(MONDAY + timedelta(days=1))
    svc.tick()
    assert state(bus)["learn_today_min"] == 0


def test_learning_used_does_not_cost_week(env):
    bus, store, clock, svc = env
    svc.grant_learning(KID, 60)
    report(bus, "pc1", 300 * 60)                     # Monday: 300 used, 60 of it learning
    clock.set(MONDAY + timedelta(days=1))
    svc.tick()
    report(bus, "pc1", 300 * 60, day="2026-11-17", day_s=0)
    assert remaining(bus).total_s == (600 - 300 + 60) * 60


def test_learning_leaves_play_limits(env):
    bus, store, clock, svc = env
    set_play(bus, daily=30)
    svc.grant_learning(KID, 60)
    assert remaining(bus).play_s == 30 * 60
