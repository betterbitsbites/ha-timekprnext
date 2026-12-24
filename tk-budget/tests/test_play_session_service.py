"""Play time on demand and the game lock mode "running" (spec 2026-12-23-play-session-design.md)."""

from datetime import timedelta

import pytest

from tk_budget import discovery
from tk_budget.play_groups import DEFAULT_PLAY_GROUPS
from tk_budget.service import BudgetService
from tk_budget.store import Store
from tk_protocol import topics
from tk_protocol.bus import InMemoryBus
from tk_protocol.clock import FixedClock
from tk_protocol.payloads import Action, Sessions

from test_service import KID, MONDAY, report, state

PLAY_LABEL = "Play time"


def make(tmp_path, mode=None, play_min=60):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    store.set_setting(KID, discovery.PLAY_DAY_KEY, "ON")
    store.set_setting(KID, "daily_play_min", str(play_min))
    clock = FixedClock(MONDAY)
    svc = BudgetService(bus, store, clock, play_groups=DEFAULT_PLAY_GROUPS,
                        game_lock_modes={KID: mode} if mode else None)
    locks = []
    svc.set_game_lock_listener(lambda kid, locked: locks.append(locked))
    svc.start()
    report(bus, "pc1", 60)
    return bus, store, clock, svc, locks


def at_pc(bus, playing="", state="active", host="pc1"):
    bus.publish(topics.sessions(host, KID), Sessions(count=1, locked=1 if state == "locked" else 0, state=state,
                                                     kind="wayland", playing=playing).to_json(), retain=True)


def press(bus, key, payload="PRESS"):
    bus.publish(discovery.set_topic(KID, key), payload)


def actions(bus):
    return [Action.from_json(p) for t, p, _ in bus.published if t == topics.action(KID)]


@pytest.fixture
def run(tmp_path):
    bus, store, clock, svc, locks = make(tmp_path, mode="running")
    at_pc(bus)
    return bus, store, clock, svc, locks


def test_start_sends_play_start_for_the_chosen_duration(run):
    bus, store, clock, svc, locks = run
    press(bus, "play_start")
    a = actions(bus)[-1]
    assert (a.op, a.seconds) == ("play_start", 1800)
    assert state(bus)["play_session"] == "runs until 10:30"


@pytest.mark.parametrize("choice, seconds", [("15 min", 900), ("60 min", 3600), ("until stopped", 14 * 3600)])
def test_duration(run, choice, seconds):
    bus, store, clock, svc, locks = run
    press(bus, "play_duration", choice)
    assert state(bus)["play_duration"] == choice
    press(bus, "play_start")
    assert actions(bus)[-1].seconds == seconds


def test_start_refused_while_the_day_waits_for_unlock(run):
    bus, store, clock, svc, locks = run
    store.set_setting(KID, discovery.DAY_UNLOCK_KEY, "ON")  # set before today: today waits for the unlock
    press(bus, "play_start")
    assert actions(bus) == [] and state(bus)["play_session"] == "day not unlocked"


def test_start_refused_without_play_time_left(tmp_path):
    bus, store, clock, svc, locks = make(tmp_path, mode="running", play_min=0)
    at_pc(bus)
    press(bus, "play_start")
    assert actions(bus) == [] and state(bus)["play_session"] == "no play time left"


def test_start_refused_when_not_active_at_any_pc(run):
    bus, store, clock, svc, locks = run
    at_pc(bus, state="locked")
    press(bus, "play_start")
    assert actions(bus) == [] and state(bus)["play_session"] == "not active at any PC"


def test_stop_sends_play_stop(run):
    bus, store, clock, svc, locks = run
    press(bus, "play_start")
    press(bus, "play_stop")
    assert [a.op for a in actions(bus)] == ["play_start", "play_stop"]
    assert state(bus)["play_session"] == "not started"


def test_running_mode_opens_on_start_and_closes_on_stop(run):
    bus, store, clock, svc, locks = run
    assert locks[-1] is True  # time left, but nothing played
    press(bus, "play_start")
    assert locks[-1] is False and state(bus)["game_lock"] is False
    press(bus, "play_stop")
    assert locks[-1] is True


def test_running_mode_follows_play_with_a_60_s_delay(run):
    bus, store, clock, svc, locks = run
    at_pc(bus, playing="Steam")
    assert locks[-1] is False
    clock.set(clock.now() + timedelta(seconds=45))
    at_pc(bus, playing="")
    assert locks[-1] is False  # a launcher handing over to its game: still open
    clock.set(clock.now() + timedelta(seconds=16))
    svc.tick()
    assert locks[-1] is True


def test_start_that_never_shows_closes_after_the_grace(run):
    bus, store, clock, svc, locks = run
    press(bus, "play_start")
    clock.set(clock.now() + timedelta(seconds=121))
    svc.tick()
    assert locks[-1] is True and state(bus)["play_session"] == "not started at any PC"


def test_session_shown_then_ended_by_timekpr(run):
    bus, store, clock, svc, locks = run
    press(bus, "play_start")
    at_pc(bus, playing=PLAY_LABEL)
    clock.set(clock.now() + timedelta(seconds=150))
    svc.tick()
    assert state(bus)["play_session"] == "runs until 10:30" and locks[-1] is False
    at_pc(bus, playing="")
    assert state(bus)["play_session"] == "not started"


def test_session_ends_at_its_time(run):
    bus, store, clock, svc, locks = run
    press(bus, "play_start")
    at_pc(bus, playing=PLAY_LABEL)
    clock.set(clock.now() + timedelta(minutes=31))
    at_pc(bus, playing="")  # the placeholder ended by itself
    assert state(bus)["play_session"] == "not started"


def test_left_mode_keeps_the_old_rule(tmp_path):
    bus, store, clock, svc, locks = make(tmp_path)
    at_pc(bus)
    assert locks == [False]  # time left: open, even without play
    press(bus, "play_start")
    assert actions(bus)[-1].op == "play_start"  # the buttons work in both modes


def test_entities_on_the_kids_device(tmp_path):
    bus, *_ = make(tmp_path)
    for comp, obj in (("button", "play_start"), ("button", "play_stop"), ("select", "play_duration"),
                      ("sensor", "play_session")):
        import json
        cfg = json.loads(bus.retained[f"homeassistant/{comp}/tk_{KID}/{obj}/config"])
        assert "Parents" not in cfg["device"]["name"], obj
    assert set(discovery.PLAY_CONTROLS) <= set(discovery.KID_CONTROLS)


# --- final review fixes ----------------------------------------------------------------------------

def test_stop_closes_at_once_after_play_showed(run):
    bus, store, clock, svc, locks = run
    press(bus, "play_start")
    at_pc(bus, playing=PLAY_LABEL)
    clock.set(clock.now() + timedelta(seconds=150))
    svc.tick()
    press(bus, "play_stop")
    assert locks[-1] is True
    clock.set(clock.now() + timedelta(seconds=30))
    svc.tick()
    assert locks[-1] is True  # the old report with play does not reopen it
    clock.set(clock.now() + timedelta(seconds=5))
    at_pc(bus, playing="")  # the agent's report after the stop
    clock.set(clock.now() + timedelta(seconds=60))
    at_pc(bus, playing="Steam")  # a new game later counts again
    assert locks[-1] is False


def test_second_start_while_running_is_ignored(run):
    bus, store, clock, svc, locks = run
    press(bus, "play_start")
    at_pc(bus, playing=PLAY_LABEL)
    clock.set(clock.now() + timedelta(minutes=20))
    press(bus, "play_duration", "60 min")
    press(bus, "play_start")
    assert [a.op for a in actions(bus)] == ["play_start"]
    assert state(bus)["play_session"] == "runs until 10:30" and state(bus)["play_session_on"] is True


def test_session_lost_by_a_restart_still_shows_running(run):
    bus, store, clock, svc, locks = run
    svc._play_sessions.clear()  # as after an add-on restart
    at_pc(bus, playing=PLAY_LABEL)
    assert state(bus)["play_session"] == "running" and state(bus)["play_session_on"] is True


def test_start_refused_in_a_text_session_only(run):
    bus, store, clock, svc, locks = run
    bus.publish(topics.sessions("pc1", KID), Sessions(count=1, locked=0, state="active", kind="tty").to_json(),
                retain=True)
    press(bus, "play_start")
    assert actions(bus) == [] and state(bus)["play_session"] == "not active at any PC"


def test_start_refused_when_pc_time_is_up(tmp_path):
    bus, store, clock, svc, locks = make(tmp_path, mode="running")
    store.set_setting(KID, "weekly_total_min", "1")
    store.set_setting(KID, "limit_active", "ON")
    store.set_setting(KID, discovery.PLAY_DAY_KEY, "OFF")
    at_pc(bus)
    press(bus, "play_start")
    assert actions(bus) == [] and state(bus)["play_session"] == "no time left"


def test_start_refused_without_play_groups(tmp_path):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    svc = BudgetService(bus, store, FixedClock(MONDAY))
    svc.start()
    report(bus, "pc1", 60)
    at_pc(bus)
    press(bus, "play_start")
    assert actions(bus) == [] and state(bus)["play_session"] == "no play groups"


def test_start_right_after_stop_counts_the_new_session(run):
    bus, store, clock, svc, locks = run
    press(bus, "play_start")
    at_pc(bus, playing=PLAY_LABEL)
    clock.set(clock.now() + timedelta(minutes=5))
    press(bus, "play_stop")
    at_pc(bus, playing="")  # the agent ended the placeholder
    clock.set(clock.now() + timedelta(seconds=5))
    press(bus, "play_start")  # changed their mind
    clock.set(clock.now() + timedelta(seconds=3))
    at_pc(bus, playing=PLAY_LABEL)  # the new placeholder, within the stop's quiet window
    clock.set(clock.now() + timedelta(minutes=3))
    svc.tick()
    assert state(bus)["play_session"].startswith("runs until") and locks[-1] is False


@pytest.fixture
def berlin(monkeypatch):
    import time
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_until_stopped_over_the_clock_change_sends_real_seconds(tmp_path, berlin):
    from datetime import datetime
    bus, store, clock, svc, locks = make(tmp_path, mode="running")
    clock.set(datetime(2027, 3, 28, 0, 30))  # clocks go forward at 02:00: 22.5 real hours to midnight
    report(bus, "pc1", 60)
    at_pc(bus)
    press(bus, "play_duration", "until stopped")
    press(bus, "play_start")
    assert actions(bus)[-1].seconds == 22 * 3600 + 1800
