"""A grant counts from 0: an overrun limit is forgiven first, usage statistics stay as reported."""

import json

from tk_budget import discovery
from tk_protocol import topics
from tk_protocol.payloads import Cmd

from test_bonus_service import usage_on
from test_service import KID, MONDAY, env, penv, remaining, report, set_daily, set_play, state  # noqa: F401


def week_left(bus):
    return state(bus)["limits"]["week"]["remaining_s"] // 60


def test_learning_on_overrun_week_arrives_in_full(env):
    bus, store, clock, svc = env                     # weekly 600 min
    clock.set(MONDAY.replace(hour=23))               # 650 min used today: the day must be that long
    report(bus, "pc1", 650 * 60)                     # 50 min over
    svc.grant_learning(KID, 30)
    assert remaining(bus).total_s == 30 * 60
    st = state(bus)
    assert st["today_s"] == 650 * 60                 # statistics unchanged
    assert svc._ledger.used_s(KID, "2026-W47") == 650 * 60
    report(bus, "pc1", 670 * 60)                     # 20 of the 30 used
    assert remaining(bus).total_s == 10 * 60


def test_plus_15_on_overrun_day_and_week(env):
    bus, store, clock, svc = env
    set_daily(bus, 60)
    report(bus, "pc1", 700 * 60)                     # week 100 over, day 640 over
    bus.publish(topics.cmd(KID), Cmd(op="adjust_total", minutes=15).to_json())
    assert remaining(bus).total_s == 15 * 60
    assert state(bus)["limits"]["day"]["remaining_s"] == 15 * 60
    assert week_left(bus) == 15


def test_minus_15_forgives_nothing(env):
    bus, store, clock, svc = env
    report(bus, "pc1", 650 * 60)
    bus.publish(topics.cmd(KID), Cmd(op="adjust_total", minutes=-15).to_json())
    bus.publish(topics.cmd(KID), Cmd(op="adjust_total", minutes=30).to_json())
    assert remaining(bus).total_s == 30 * 60         # debt of 50 (+15 taken) forgiven only by the +30


def test_grant_without_overrun_adds_as_before(env):
    bus, store, clock, svc = env
    report(bus, "pc1", 590 * 60)
    svc.grant_learning(KID, 30)
    assert remaining(bus).total_s == 40 * 60


def test_redeem_on_overrun_play_week(env):
    bus, store, clock, svc = env
    set_play(bus, weekly=60)
    usage_on(bus, MONDAY.date(), play_s=90 * 60, total_s=300 * 60)   # play 30 over
    svc.book(KID, 20, "direct", "x", "Parent A")
    assert svc.redeem(KID, 20, "Parent A") == 20
    assert remaining(bus).play_s == 20 * 60
    assert state(bus)["play_today_s"] == 90 * 60     # statistics unchanged


def test_forgiving_is_per_limit(penv):
    bus, store, clock, svc = penv                    # phone kid, weekly 600
    bus.publish(discovery.set_topic(KID, "combined_total_min"), "60")
    bus.publish(discovery.set_topic(KID, "combined_limit_active"), "ON")
    set_daily(bus, 120)
    svc.set_phone_minutes(KID, 40)
    report(bus, "pc1", 50 * 60)                      # combined 90/60: 30 over; day 50/120
    svc.grant_learning(KID, 10)
    lims = state(bus)["limits"]
    assert lims["combined"]["remaining_s"] == 10 * 60
    assert lims["day"]["remaining_s"] == (120 + 10 - 50) * 60   # day not raised by combined's debt


def test_forgiven_survives_restart(env, tmp_path):
    from tk_protocol.bus import InMemoryBus
    from tk_budget.service import BudgetService
    bus, store, clock, svc = env
    report(bus, "pc1", 650 * 60)
    svc.grant_learning(KID, 30)
    bus2 = InMemoryBus()
    BudgetService(bus2, store, clock).start()
    assert json.loads(bus2.retained[discovery.state_topic(KID)])["limits"]["week"]["remaining_s"] == 30 * 60
