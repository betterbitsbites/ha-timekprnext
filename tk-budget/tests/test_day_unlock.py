"""Day unlock (spec 2026-12-06-day-unlock-design.md): free minutes and no play until a parent unlocks."""

from datetime import timedelta

import pytest

from tk_budget import discovery
from tk_budget.service import BudgetService
from tk_protocol.bus import InMemoryBus

from test_bonus_service import PARENTS, ask, drain, make_service
from test_service import KID, MONDAY, env, presence, remaining, report, state  # noqa: F401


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


# --- unlock request ------------------------------------------------------------------------------

@pytest.fixture
def penv_parents(tmp_path):
    bus, store, clock, svc = make_service(tmp_path)
    store.set_setting(KID, "day_unlock", "ON")
    svc.republish(KID)
    drain(svc)
    return bus, store, clock, svc


def sends(svc):
    return [i for i in drain(svc) if i["op"] == "send"]


def test_first_login_asks_once(penv_parents):
    bus, store, clock, svc = penv_parents
    presence(bus, "pc1")
    presence(bus, "pc2")
    presence(bus, "pc1", count=0, st="none", kind="none")
    presence(bus, "pc1")
    out = sends(svc)
    assert len(out) == 1 and "pc1" in out[0]["text"] and "unlock the day" in out[0]["text"]
    assert [b[0] for b in out[0]["buttons"]] == ["✅", "❌"]
    assert state(bus)["request"] == "waiting: unlock the day"


def test_restart_does_not_ask_again(penv_parents):
    bus, store, clock, svc = penv_parents
    presence(bus, "pc1")
    rid = sends(svc)[0]["request_id"]
    svc.on_callback(111, f"/tkb {rid} no")            # rejected: the kid stays locked
    bus2 = InMemoryBus()
    svc2 = BudgetService(bus2, store, clock, parents=PARENTS)
    svc2.start()
    presence(bus2, "pc1")
    assert sends(svc2) == []


def test_still_logged_in_at_midnight_asks_on_tick(penv_parents):
    bus, store, clock, svc = penv_parents
    presence(bus, "pc1")
    rid = sends(svc)[0]["request_id"]
    assert svc.on_callback(111, f"/tkb {rid} 0") == "✅ unlocked"
    assert state(bus)["day_locked"] is False
    clock.set(MONDAY + timedelta(days=1))
    svc.tick()
    assert state(bus)["day_locked"] is True
    assert len(sends(svc)) == 1


def test_approve_unlocks_and_reject_keeps_locked(penv_parents):
    bus, store, clock, svc = penv_parents
    presence(bus, "pc1")
    rid = sends(svc)[0]["request_id"]
    assert svc.on_callback(111, f"/tkb {rid} 15") == "invalid"
    assert svc.on_callback(111, f"/tkb {rid} no") == "❌"
    assert state(bus)["day_locked"] is True
    ask(bus, "Unlock the day", 30)
    rid = sends(svc)[0]["request_id"]
    svc.on_callback(222, f"/tkb {rid} 0")
    assert state(bus)["day_locked"] is False
    assert state(bus)["request"] == "day unlocked by Parent B"
    edits = [i for i in drain(svc) if i["op"] == "edit"]
    assert "✅ day unlocked by Parent B" in edits[-1]["text"]


def test_answer_after_midnight_does_not_unlock_new_day(penv_parents):
    bus, store, clock, svc = penv_parents
    presence(bus, "pc1")
    rid = sends(svc)[0]["request_id"]
    clock.set(MONDAY.replace(hour=0, minute=0, second=30) + timedelta(days=1))
    assert svc.on_callback(111, f"/tkb {rid} 0") == "expired"
    assert state(bus)["day_locked"] is True


def test_kid_can_ask_again_after_reject(penv_parents):
    bus, store, clock, svc = penv_parents
    presence(bus, "pc1")
    svc.on_callback(111, f"/tkb {sends(svc)[0]['request_id']} no")
    ask(bus, "Tag freischalten", 30)
    out = sends(svc)
    assert len(out) == 1 and out[0]["text"] == "kid-a would like to unlock the day"
    ask(bus, "Unlock the day", 30)                    # one open unlock request at a time
    assert sends(svc) == []


def test_other_kinds_refused_while_locked(penv_parents):
    bus, store, clock, svc = penv_parents
    ask(bus, "Raise computer time now", 30)
    assert sends(svc) == []
    assert state(bus)["request"] == "refused: unlock the day first"


def test_unlock_request_alongside_open_top_up(penv_parents):
    bus, store, clock, svc = penv_parents
    store.set_setting(KID, "unlocked_day", MONDAY.date().isoformat())
    ask(bus, "Top up playtime reserve", 30, "dishes")
    top_up = sends(svc)[0]["request_id"]
    clock.set(MONDAY + timedelta(days=1))
    svc.tick()
    presence(bus, "pc1")
    out = sends(svc)
    assert len(out) == 1 and out[0]["request_id"] != top_up
    bus.publish(discovery.set_topic(KID, "request_withdraw"), "PRESS")
    assert store.get_request(out[0]["request_id"])["state"] == "withdrawn"
    assert store.get_request(top_up)["state"] == "pending"


def test_parents_button_unlocks_and_settles(penv_parents):
    bus, store, clock, svc = penv_parents
    presence(bus, "pc1")
    rid = sends(svc)[0]["request_id"]
    bus.publish(discovery.set_topic(KID, "unlock_day"), "PRESS")
    assert state(bus)["day_locked"] is False
    assert store.get_request(rid)["state"] == "approved"
    edits = [i for i in drain(svc) if i["op"] == "edit"]
    assert edits and "Home Assistant" in edits[-1]["text"]


def test_parents_button_before_login_means_no_ask(penv_parents):
    bus, store, clock, svc = penv_parents
    bus.publish(discovery.set_topic(KID, "unlock_day"), "PRESS")
    presence(bus, "pc1")
    assert sends(svc) == []


def test_kid_send_refused_when_already_unlocked(penv_parents):
    bus, store, clock, svc = penv_parents
    bus.publish(discovery.set_topic(KID, "unlock_day"), "PRESS")
    ask(bus, "Unlock the day", 30)
    assert sends(svc) == []
    assert state(bus)["request"] == "refused: the day is already unlocked"


def test_unlock_button_discovered():
    by_id = {p["unique_id"]: (t, p) for t, p in discovery.entities(KID)}
    topic, p = by_id[f"tk_{KID}_unlock_day"]
    assert topic.startswith("homeassistant/button/") and p["command_topic"] == discovery.set_topic(KID, "unlock_day")
    assert "unlock" in discovery.REQUEST_KIND_LABELS["en"] and discovery.request_kind("Tag freischalten") == "unlock"


# --- review fixes: ask only for someone really at the PC -----------------------------------------

def test_stale_retained_session_after_restart_does_not_ask(penv_parents):
    bus, store, clock, svc = penv_parents
    stale = InMemoryBus()
    presence(stale, "pc1")                            # retained from yesterday, PC since powered off
    svc2 = BudgetService(stale, store, clock, parents=PARENTS)
    svc2.start()
    svc2.tick()
    assert sends(svc2) == []
    presence(stale, "pc1")                            # a fresh login report asks
    assert len(sends(svc2)) == 1


def test_locked_screen_does_not_ask_until_unlocked(penv_parents):
    bus, store, clock, svc = penv_parents
    presence(bus, "pc1", locked=1, st="locked")
    svc.tick()
    assert sends(svc) == []
    presence(bus, "pc1", locked=0, st="active")
    assert len(sends(svc)) == 1


def test_locked_overnight_does_not_ask_at_midnight(penv_parents):
    bus, store, clock, svc = penv_parents
    store.set_setting(KID, "unlocked_day", MONDAY.date().isoformat())
    presence(bus, "pc1", locked=1, st="locked")
    clock.set(MONDAY + timedelta(days=1))
    svc.tick()
    assert state(bus)["day_locked"] is True and sends(svc) == []


# --- relock the day (2026-12-16): withdraw today's unlock, with 2 minutes to save -------------------

def relock(bus):
    bus.publish(discovery.set_topic(KID, "relock_day"), "PRESS")


def test_relock_locks_today_with_two_minutes_to_save(env):
    bus, store, clock, svc = locked_env(env)
    bus.publish(discovery.set_topic(KID, "unlock_day"), "PRESS")
    report(bus, "pc1", 30 * 60)
    relock(bus)
    r = remaining(bus)
    assert state(bus)["day_locked"] is True
    assert (r.limited, r.total_s, r.play_limited, r.play_s) == (True, 120, True, 120)  # games too: save them
    report(bus, "pc1", 31 * 60)
    assert (remaining(bus).total_s, remaining(bus).play_s) == (60, 60)
    report(bus, "pc1", 33 * 60)
    assert (remaining(bus).total_s, remaining(bus).play_s) == (0, 0)


def test_relock_grace_holds_the_game_lock_until_it_is_used(env):
    bus, store, clock, svc = locked_env(env)
    seen = []
    svc.set_game_lock_listener(lambda kid, locked: seen.append(locked))
    bus.publish(discovery.set_topic(KID, "unlock_day"), "PRESS")
    report(bus, "pc1", 30 * 60)
    relock(bus)
    assert seen[-1] is False                          # 2 minutes to save, online games included
    report(bus, "pc1", 32 * 60)
    assert seen[-1] is True


def test_relock_free_minutes_beyond_the_grace_stay_without_play(env):
    bus, store, clock, svc = locked_env(env)          # 5 free minutes, 1 used before the unlock
    report(bus, "pc1", 60)
    bus.publish(discovery.set_topic(KID, "unlock_day"), "PRESS")
    relock(bus)
    r = remaining(bus)
    assert (r.total_s, r.play_s) == (4 * 60, 2 * 60)


def test_relock_keeps_unused_free_minutes(env):
    bus, store, clock, svc = locked_env(env)          # 5 free minutes, 1 used before the unlock
    report(bus, "pc1", 60)
    bus.publish(discovery.set_topic(KID, "unlock_day"), "PRESS")
    relock(bus)
    assert remaining(bus).total_s == 4 * 60


def test_relock_only_on_an_unlocked_gated_day(env):
    bus, store, clock, svc = env                      # gate off
    relock(bus)
    assert state(bus)["day_locked"] is False and remaining(bus).total_s == 600 * 60
    bus, store, clock, svc = locked_env(env)          # gate on, today still locked
    report(bus, "pc1", 3 * 60)
    relock(bus)
    assert remaining(bus).total_s == 2 * 60           # free minutes only, no extra grace


def test_relock_grace_is_for_today_only(env):
    bus, store, clock, svc = locked_env(env)
    bus.publish(discovery.set_topic(KID, "unlock_day"), "PRESS")
    report(bus, "pc1", 30 * 60)
    relock(bus)
    clock.set(MONDAY + timedelta(days=1))
    svc.tick()
    report(bus, "pc1", 30 * 60, day="2026-11-17", day_s=0)
    assert remaining(bus).total_s == 5 * 60


def test_relock_withdraws_the_unlock_and_the_kid_asks_again(penv_parents):
    bus, store, clock, svc = penv_parents
    presence(bus, "pc1")
    rid = sends(svc)[0]["request_id"]
    bus.publish(discovery.set_topic(KID, "unlock_day"), "PRESS")
    drain(svc)
    relock(bus)
    assert store.get_request(rid)["state"] == "revoked"
    assert state(bus)["request"] == "day unlock withdrawn by Home Assistant"
    presence(bus, "pc1")
    assert sends(svc) == []                           # no second automatic request today
    ask(bus, "Unlock the day", 30)
    assert len(sends(svc)) == 1


def test_relock_button_discovered():
    by_id = {p["unique_id"]: (t, p) for t, p in discovery.entities(KID)}
    topic, p = by_id[f"tk_{KID}_relock_day"]
    assert topic.startswith("homeassistant/button/") and p["command_topic"] == discovery.set_topic(KID, "relock_day")
    assert p["name"] == "Relock day"
