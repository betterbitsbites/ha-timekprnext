"""Bonus account, learning time, rollover, requests (spec 2026-12-05-bonus-design.md)."""

from datetime import timedelta

import pytest

from tk_budget import discovery
from tk_budget.engine import week_key
from tk_budget.service import BudgetService
from tk_budget.store import Store
from tk_protocol import topics
from tk_protocol.bus import InMemoryBus
from tk_protocol.clock import FixedClock
from tk_protocol.payloads import Usage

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


# --- bookings, redeem, nightly return, rollover ----------------------------------------------------

def usage_on(bus, day, play_s, total_s, play_day_s=None, total_day_s=None, host="pc1"):
    """Cumulative week usage reported on `day`; day values default to the week values."""
    u = Usage(week=week_key(day), total_s=total_s, day=day.isoformat(),
              total_day_s=total_s if total_day_s is None else total_day_s,
              play_s=play_s, play_day_s=play_s if play_day_s is None else play_day_s)
    bus.publish(topics.usage(host, KID), u.to_json(), retain=True)


def next_monday(clock, svc, days=7):
    clock.set(MONDAY + timedelta(days=days, minutes=1))
    svc.tick()


def test_book_and_balance_in_state(env):
    bus, store, clock, svc = env
    assert svc.book(KID, 30, "direct", "helped", "Parent A") == 30
    assert svc.book(KID, -10, "deduct", "oops", "Parent A") == 20
    with pytest.raises(ValueError):
        svc.book(KID, -25, "deduct", "too much", "Parent A")
    st = state(bus)
    assert st["bonus_min"] == 20
    assert [b["kind"] for b in st["bonus_bookings"]] == ["deduct", "direct"]


def test_redeem_raises_play_and_total_and_caps_at_balance(env):
    bus, store, clock, svc = env
    set_play(bus, weekly=60)
    report(bus, "pc1", 600 * 60)                     # total used up
    svc.book(KID, 20, "direct", "x", "Parent A")
    assert svc.redeem(KID, 30, "Parent A") == 20     # only 20 on the account
    r = remaining(bus)
    assert (r.total_s, r.play_s) == (20 * 60, 20 * 60)
    assert state(bus)["bonus_min"] == 0


def test_rollover_monday_books_play_rest(env):
    bus, store, clock, svc = env                     # weekly total 600
    set_play(bus, weekly=300)
    usage_on(bus, MONDAY.date(), play_s=250 * 60, total_s=600 * 60)   # 250 play + 350 learning
    next_monday(clock, svc)
    assert state(bus)["bonus_min"] == 50
    svc.tick()
    assert state(bus)["bonus_min"] == 50                 # idempotent
    assert any(i["op"] == "info" for i in drain(svc))


def test_no_rollover_when_play_week_paused(env):
    bus, store, clock, svc = env
    set_play(bus, weekly=300)
    bus.publish(discovery.set_topic(KID, "play_week_mode"), "off this week")
    usage_on(bus, MONDAY.date(), play_s=100 * 60, total_s=100 * 60)
    next_monday(clock, svc)
    assert state(bus)["bonus_min"] == 0


def test_rollover_capped_when_play_limit_above_total(env):
    bus, store, clock, svc = env
    set_play(bus, weekly=700)
    usage_on(bus, MONDAY.date(), play_s=600 * 60, total_s=600 * 60)
    next_monday(clock, svc)
    assert state(bus)["bonus_min"] == 0
    assert not any(i["op"] == "info" for i in drain(svc))   # nothing announced for 0 min


def test_rollover_catches_up_after_downtime(env):
    bus, store, clock, svc = env
    set_play(bus, weekly=300)
    usage_on(bus, MONDAY.date(), play_s=100 * 60, total_s=100 * 60)
    next_monday(clock, svc, days=9)                  # first tick on Wednesday of the next week
    svc.tick()
    st = state(bus)
    assert st["bonus_min"] == 200
    assert [b["kind"] for b in st["bonus_bookings"]] == ["rollover"]


def test_rollover_uses_settings_of_the_rolled_week(env):
    bus, store, clock, svc = env
    set_play(bus, weekly=300)
    usage_on(bus, MONDAY.date(), play_s=100 * 60, total_s=100 * 60)
    svc.tick()                                       # snapshot of week 47 settings
    clock.set(MONDAY + timedelta(days=7, minutes=1))
    bus.publish(discovery.set_topic(KID, "weekly_play_min"), "150")   # changed in week 48 before the tick
    svc.tick()
    assert state(bus)["bonus_min"] == 200


def test_nightly_return_then_rollover_sunday(env):
    bus, store, clock, svc = env
    set_play(bus, weekly=120)
    svc.book(KID, 100, "direct", "test", "Parent A")
    sunday = MONDAY + timedelta(days=6)
    clock.set(sunday)
    svc.redeem(KID, 60, "Parent A")                  # play allowance 180, total +60
    usage_on(bus, sunday.date(), play_s=140 * 60, total_s=140 * 60)
    next_monday(clock, svc)
    # return: min(60, 180 - 140) = 40, taken out of week adjustments → play allowance 140 → rollover 0
    st = state(bus)
    assert st["bonus_min"] == 100 - 60 + 40
    assert [b["kind"] for b in st["bonus_bookings"]][:2] == ["return", "redeem"]


def test_nightly_return_midweek_without_play_limit(env):
    bus, store, clock, svc = env
    set_play(bus, daily=30)
    svc.book(KID, 60, "direct", "x", "Parent A")
    svc.redeem(KID, 60, "Parent A")
    usage_on(bus, MONDAY.date(), play_s=50 * 60, total_s=50 * 60)   # 30 normal + 20 bonus
    bus.publish(discovery.set_topic(KID, "daily_play_active"), "OFF")
    clock.set(MONDAY + timedelta(days=1, minutes=1))
    svc.tick()
    assert state(bus)["bonus_min"] == 60                 # no play limit at the end of the day: all back


def test_no_rollover_for_weeks_before_bonus_existed(tmp_path):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    store.set_setting(KID, "weekly_total_min", "600")
    store.set_setting(KID, "limit_active", "ON")
    store.set_setting(KID, "weekly_play_min", "300")
    store.set_setting(KID, "play_limit_active", "ON")
    clock = FixedClock(MONDAY + timedelta(days=7))   # first start in week 48
    svc = BudgetService(bus, store, clock)
    svc.start()
    svc.tick()
    assert state(bus)["bonus_min"] == 0                  # week 47 predates the bonus account


def drain(svc):
    items = []
    while not svc.outbox.empty():
        items.append(svc.outbox.get_nowait())
    return items
