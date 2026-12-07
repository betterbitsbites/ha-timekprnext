"""Bonus account, learning time, rollover, requests (spec 2026-12-05-bonus-design.md)."""

import json
from datetime import timedelta

import pytest

from tk_budget import bonus, discovery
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


# --- requests (kid controls), parent corner, outbox ------------------------------------------------

PARENTS = [{"name": "Parent A", "telegram_id": 111}, {"name": "Parent B", "telegram_id": 222}]


def make_service(tmp_path, clock=None, parents=PARENTS, lang="en"):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    store.set_setting(KID, "weekly_total_min", "600")
    store.set_setting(KID, "limit_active", "ON")
    clock = clock or FixedClock(MONDAY)
    svc = BudgetService(bus, store, clock, parents=parents, lang=lang)
    svc.start()
    return bus, store, clock, svc


@pytest.fixture
def penv(tmp_path):
    return make_service(tmp_path)


def ask(bus, kind, minutes, reason=""):
    bus.publish(discovery.set_topic(KID, "request_kind"), kind)
    bus.publish(discovery.set_topic(KID, "request_minutes"), str(minutes / 60))   # the slider sends hours
    bus.publish(discovery.set_topic(KID, "request_reason"), reason)
    bus.publish(discovery.set_topic(KID, "request_send"), "PRESS")


def test_redeem_request_queues_telegram_with_amounts(penv):
    bus, store, clock, svc = penv
    set_play(bus, weekly=120)
    svc.book(KID, 125, "direct", "x", "Parent A")
    drain(svc)
    ask(bus, "redeem bonus", 60, "Minecraft with a friend")
    items = drain(svc)
    assert len(items) == 1 and items[0]["op"] == "send"
    labels = [label for label, _ in items[0]["buttons"]]
    assert labels == ["✅ 60", "✅ 45", "✅ 30", "✅ 15", "❌"]
    rid = items[0]["request_id"]
    assert items[0]["buttons"][0][1] == f"/tkb {rid} 60" and items[0]["buttons"][-1][1] == f"/tkb {rid} no"
    assert "60" in items[0]["text"] and "125" in items[0]["text"] and "Minecraft with a friend" in items[0]["text"]
    assert state(bus)["request"].startswith("pending")


def test_second_request_refused_while_open(penv):
    bus, store, clock, svc = penv
    ask(bus, "learning time", 30)
    drain(svc)
    ask(bus, "learning time", 30)
    assert drain(svc) == []
    assert state(bus)["request"].startswith("pending")             # the open request stays visible


def test_redeem_over_balance_refused(penv):
    bus, store, clock, svc = penv
    set_play(bus, weekly=120)
    svc.book(KID, 40, "direct", "x", "Parent A")
    drain(svc)
    ask(bus, "redeem bonus", 60)
    assert drain(svc) == []
    assert "40" in state(bus)["request"]


def test_redeem_without_play_limit_refused(penv):
    bus, store, clock, svc = penv
    svc.book(KID, 60, "direct", "x", "Parent A")
    drain(svc)
    ask(bus, "redeem bonus", 30)
    assert drain(svc) == []
    assert state(bus)["request"].startswith("refused")


def test_credit_needs_reason(penv):
    bus, store, clock, svc = penv
    ask(bus, "credit bonus", 30, "")
    assert drain(svc) == []
    ask(bus, "credit bonus", 30, "helped in the household")
    assert [i["op"] for i in drain(svc)] == ["send"]


def test_bad_minutes_refused(penv):
    bus, store, clock, svc = penv
    ask(bus, "learning time", 7)
    assert drain(svc) == [] and state(bus)["request"].startswith("refused")


def test_no_parent_configured_refused(tmp_path):
    bus, store, clock, svc = make_service(tmp_path, parents=[])
    ask(bus, "learning time", 30)
    assert drain(svc) == [] and state(bus)["request"].startswith("refused")


def test_withdraw_edits_messages(penv):
    bus, store, clock, svc = penv
    ask(bus, "learning time", 30)
    rid = drain(svc)[0]["request_id"]
    bus.publish(discovery.set_topic(KID, "request_withdraw"), "PRESS")
    items = drain(svc)
    assert items == [{"op": "edit", "request_id": rid, "text": items[0]["text"]}]
    assert store.get_request(rid)["state"] == "withdrawn" and state(bus)["request"] == "withdrawn"
    bus.publish(discovery.set_topic(KID, "request_withdraw"), "PRESS")   # nothing pending: no-op
    assert drain(svc) == []


def test_learning_request_expires_at_midnight_credit_after_7_days(penv):
    bus, store, clock, svc = penv
    ask(bus, "learning time", 30)
    rid = drain(svc)[0]["request_id"]
    clock.set(MONDAY + timedelta(hours=13, minutes=59))   # 23:59
    svc.tick()
    assert store.get_request(rid)["state"] == "pending"
    clock.set(MONDAY + timedelta(days=1, minutes=1))
    svc.tick()
    assert store.get_request(rid)["state"] == "expired"
    assert [i["op"] for i in drain(svc)] == ["edit"]
    ask(bus, "credit bonus", 30, "helped")
    rid = drain(svc)[0]["request_id"]
    clock.set(MONDAY + timedelta(days=7, hours=23))
    svc.tick()
    assert store.get_request(rid)["state"] == "pending"
    clock.set(MONDAY + timedelta(days=8, minutes=2))
    svc.tick()
    assert store.get_request(rid)["state"] == "expired"


def test_pending_request_requeued_after_restart(tmp_path):
    bus, store, clock, svc = make_service(tmp_path)
    ask(bus, "learning time", 30)
    rid = drain(svc)[0]["request_id"]               # taken from the outbox but never sent
    svc2 = BudgetService(InMemoryBus(), store, clock, parents=PARENTS)
    svc2.start()
    items = drain(svc2)
    assert [(i["op"], i["request_id"]) for i in items] == [("send", rid)]
    store.mark_notified(rid)
    svc3 = BudgetService(InMemoryBus(), store, clock, parents=PARENTS)
    svc3.start()
    assert drain(svc3) == []


def test_direct_book_and_deduct_not_below_zero(penv):
    bus, store, clock, svc = penv
    bus.publish(discovery.set_topic(KID, "direct_minutes"), "30")
    bus.publish(discovery.set_topic(KID, "direct_reason"), "helped")
    bus.publish(discovery.set_topic(KID, "bonus_book"), "PRESS")
    assert state(bus)["bonus_min"] == 30
    bus.publish(discovery.set_topic(KID, "direct_minutes"), "45")
    bus.publish(discovery.set_topic(KID, "bonus_deduct"), "PRESS")
    assert state(bus)["bonus_min"] == 30                 # would go below 0: refused
    bus.publish(discovery.set_topic(KID, "direct_minutes"), "10")
    bus.publish(discovery.set_topic(KID, "bonus_deduct"), "PRESS")
    st = state(bus)
    assert st["bonus_min"] == 20 and st["bonus_bookings"][0]["kind"] == "deduct"


def test_discovery_has_kid_controls_and_parent_corner():
    objs = {p["unique_id"].removeprefix(f"tk_{KID}_") for _, p in discovery.entities(KID)}
    assert set(discovery.KID_CONTROLS) <= objs
    assert {"bonus", "request", "learn_today", "direct_minutes", "direct_reason", "bonus_book",
            "bonus_deduct"} <= objs


def test_request_texts_in_german(tmp_path):
    bus, store, clock, svc = make_service(tmp_path, lang="de")
    ask(bus, "learning time", 30, "Referat")
    item = drain(svc)[0]
    assert "Computerzeit" in item["text"] and state(bus)["request"].startswith("wartet")


# --- Telegram answers (approval rules) ------------------------------------------------------------

def open_request(bus, svc, kind="learning time", minutes=60, reason="talk"):
    drain(svc)                                       # edits of earlier requests
    ask(bus, kind, minutes, reason)
    items = drain(svc)
    assert items and items[0]["op"] == "send", state(bus)["request"]
    return items[0]["request_id"]


def test_parent_approval_books_once(penv):
    bus, store, clock, svc = penv
    rid = open_request(bus, svc, "credit bonus", 60, "helped")
    assert svc.on_callback(111, f"/tkb {rid} 45") == "✅ 45 min"
    assert svc.on_callback(222, f"/tkb {rid} 60") == "already decided"
    assert svc.on_callback(111, f"/tkb {rid} 45") == "already decided"
    st = state(bus)
    assert st["bonus_min"] == 45 and st["request"] == "approved: 45 min by Parent A"
    assert [b["kind"] for b in st["bonus_bookings"]] == ["credit"]
    (item,) = drain(svc)
    assert (item["op"], item["request_id"]) == ("edit", rid)
    assert "✅ 45 min approved by Parent A" in item["text"].split("\n")


def test_learning_approval_grants_learning(penv):
    bus, store, clock, svc = penv
    rid = open_request(bus, svc, "learning time", 60)
    svc.on_callback(222, f"/tkb {rid} 30")
    assert state(bus)["learn_today_min"] == 30


def test_reject(penv):
    bus, store, clock, svc = penv
    rid = open_request(bus, svc)
    assert svc.on_callback(222, f"/tkb {rid} no") == "❌"
    assert state(bus)["request"] == "rejected by Parent B"
    assert "❌ rejected by Parent B" in drain(svc)[0]["text"].split("\n")


def test_unknown_user_ignored(penv):
    bus, store, clock, svc = penv
    rid = open_request(bus, svc)
    assert svc.on_callback(999, f"/tkb {rid} 60") == "not allowed"
    assert store.get_request(rid)["state"] == "pending"


def test_amount_not_offered_refused(penv):
    bus, store, clock, svc = penv
    rid = open_request(bus, svc, minutes=60)
    assert svc.on_callback(111, f"/tkb {rid} 240") == "invalid"
    assert svc.on_callback(111, "/tkb 9999 5") == "invalid"
    assert store.get_request(rid)["state"] == "pending"


def test_expired_request_callback(penv):
    bus, store, clock, svc = penv
    rid = open_request(bus, svc)
    clock.set(MONDAY + timedelta(days=1, minutes=1))  # after midnight, before the next tick
    assert svc.on_callback(111, f"/tkb {rid} 60") == "expired"
    assert state(bus)["learn_today_min"] == 0
    bus.publish(discovery.set_topic(KID, "request_kind"), "learning time")
    rid2 = open_request(bus, svc)
    bus.publish(discovery.set_topic(KID, "request_withdraw"), "PRESS")
    assert svc.on_callback(111, f"/tkb {rid2} 60") == "withdrawn"


def test_redeem_capped_at_balance_after_deduction(penv):
    bus, store, clock, svc = penv
    set_play(bus, weekly=120)
    svc.book(KID, 60, "direct", "x", "Parent A")
    rid = open_request(bus, svc, "redeem bonus", 60)
    svc.book(KID, -50, "deduct", "y", "Parent A")
    assert svc.on_callback(111, f"/tkb {rid} 60") == "✅ 10 min"
    assert state(bus)["bonus_min"] == 0
    svc.book(KID, 30, "direct", "z", "Parent A")
    rid2 = open_request(bus, svc, "redeem bonus", 30)
    svc.book(KID, -30, "deduct", "y", "Parent A")
    assert svc.on_callback(111, f"/tkb {rid2} 30") == "❌"
    assert state(bus)["request"] == "rejected: playtime reserve is empty"


def test_foreign_callback_returns_none(penv):
    bus, store, clock, svc = penv
    assert svc.on_callback(111, "/garage_open") is None


def test_refusal_does_not_hide_open_request_result(penv):
    bus, store, clock, svc = penv
    rid = open_request(bus, svc, "learning time", 60)
    bus.publish(discovery.set_topic(KID, "request_send"), "PRESS")       # double tap
    assert state(bus)["request"].startswith("pending")
    svc.on_callback(111, f"/tkb {rid} 30")
    assert state(bus)["request"] == "approved: 30 min by Parent A"


# --- wording: computer time, playtime reserve -----------------------------------------------------

DE_KINDS = ["Playtime-Reserve aufstocken", "Playtime-Reserve jetzt einlösen", "Computerzeit jetzt erhöhen",
            "Tag freischalten"]


def test_request_kind_options_follow_language(tmp_path):
    bus, store, clock, svc = make_service(tmp_path, lang="de")
    sel = next(json.loads(p) for t, p in bus.retained.items()
               if t.startswith("homeassistant/select/") and "request_kind" in t)
    assert sel["options"] == DE_KINDS
    assert state(bus)["request_kind"] == "Playtime-Reserve jetzt einlösen"          # default: redeem
    bus.publish(discovery.set_topic(KID, "request_kind"), "Computerzeit jetzt erhöhen")
    assert state(bus)["request_kind"] == "Computerzeit jetzt erhöhen"
    assert [o for _, o in discovery.entities(KID)
            if o["unique_id"].endswith("_request_kind")][0]["options"] == [
        "Top up playtime reserve", "Redeem playtime reserve now", "Raise computer time now", "Unlock the day"]


def test_old_and_other_language_kind_values_still_work(tmp_path):
    bus, store, clock, svc = make_service(tmp_path, lang="de")
    bus.publish(discovery.set_topic(KID, "request_kind"), "learning time")          # value from 0.14
    assert state(bus)["request_kind"] == "Computerzeit jetzt erhöhen"
    bus.publish(discovery.set_topic(KID, "request_kind"), "Top up playtime reserve")
    assert state(bus)["request_kind"] == "Playtime-Reserve aufstocken"
    bus.publish(discovery.set_topic(KID, "request_kind"), "nonsense")
    assert state(bus)["request_kind"] == "Playtime-Reserve aufstocken"


def test_reserve_shown_only_for_redeem_and_credit(tmp_path):
    bus, store, clock, svc = make_service(tmp_path, lang="de")
    set_play(bus, weekly=120)
    svc.book(KID, 70, "direct", "x", "Parent A")
    drain(svc)
    ask(bus, "Computerzeit jetzt erhöhen", 60, "Referat")
    text = drain(svc)[0]["text"]
    assert "Computerzeit jetzt erhöhen" in text and "Playtime-Reserve" not in text and "70" not in text
    bus.publish(discovery.set_topic(KID, "request_withdraw"), "PRESS")
    drain(svc)
    ask(bus, "Playtime-Reserve jetzt einlösen", 30)
    text = drain(svc)[0]["text"]
    assert "Playtime-Reserve jetzt einlösen" in text and "Playtime-Reserve: 70 min" in text


# --- decided messages: original request, decision, separator ---------------------------------------

def test_decided_message_keeps_request_and_ends_with_separator(tmp_path):
    bus, store, clock, svc = make_service(tmp_path, lang="de")
    ask(bus, "Computerzeit jetzt erhöhen", 60, "Referat")
    rid = drain(svc)[0]["request_id"]
    svc.on_callback(111, f"/tkb {rid} 45")
    (item,) = drain(svc)
    lines = item["text"].split("\n")
    assert lines[0] == f"{KID} möchte: Computerzeit jetzt erhöhen, 60 min"
    assert "„Referat“" in lines and "✅ 45 min freigegeben von Parent A" in lines
    assert lines[-1] == bonus.SEPARATOR and "Playtime-Reserve" not in item["text"]


def test_expired_and_withdrawn_messages_end_with_separator(penv):
    bus, store, clock, svc = penv
    ask(bus, "learning time", 30)
    drain(svc)
    bus.publish(discovery.set_topic(KID, "request_withdraw"), "PRESS")
    assert drain(svc)[0]["text"].endswith("\n" + bonus.SEPARATOR)
    ask(bus, "learning time", 30)
    drain(svc)
    clock.set(MONDAY + timedelta(days=1, minutes=1))
    svc.tick()
    assert [i["text"].endswith("\n" + bonus.SEPARATOR) for i in drain(svc) if i["op"] == "edit"] == [True]


# --- request amount: hours slider ------------------------------------------------------------------

def test_request_amount_is_an_hours_slider():
    p = next(o for _, o in discovery.entities(KID) if o["unique_id"].endswith("_request_minutes"))
    assert (p["min"], p["max"], p["step"], p["mode"], p["unit_of_measurement"]) == (0.5, 3, 0.5, "slider", "h")
    assert p["unique_id"] == f"tk_{KID}_request_minutes"                   # same entity: ha-rbac grant stays


def test_hours_from_slider_become_minutes(penv):
    bus, store, clock, svc = penv
    bus.publish(discovery.set_topic(KID, "request_kind"), "learning time")
    bus.publish(discovery.set_topic(KID, "request_minutes"), "1.5")
    assert state(bus)["request_minutes"] == 90
    bus.publish(discovery.set_topic(KID, "request_send"), "PRESS")
    (item,) = drain(svc)
    assert "90 min" in item["text"] and item["buttons"][0] == ("✅ 90", f"/tkb {item['request_id']} 90")


def test_only_half_hours_from_half_to_three(penv):
    bus, store, clock, svc = penv
    for hours in ("0.25", "3.5", "1.25"):
        bus.publish(discovery.set_topic(KID, "request_kind"), "learning time")
        bus.publish(discovery.set_topic(KID, "request_minutes"), hours)
        bus.publish(discovery.set_topic(KID, "request_send"), "PRESS")
        assert drain(svc) == [], hours
        assert state(bus)["request"].startswith("refused")


# --- revoke today's approval (unused part only) ----------------------------------------------------

def approve(bus, svc, kind, minutes, granted=None, reason="x"):
    rid = open_request(bus, svc, kind, minutes, reason)
    assert svc.on_callback(111, f"/tkb {rid} {granted or minutes}").startswith("✅")
    return rid


def test_approved_message_has_undo_button_until_midnight(penv):
    bus, store, clock, svc = penv
    rid = approve(bus, svc, "learning time", 60)
    (item,) = drain(svc)
    assert item["op"] == "edit" and item["buttons"] == [("↩️ Revoke", f"/tkb {rid} undo")]
    clock.set(MONDAY + timedelta(days=1, minutes=1))
    svc.tick()
    edits = [i for i in drain(svc) if i["op"] == "edit"]
    assert [(i["request_id"], i.get("buttons", [])) for i in edits] == [(rid, [])]
    svc.tick()
    assert [i for i in drain(svc) if i["op"] == "edit"] == []          # only once
    assert svc.on_callback(111, f"/tkb {rid} undo") == "too late"


def test_credit_approval_has_no_undo(penv):
    bus, store, clock, svc = penv
    approve(bus, svc, "credit bonus", 60)
    assert drain(svc)[0].get("buttons", []) == []


def test_revoke_learning_takes_back_unused_only(penv):
    bus, store, clock, svc = penv
    set_daily(bus, 60)
    rid = approve(bus, svc, "learning time", 60)                        # today's limit 120
    usage_on(bus, MONDAY.date(), play_s=0, total_s=90 * 60)
    drain(svc)
    assert svc.on_callback(222, f"/tkb {rid} undo") == "↩️ 30 min"
    st = state(bus)
    assert st["learn_today_min"] == 30 and st["request"] == "revoked: 30 min by Parent B"
    assert remaining(bus).total_s == 0
    (item,) = drain(svc)
    assert "↩️ 30 min revoked by Parent B" in item["text"].split("\n") and item.get("buttons", []) == []
    assert svc.on_callback(111, f"/tkb {rid} undo") == "already revoked"
    assert svc.on_callback(999, f"/tkb {rid} undo") == "not allowed"


def test_revoke_redeem_returns_unused_to_reserve(penv):
    bus, store, clock, svc = penv
    set_play(bus, weekly=120)
    svc.book(KID, 60, "direct", "x", "Parent A")
    rid = approve(bus, svc, "redeem bonus", 60)                         # play allowance 180
    usage_on(bus, MONDAY.date(), play_s=150 * 60, total_s=150 * 60)
    assert svc.on_callback(111, f"/tkb {rid} undo") == "↩️ 30 min"
    st = state(bus)
    assert st["bonus_min"] == 30 and st["bonus_bookings"][0]["kind"] == "revoke"
    assert remaining(bus).play_s == 0
    clock.set(MONDAY + timedelta(days=1, minutes=1))
    svc.tick()
    assert state(bus)["bonus_min"] == 30                                # nothing returned twice


def test_revoke_with_nothing_unused(penv):
    bus, store, clock, svc = penv
    set_daily(bus, 60)
    rid = approve(bus, svc, "learning time", 30)
    usage_on(bus, MONDAY.date(), play_s=0, total_s=90 * 60)             # all used
    assert svc.on_callback(111, f"/tkb {rid} undo") == "↩️ 0 min"
    assert state(bus)["learn_today_min"] == 30


def test_parent_card_revokes_all_of_today(penv):
    bus, store, clock, svc = penv
    approve(bus, svc, "learning time", 30)
    approve(bus, svc, "learning time", 60)
    approve(bus, svc, "credit bonus", 30)
    drain(svc)
    bus.publish(discovery.set_topic(KID, "bonus_revoke"), "PRESS")
    st = state(bus)
    assert st["learn_today_min"] == 0 and st["bonus_min"] == 30         # credit stays
    edits = drain(svc)
    assert len(edits) == 2 and all("by parent" in i["text"] for i in edits)


def test_revoke_button_in_discovery_not_for_kids():
    objs = {p["unique_id"].removeprefix(f"tk_{KID}_") for _, p in discovery.entities(KID)}
    assert "bonus_revoke" in objs and "bonus_revoke" not in discovery.KID_CONTROLS
