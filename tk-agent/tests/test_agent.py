import dataclasses
import json
import logging
from datetime import datetime, timedelta

from pathlib import Path

import pytest

from tk_agent.agent import Agent
from tk_agent.config import Config
from tk_agent.meter import UsageMeter
from tk_protocol import topics
from tk_protocol.bus import InMemoryBus
from tk_protocol.clock import FixedClock
from tk_agent.sessions import Loginctl, LoginctlError, Session
from tk_protocol.payloads import Action, Applied, Event, Remaining, Settings, Sessions, Usage

USER = KID = "kid-a"  # the timekpr user name is the kid id
HOST = "pc1"
WEEK = "2026-W47"
MON_10 = datetime(2026, 11, 16, 10, 0)


class FakeTimekpra:
    """Simulates timekpr: time left ticks down while the user is active and is capped at midnight."""

    def __init__(self, clock: FixedClock, left: int = 86400) -> None:
        self.clock = clock
        self.left = left
        self.play_left = 86400  # PlayTime left; timekpr shows it capped by the total time left
        self.play_writes: list[tuple[str, int]] = []
        # like timekpr: --setplaytimeleft changes only the balance; play left is recalculated in its
        # poll loop (every 3 s), so a read right after a write still shows the old value
        self.play_pending: tuple[int, datetime] | None = None
        self.play_enabled = True  # False: PlayTime off in timekpr, play left reads 0, writes ignored
        self.play_consumed = 0
        self.playing = False  # a PlayTime activity runs (ACTUAL_ACTIVE_PLAYTIME_ACTIVITY_COUNT > 0)
        self.activities = ""  # PLAYTIME_ACTIVITIES of --getuserinfo
        self.activities_calls = 0
        self.activity_writes: list[tuple[str, str]] = []
        self.fail_activity_writes = 0  # next n set_play_activities() calls raise
        self.rt_calls = 0  # play_rt() calls (one --getuserinfort each)
        self.writes: list[tuple[str, int]] = []
        self.lockouts: list[tuple[str, str]] = []
        self.consumed = 0
        self.user_list = [USER]
        self.fail_users = 0  # next n users() calls raise
        self.logged_out: set[str] = set()  # no session: no real-time info, writes have no effect

    def users(self) -> list[str]:
        if self.fail_users:
            self.fail_users -= 1
            raise RuntimeError("timekpra --userlist failed")
        return list(self.user_list)

    def _cap(self) -> int:
        now = self.clock.now()
        midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time())
        return int((midnight - now).total_seconds())

    def time_left_s(self, user: str) -> int | None:
        if user in self.logged_out:
            return None
        return min(self.left, self._cap())

    def set_time_left_s(self, user: str, seconds: int) -> None:
        self.writes.append((user, seconds))
        if user not in self.logged_out:
            self.left = seconds

    def set_lockout_type(self, user: str, value: str) -> None:
        self.lockouts.append((user, value))

    def _settle_play(self, force: bool = False) -> None:
        if self.play_pending is not None and (force or self.clock.now() - self.play_pending[1] >= timedelta(seconds=3)):
            self.play_left = self.play_pending[0]
            self.play_pending = None

    def play_left_s(self, user: str) -> int | None:
        self._settle_play()
        if user in self.logged_out:
            return None
        if not self.play_enabled:
            return 0
        return min(self.play_left, self.time_left_s(user))

    def play_rt(self, user: str) -> tuple[int, int] | None:
        self.rt_calls += 1
        left = self.play_left_s(user)
        return None if left is None else (left, 1 if self.playing else 0)

    def play_activities(self, user: str) -> str:
        self.activities_calls += 1
        return self.activities

    def set_play_activities(self, user: str, value: str) -> None:
        if self.fail_activity_writes:
            self.fail_activity_writes -= 1
            raise RuntimeError("timekpra --setplaytimeactivities failed")
        self.activity_writes.append((user, value))
        self.activities = value

    def set_play_left_s(self, user: str, seconds: int) -> None:
        self.play_writes.append((user, seconds))
        if user not in self.logged_out and self.play_enabled:
            self.play_pending = (seconds, self.clock.now())

    def run(self, seconds: int, playing: bool = True) -> None:
        """User active for `seconds` (playing: a PlayTime activity runs); the clock advances too."""
        self._settle_play(force=seconds >= 3)
        used = min(seconds, self.time_left_s(USER))
        self.playing = playing  # the game is still running when the agent reads next
        if playing and self.play_enabled:
            played = min(seconds, self.play_left_s(USER))
            self.play_left -= played
            self.play_consumed += played
        self.left -= used
        self.consumed += used
        self.clock.set(self.clock.now() + timedelta(seconds=seconds))


class FakeSessions:
    def __init__(self) -> None:
        self.by_user: dict[str, list[Session]] = {}
        self.error: Exception | None = None
        self.ended_sessions: list[str] = []
        self.ended_users: list[str] = []

    def sessions(self, user: str) -> list[Session]:
        if self.error:
            raise self.error
        return list(self.by_user.get(user, []))

    def terminate_session(self, session_id: str) -> None:
        self.ended_sessions.append(session_id)

    def terminate_user(self, user: str) -> None:
        self.ended_users.append(user)


def sess(id, state="active", locked=False):
    return Session(id=id, cls="user", type="wayland", state=state, locked=locked, remote=False)


@pytest.fixture
def senv(env):
    agent, bus, tk, clock = env
    fs = FakeSessions()
    agent = Agent(agent.cfg, bus, tk, agent._meter_factory, clock, fs)
    agent.start()
    return agent, bus, tk, clock, fs


def published_sessions(bus):
    """(count, locked) of every sessions report; presence fields are tested separately."""
    return [(r.count, r.locked) for r in (Sessions.from_json(p) for t, p, _ in bus.published
                                          if t == topics.sessions(HOST, KID))]


@pytest.fixture
def env(tmp_path):
    clock = FixedClock(MON_10)
    bus = InMemoryBus()
    tk = FakeTimekpra(clock)
    cfg = Config(broker_host="b", broker_port=1883, username="u", password="p", host_id=HOST,
                 interval_s=45, state_dir=str(tmp_path))
    agent = Agent(cfg, bus, tk, lambda user: UsageMeter(str(tmp_path / f"{user}.json"), clock), clock)
    return agent, bus, tk, clock


def usage(bus) -> Usage:
    return Usage.from_json(bus.retained[topics.usage(HOST, KID)])


def events(bus) -> list[str]:
    return [Event.from_json(p).type for t, p, _ in bus.published if t == topics.event(HOST, KID)]


def send_remaining(bus, total_s, week=WEEK, kid=KID, limited=True):
    bus.publish(topics.remaining(kid), Remaining(week=week, total_s=total_s, limited=limited).to_json(),
                retain=True)


def new_agent(agent, bus, tk, clock, tmp_path):
    return Agent(agent.cfg, bus, tk, lambda u: UsageMeter(str(tmp_path / f"{u}.json"), clock), clock)


def test_start_publishes_online_without_discovery(env):
    agent, bus, *_ = env
    agent.start()
    assert bus.retained[topics.status(HOST)] == "online"
    assert not any(t.startswith("homeassistant/") for t in bus.retained)


def test_unlimited_never_writes(env):
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 0, limited=False)
    for _ in range(3):
        agent.tick()
        tk.run(45)
    agent.tick()
    assert tk.writes == [] and events(bus) == []
    assert usage(bus).total_s == 135


def test_no_remaining_reports_every_listed_user(env):
    agent, bus, tk, _ = env
    tk.user_list = ["kid-a", "kid-b", "parent"]
    agent.start()
    agent.tick()
    assert tk.writes == []
    for user in tk.user_list:
        assert topics.usage(HOST, user) in bus.retained


def test_unlimit_releases_once_even_after_restart(env, tmp_path):
    agent, bus, tk, clock = env
    agent.start()
    send_remaining(bus, 0)
    agent.tick()
    assert tk.writes == [(USER, 0)]
    send_remaining(bus, 0, limited=False)
    agent.tick()
    agent.tick()
    assert tk.writes == [(USER, 0), (USER, 86400)]
    agent2 = new_agent(agent, bus, tk, clock, tmp_path)
    agent2.start()  # the retained unlimited remaining is delivered again
    agent2.tick()
    assert tk.writes == [(USER, 0), (USER, 86400)]
    send_remaining(bus, 300)
    agent2.tick()
    assert tk.writes[-1][0] == USER and 0 < tk.writes[-1][1] <= 300


def test_user_appearing_later_uses_retained_remaining(env):
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 600, kid="kid-b")
    agent.tick()
    assert tk.writes == []
    tk.user_list.append("kid-b")
    agent.tick()
    assert tk.writes == [("kid-b", 600)]


def test_invalid_and_host_named_users_skipped(env, caplog):
    agent, bus, tk, _ = env
    tk.user_list = ["Kid", HOST, "kid-a"]
    agent.start()
    agent.tick()
    agent.tick()
    usage_topics = [t for t in bus.retained if t.endswith("/usage")]
    assert usage_topics == [topics.usage(HOST, "kid-a")]
    assert caplog.text.count("user 'Kid'") == 1
    assert caplog.text.count(f"user '{HOST}'") == 1


def test_userlist_failure_keeps_last_users(env):
    agent, bus, tk, _ = env
    agent.start()
    agent.tick()
    tk.fail_users = 1
    send_remaining(bus, 600)
    agent.tick()
    assert tk.writes == [(USER, 600)]


def test_timekpr_not_ready_at_start_is_a_warning(env, caplog):
    agent, bus, tk, _ = env
    tk.fail_users = 3
    with caplog.at_level(logging.WARNING, logger="tk_agent.agent"):
        agent.start()
        agent.tick()
        agent.tick()
        agent.tick()
    msgs = [(r.levelno, r.getMessage()) for r in caplog.records if "timekpr" in r.getMessage()]
    assert [m for m in msgs if m[0] >= logging.ERROR] == [], msgs
    assert len([m for m in msgs if "not ready yet" in m[1]]) == 1, msgs
    agent.tick()
    assert KID in agent._users


def test_timekpr_failing_later_is_an_error(env, caplog):
    agent, bus, tk, _ = env
    agent.start()
    agent.tick()
    tk.fail_users = 1
    with caplog.at_level(logging.WARNING, logger="tk_agent.agent"):
        agent.tick()
    assert any(r.levelno == logging.ERROR and "cannot list timekpr users" in r.getMessage() for r in caplog.records)


def test_usage_published_cumulative_and_retained(env):
    agent, bus, tk, _ = env
    agent.start()
    agent.tick()
    tk.run(45)
    agent.tick()
    tk.run(45)
    agent.tick()
    assert usage(bus) == Usage(week=WEEK, total_s=90, day="2026-11-16", total_day_s=90, play_s=90, play_day_s=90)
    assert (topics.usage(HOST, KID), usage(bus).to_json(), True) in bus.published


def test_no_remaining_means_no_write(env):
    agent, bus, tk, _ = env
    agent.start()
    agent.tick()
    tk.run(45)
    agent.tick()
    assert tk.writes == []


def test_remaining_applied_as_time_left(env):
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 5400)
    agent.tick()
    assert tk.writes == [(USER, 5400)]


def test_remaining_capped_at_24h(env):
    agent, bus, tk, _ = env
    tk.left = 3000
    agent.start()
    send_remaining(bus, 200000)
    agent.tick()
    assert tk.writes == [(USER, 86400)]


def test_unchanged_remaining_not_rewritten(env):
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 5400)
    agent.tick()
    tk.run(45)
    agent.tick()
    assert tk.writes == [(USER, 5400)]


def test_capped_by_midnight_not_rewritten_every_tick(env):
    agent, bus, tk, clock = env
    clock.set(datetime(2026, 11, 16, 23, 0))
    tk.left = 3600  # timekpr shows time until midnight
    agent.start()
    send_remaining(bus, 20000)
    for _ in range(3):
        agent.tick()
        tk.run(45)
    assert tk.writes == []


def test_broker_outage_keeps_enforcing_last_remaining(env):
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 600)
    agent.tick()
    bus.drop()
    for _ in range(20):
        tk.run(45)
        agent.tick()  # must not raise, must not hand the old 600 s back
    assert tk.consumed <= 600
    assert tk.time_left_s(USER) == 0
    bus.reconnect()
    agent.tick()
    assert usage(bus).total_s == tk.consumed


def test_time_up_event_once(env):
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 0)
    agent.tick()
    agent.tick()
    assert events(bus).count("time_up") == 1


def test_time_low_event_once_and_rearmed(env):
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 250)
    agent.tick()
    agent.tick()
    assert events(bus).count("time_low") == 1
    send_remaining(bus, 3600)
    agent.tick()
    send_remaining(bus, 200)
    agent.tick()
    assert events(bus).count("time_low") == 2


def play_settings(bus, wanted, known, rev=1):
    s = Settings(time_up_action="lock", rev=rev, play_activities=wanted, play_known=known)
    bus.publish(topics.settings(KID), s.to_json(), retain=True)


def test_play_activities_from_ha_merged_once(env):
    agent, bus, tk, _ = env
    agent.start()
    tk.activities = ".*mygame.*[Mine];.*java.*[Minecraft]"
    play_settings(bus, ".*/sober[Roblox]", ".*java.*;.*/sober")
    agent.tick()
    agent.tick()
    assert tk.activity_writes == [(USER, ".*mygame.*[Mine];.*/sober[Roblox]")]
    play_settings(bus, ".*java.*[Minecraft];.*/sober[Roblox]", ".*java.*;.*/sober", rev=2)
    agent.tick()
    assert tk.activity_writes[-1] == (USER, ".*mygame.*[Mine];.*java.*[Minecraft];.*/sober[Roblox]")


def test_play_activities_already_right_are_not_written(env):
    agent, bus, tk, _ = env
    agent.start()
    tk.activities = ".*/sober[Roblox]"
    play_settings(bus, ".*/sober[Roblox]", ".*/sober")
    agent.tick()
    assert tk.activity_writes == []


def test_play_activities_untouched_without_known(env):
    agent, bus, tk, _ = env
    agent.start()
    tk.activities = ".*java.*[Minecraft]"
    bus.publish(topics.settings(KID), Settings(time_up_action="lock").to_json(), retain=True)  # old add-on
    agent.tick()
    assert tk.activity_writes == [] and tk.activities_calls == 0


def test_play_activities_write_retried_after_a_failure(env):
    agent, bus, tk, _ = env
    agent.start()
    tk.fail_activity_writes = 1
    play_settings(bus, ".*/sober[Roblox]", ".*/sober")
    agent.tick()
    assert tk.activity_writes == []
    agent.tick()
    assert tk.activity_writes == [(USER, ".*/sober[Roblox]")]


def test_lockout_type_applied_on_settings_change(env):
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 5400)
    bus.publish(topics.settings(KID), Settings(time_up_action="lock").to_json(), retain=True)
    agent.tick()
    agent.tick()
    assert tk.lockouts == [(USER, "lock")]
    bus.publish(topics.settings(KID), Settings(time_up_action="shutdown").to_json(), retain=True)
    agent.tick()
    assert tk.lockouts == [(USER, "lock"), (USER, "shutdown")]


def test_malformed_remaining_and_settings_ignored(env):
    agent, bus, tk, _ = env
    agent.start()
    bus.publish(topics.remaining(KID), "garbage", retain=True)
    bus.publish(topics.settings(KID), '{"time_up_action": "explode"}', retain=True)
    agent.tick()
    assert tk.writes == [] and tk.lockouts == []


def test_restart_continues_counting_without_loss_or_double(env, tmp_path):
    agent, bus, tk, clock = env
    agent.start()
    send_remaining(bus, 5400)
    agent.tick()
    tk.run(100)
    agent.tick()
    before = usage(bus).total_s
    tk.run(50)  # used while the agent is down
    agent2 = new_agent(agent, bus, tk, clock, tmp_path)
    agent2.start()
    agent2.tick()
    assert usage(bus).total_s == before + 50 == tk.consumed


def test_lost_state_file_restored_from_retained_usage(env, tmp_path):
    agent, bus, tk, clock = env
    agent.start()
    agent.tick()
    tk.run(300)
    agent.tick()
    (tmp_path / f"{USER}.json").unlink()
    agent2 = new_agent(agent, bus, tk, clock, tmp_path)
    agent2.start()
    agent2.tick()
    tk.run(45)
    agent2.tick()
    assert usage(bus).total_s == 345


def test_timekpra_failure_does_not_stop_other_kids(env):
    agent, bus, tk, _ = env

    def boom(user):
        raise RuntimeError("timekpra down")

    tk.time_left_s = boom
    agent.start()
    agent.tick()  # logged, not raised


def test_lagging_remaining_overshoot_is_bounded(env):
    agent, bus, tk, _ = env
    budget, interval = 600, 45
    agent.start()
    reported: list[int] = []
    for i in range(30):
        tk.run(interval)
        agent.tick()
        reported.append(usage(bus).total_s)
        if i >= 1:  # tk-budget's answer always reflects the previous cycle
            send_remaining(bus, max(0, budget - reported[i - 1]))
    assert tk.consumed - budget <= 2 * interval


def test_redelivered_retained_remaining_after_reconnect_grants_nothing(env):
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 600)
    agent.tick()
    bus.drop()
    for _ in range(20):
        tk.run(45)
        agent.tick()
    bus.reconnect()  # broker re-sends the old retained remaining (600)
    for _ in range(5):
        agent.tick()
        tk.run(45)
    assert tk.consumed == 600


def test_restart_without_broker_keeps_enforcing_last_remaining(env, tmp_path):
    agent, bus, tk, clock = env
    agent.start()
    send_remaining(bus, 600)
    agent.tick()
    tk.run(300)
    agent.tick()
    # next day, PC boots without broker; timekpr has reset time left to its own 24 h
    clock.set(datetime(2026, 11, 17, 10, 0))
    tk.left = 86400
    agent2 = new_agent(agent, InMemoryBus(), tk, clock, tmp_path)
    agent2.tick()
    assert tk.writes[-1] == (USER, 300)


def test_lockout_type_not_set_for_unlimited_or_unknown(env):
    agent, bus, tk, _ = env
    agent.start()
    bus.publish(topics.settings(KID), Settings(time_up_action="lock").to_json(), retain=True)
    agent.tick()
    send_remaining(bus, 0, limited=False)
    agent.tick()
    assert tk.lockouts == []
    send_remaining(bus, 600)
    agent.tick()
    assert tk.lockouts == [(USER, "lock")]


def test_logged_out_user_reported_but_not_written(env):
    agent, bus, tk, _ = env
    tk.logged_out.add(USER)
    agent.start()
    send_remaining(bus, 600)
    agent.tick()
    agent.tick()
    assert tk.writes == []
    assert usage(bus) == Usage(week=WEEK, total_s=0, day="2026-11-16", total_day_s=0)


def test_logged_out_keeps_counters_and_enforces_after_login(env):
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 600)
    agent.tick()
    tk.run(100)
    agent.tick()
    tk.logged_out.add(USER)
    for _ in range(3):
        agent.tick()
    assert usage(bus).total_s == 100
    tk.logged_out.discard(USER)
    tk.left = 86400  # timekpr's own value at login
    agent.tick()
    assert tk.writes[-1] == (USER, 500)
    assert usage(bus).total_s == 100


def test_release_waits_for_login(env):
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 0)
    agent.tick()
    tk.logged_out.add(USER)
    send_remaining(bus, 0, limited=False)
    agent.tick()
    assert tk.writes == [(USER, 0)]
    tk.logged_out.discard(USER)
    agent.tick()
    assert tk.writes == [(USER, 0), (USER, 86400)]


# --- sessions ---------------------------------------------------------------------------

def test_sessions_published_retained_once_and_on_change(senv):
    agent, bus, tk, clock, fs = senv
    fs.by_user[USER] = [sess("5", locked=True)]
    agent.tick()
    agent.tick()
    assert json.loads(bus.retained[topics.sessions(HOST, KID)]) == {
        "count": 1, "locked": 1, "state": "locked", "kind": "wayland", "connect": "", "playing": "",
        "window": "", "window_app": "", "packages": ""}
    assert [r for t, _, r in bus.published if t == topics.sessions(HOST, KID)] == [True]
    assert published_sessions(bus) == [(1, 1)]
    fs.by_user[USER] = [sess("5", locked=True), sess("8")]
    agent.tick()
    assert published_sessions(bus) == [(1, 1), (2, 1)]


def test_sessions_published_first_tick_even_if_retained_exists(senv):
    agent, bus, tk, clock, fs = senv
    bus.publish(topics.sessions(HOST, KID), Sessions(0, 0).to_json(), retain=True)
    agent.tick()
    assert published_sessions(bus) == [(0, 0), (0, 0)]


def test_sessions_published_for_logged_out_user(senv):
    agent, bus, tk, clock, fs = senv
    tk.logged_out.add(USER)
    agent.tick()
    agent.tick()
    assert published_sessions(bus) == [(0, 0)]


def test_sessions_error_warns_once_and_publishes_nothing(senv, caplog):
    agent, bus, tk, clock, fs = senv
    fs.error = LoginctlError("boom")
    with caplog.at_level("WARNING"):
        agent.tick()
        agent.tick()
    assert published_sessions(bus) == []
    assert len([r for r in caplog.records if "loginctl" in r.getMessage()]) == 1
    fs.error = None
    agent.tick()
    assert len(published_sessions(bus)) == 1
    fs.error = LoginctlError("again")
    with caplog.at_level("WARNING"):
        agent.tick()
    assert len([r for r in caplog.records if "loginctl" in r.getMessage()]) == 2


def action(bus, op, ts, kid=KID, retain=False):
    bus.publish(topics.action(kid), Action(op=op, ts=ts).to_json(), retain=retain)


def test_end_inactive_terminates_only_inactive(senv):
    agent, bus, tk, clock, fs = senv
    fs.by_user[USER] = [sess("1", locked=True), sess("2"), sess("3", state="online")]
    agent.tick()
    action(bus, "end_inactive", clock.now().isoformat())
    assert fs.ended_sessions == ["1", "3"]
    assert fs.ended_users == []


def test_logout_terminates_user(senv):
    agent, bus, tk, clock, fs = senv
    agent.tick()
    action(bus, "logout", clock.now().isoformat())
    assert fs.ended_users == [USER]


def test_old_action_ignored(senv):
    agent, bus, tk, clock, fs = senv
    agent.tick()
    action(bus, "logout", (clock.now() - timedelta(minutes=3)).isoformat())
    action(bus, "logout", (clock.now() + timedelta(minutes=3)).isoformat())
    assert fs.ended_users == []


def test_action_for_unknown_user_ignored_and_not_parked(senv):
    agent, bus, tk, clock, fs = senv
    agent.tick()
    action(bus, "logout", clock.now().isoformat(), kid="kid-b")
    tk.user_list = [USER, "kid-b"]
    agent.tick()
    assert fs.ended_users == []


def test_malformed_action_ignored(senv):
    agent, bus, tk, clock, fs = senv
    agent.tick()
    bus.publish(topics.action(KID), "garbage")
    bus.publish(topics.action(KID), Action(op="logout", ts="yesterday").to_json())
    assert fs.ended_users == []


def test_retained_action_handled_per_message_and_agent_never_publishes_action(senv):
    agent, bus, tk, clock, fs = senv
    agent.tick()
    action(bus, "logout", clock.now().isoformat(), retain=True)
    assert fs.ended_users == [USER]
    agent.tick()
    assert fs.ended_users == [USER]
    assert [t for t, _, _ in bus.published if t == topics.action(KID)] == [topics.action(KID)]  # the test's own


def test_sessions_count_leaves_out_closing(senv):
    agent, bus, tk, clock, fs = senv
    fs.by_user[USER] = [sess("1"), sess("2", state="closing", locked=True)]
    agent.tick()
    assert published_sessions(bus) == [(1, 0)]
    action(bus, "end_inactive", clock.now().isoformat())
    assert fs.ended_sessions == ["2"]  # closing sessions are still ended


def test_retained_action_from_before_start_ignored(env):
    agent, bus, tk, clock = env
    action(bus, "logout", clock.now().isoformat(), retain=True)
    fs = FakeSessions()
    agent = Agent(agent.cfg, bus, tk, agent._meter_factory, clock, fs)
    agent.start()
    agent.tick()
    bus.drop()
    bus.reconnect()
    agent.tick()
    assert fs.ended_users == []


def test_reconnect_republishes_online_and_sessions(senv):
    agent, bus, tk, clock, fs = senv
    fs.by_user[USER] = [sess("1")]
    agent.tick()
    agent.tick()
    assert published_sessions(bus) == [(1, 0)]
    bus.publish(topics.status(HOST), "offline", retain=True)  # the broker fired the last will
    bus.drop()
    bus.reconnect()
    assert bus.retained[topics.status(HOST)] == "online"
    agent.tick()
    assert published_sessions(bus) == [(1, 0), (1, 0)]


def test_action_triggers_republish_next_tick(senv):
    agent, bus, tk, clock, fs = senv
    fs.by_user[USER] = [sess("1", locked=True)]
    agent.tick()
    action(bus, "end_inactive", clock.now().isoformat())
    agent.tick()
    assert published_sessions(bus) == [(1, 1), (1, 1)]


# --- play time --------------------------------------------------------------------------

def send_play(bus, play_s, play_limited=True, total_s=0, limited=False, week=WEEK):
    bus.publish(topics.remaining(KID), Remaining(week=week, total_s=total_s, limited=limited, play_s=play_s,
                                                 play_limited=play_limited).to_json(), retain=True)


def play_warnings(caplog):
    return [r for r in caplog.records if "PlayTime seems off" in r.getMessage()]


def test_play_usage_reported_only_while_playing(env):
    agent, bus, tk, _ = env
    tk.play_left = 3600  # below the total time left, so the total cap does not move play left
    agent.start()
    agent.tick()
    tk.run(100, playing=True)
    agent.tick()
    tk.run(50, playing=False)
    agent.tick()
    assert usage(bus) == Usage(week=WEEK, total_s=150, day="2026-11-16", total_day_s=150,
                               play_s=100, play_day_s=100)


def test_play_off_in_timekpr_measures_no_play(env):
    agent, bus, tk, _ = env
    tk.play_enabled = False
    agent.start()
    for _ in range(3):
        agent.tick()
        tk.run(45)
    agent.tick()
    assert usage(bus).play_s == 0 and usage(bus).play_day_s == 0
    assert usage(bus).total_s == 135


def test_play_limit_enforced_from_receipt(env):
    agent, bus, tk, _ = env
    agent.start()
    send_play(bus, 1800)
    agent.tick()
    assert tk.play_writes == [(USER, 1800)]
    tk.run(600)
    agent.tick()
    assert tk.play_writes == [(USER, 1800)]  # timekpr counts down itself
    tk.play_left = 17000  # timekpr hands out its own value again (e.g. a PlayTime reset)
    agent.tick()
    assert len(tk.play_writes) == 2 and abs(tk.play_writes[-1][1] - 1200) < 60
    assert usage(bus).play_s == 600
    assert tk.writes == []  # total unlimited from the start: never written


def test_play_snapshot_after_playing_writes_rest(env):
    agent, bus, tk, _ = env
    agent.start()
    agent.tick()
    tk.run(600)
    agent.tick()
    send_play(bus, 1200)  # tk-budget already subtracted the 600 s
    agent.tick()
    assert tk.play_writes == [(USER, 1200)]


def test_play_unlimited_from_start_never_writes(env):
    agent, bus, tk, _ = env
    agent.start()
    send_play(bus, 0, play_limited=False)
    for _ in range(3):
        agent.tick()
        tk.run(45)
    agent.tick()
    assert tk.play_writes == [] and tk.writes == []


def test_play_release_once_even_after_restart(env, tmp_path):
    agent, bus, tk, clock = env
    agent.start()
    send_play(bus, 0)
    agent.tick()
    assert tk.play_writes == [(USER, 0)]
    send_play(bus, 0, play_limited=False)
    agent.tick()
    agent.tick()
    assert tk.play_writes == [(USER, 0), (USER, 86400)]
    agent2 = new_agent(agent, bus, tk, clock, tmp_path)
    agent2.start()
    agent2.tick()
    assert tk.play_writes == [(USER, 0), (USER, 86400)]
    assert tk.writes == []


def test_play_release_ignores_unenforceable_guard(env):
    agent, bus, tk, _ = env
    tk.play_enabled = False
    agent.start()
    send_play(bus, 600)
    agent.tick()
    send_play(bus, 0, play_limited=False)
    agent.tick()
    agent.tick()
    assert tk.play_writes == [(USER, 600), (USER, 86400)]


def test_play_off_in_timekpr_one_write_and_one_warning_per_episode(env, caplog):
    agent, bus, tk, _ = env
    tk.play_enabled = False
    agent.start()
    send_play(bus, 1800)
    with caplog.at_level("WARNING"):
        for _ in range(5):
            agent.tick()
            tk.run(45)
    assert tk.play_writes == [(USER, 1800)]
    assert len(play_warnings(caplog)) == 1
    send_play(bus, 1500)  # a new play value alone does not clear the guard
    with caplog.at_level("WARNING"):
        for _ in range(3):
            agent.tick()
    assert tk.play_writes == [(USER, 1800)]
    assert len(play_warnings(caplog)) == 1


def test_play_off_guard_holds_while_total_caps_play(env, caplog):
    """tk-budget caps play by total, so play_s changes with every usage report. PlayTime off in timekpr."""
    agent, bus, tk, clock = env
    tk.play_enabled = False
    agent.start()
    total = 3600
    with caplog.at_level("WARNING"):
        for _ in range(6):
            send_play(bus, total, total_s=total, limited=True)
            agent.tick()
            tk.run(45, playing=False)
            total -= 45
        assert len(tk.play_writes) == 1
        assert len(play_warnings(caplog)) == 1
        start = clock.now()
        while clock.now() - start < timedelta(minutes=15):
            send_play(bus, total, total_s=total, limited=True)
            agent.tick()
            tk.run(45, playing=False)
            total -= 45
        send_play(bus, total, total_s=total, limited=True)
        agent.tick()
    assert len(tk.play_writes) == 2  # one retry after 15 minutes
    assert len(play_warnings(caplog)) == 1  # one warning per episode


def test_play_off_guard_cleared_by_play_limited_change(env):
    agent, bus, tk, _ = env
    tk.play_enabled = False
    agent.start()
    send_play(bus, 1800)
    agent.tick()
    tk.run(45, playing=False)
    agent.tick()
    assert tk.play_writes == [(USER, 1800)]
    send_play(bus, 0, play_limited=False)
    agent.tick()  # release
    tk.run(45, playing=False)
    send_play(bus, 1800)
    agent.tick()
    assert tk.play_writes == [(USER, 1800), (USER, 86400), (USER, 1800)]


def test_play_unenforceable_retried_next_day(env, caplog):
    agent, bus, tk, clock = env
    tk.play_enabled = False
    agent.start()
    send_play(bus, 1800, week="2026-W47")
    with caplog.at_level("WARNING"):
        agent.tick()
        clock.set(clock.now() + timedelta(seconds=45))
        agent.tick()
        clock.set(datetime(2026, 11, 17, 10, 0))
        agent.tick()
        clock.set(clock.now() + timedelta(seconds=45))
        agent.tick()
    assert tk.play_writes == [(USER, 1800), (USER, 1800)]
    assert len(play_warnings(caplog)) == 2


def test_play_capped_by_total_is_not_unenforceable(env, caplog):
    agent, bus, tk, _ = env
    agent.start()
    send_play(bus, 1800, total_s=600, limited=True)
    with caplog.at_level("WARNING"):
        for _ in range(4):
            agent.tick()
            tk.run(45)
    assert tk.writes == [(USER, 600)]
    assert tk.play_writes == [(USER, 1800)]  # timekpr shows min(play, total): no rewrite each tick
    assert play_warnings(caplog) == []


def test_play_change_keeps_total_receipt(env):
    agent, bus, tk, _ = env
    agent.start()
    send_play(bus, 1800, total_s=5400, limited=True)
    agent.tick()
    tk.run(600)
    agent.tick()
    send_play(bus, 3000, total_s=5400, limited=True)  # only the play part changed
    agent.tick()
    assert tk.writes == [(USER, 5400)]  # a reset total receipt would write 5400 again
    assert tk.play_writes[-1] == (USER, 3000)


def test_total_change_keeps_play_receipt(env):
    agent, bus, tk, _ = env
    agent.start()
    send_play(bus, 1800, total_s=5400, limited=True)
    agent.tick()
    tk.run(600)
    agent.tick()
    send_play(bus, 1800, total_s=3000, limited=True)  # only the total part changed
    agent.tick()
    assert tk.writes[-1] == (USER, 3000)
    assert tk.play_writes == [(USER, 1800)]  # play still 1200 left, a reset would write 1800


def test_play_redelivery_keeps_play_receipt(env):
    agent, bus, tk, _ = env
    agent.start()
    send_play(bus, 1800)
    agent.tick()
    tk.run(600)
    agent.tick()
    send_play(bus, 1800)  # retained value re-delivered
    tk.play_left = 17000
    agent.tick()
    assert abs(tk.play_writes[-1][1] - 1200) < 60


def test_total_only_snapshot_keeps_play_untouched(env):
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 600)
    for _ in range(3):
        agent.tick()
        tk.run(45)
    send_remaining(bus, 0, limited=False)
    agent.tick()
    assert tk.play_writes == []


def test_play_survives_unlimited_total(env):
    agent, bus, tk, _ = env
    agent.start()
    send_play(bus, 900, total_s=0, limited=False)
    agent.tick()
    assert tk.play_writes == [(USER, 900)] and tk.writes == []


def test_old_snapshot_file_without_play_keys_loads(env, tmp_path):
    agent, bus, tk, clock = env
    (tmp_path / f"{USER}.remaining.json").write_text(json.dumps(
        {"week": WEEK, "total_s": 600, "receipt_week": WEEK, "receipt_usage_s": 0, "limited": True,
         "released": True}))
    agent.tick()
    assert tk.writes == [(USER, 600)]
    assert tk.play_writes == []


def test_play_meter_uses_own_state_file(env, tmp_path):
    agent, bus, tk, _ = env
    agent.start()
    agent.tick()
    tk.run(100)
    agent.tick()
    assert (tmp_path / f"{USER}.play.json").exists()
    assert json.loads((tmp_path / f"{USER}.play.json").read_text())["week_total_s"] == 100


def test_play_not_written_while_logged_out(env):
    agent, bus, tk, _ = env
    tk.logged_out.add(USER)
    agent.start()
    send_play(bus, 600)
    agent.tick()
    assert tk.play_writes == []
    tk.logged_out.discard(USER)
    agent.tick()
    assert tk.play_writes == [(USER, 600)]


def test_play_capped_by_total_not_counted_without_activity(env):
    agent, bus, tk, _ = env
    agent.start()  # play allowance 86400 >= total left: play left falls with every active second
    agent.tick()
    for _ in range(3):
        tk.run(100, playing=False)
        agent.tick()
    assert tk.play_left_s(USER) < 86400 - 200  # play left did fall (total cap)
    assert usage(bus).play_s == 0 and usage(bus).play_day_s == 0
    assert usage(bus).total_s == 300


def test_play_capped_by_total_counted_while_activity_runs(env):
    agent, bus, tk, _ = env
    agent.start()
    agent.tick()
    tk.run(100, playing=False)
    agent.tick()
    tk.run(100, playing=True)
    agent.tick()
    assert usage(bus).play_s == 100 and usage(bus).total_s == 200


def test_play_read_is_one_realtime_call_per_tick(env):
    agent, bus, tk, _ = env
    agent.start()
    for _ in range(3):
        agent.tick()
        tk.run(45)
    assert tk.rt_calls == 3


def test_total_cut_while_playing_not_counted_as_play(env):
    """A new total limit lowers timekpr's play left at once (total cap); only real time is play."""
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 0, limited=False)  # no limits: play is released once, then left alone
    agent.tick()
    tk.run(100, playing=True)
    agent.tick()
    send_remaining(bus, 60)  # e.g. a 5 min daily limit switched on while a game runs
    agent.tick()
    assert tk.left == 60
    tk.run(30, playing=True)
    agent.tick()
    assert usage(bus).play_s == 130 and usage(bus).play_day_s == 130


def test_playtime_switched_off_while_playing_not_counted(env):
    """PlayTime off in timekpr reads play left 0: that drop is no play."""
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 0, limited=False)
    agent.tick()
    tk.run(100, playing=True)
    agent.tick()
    tk.play_enabled = False
    tk.run(50, playing=True)
    agent.tick()
    assert usage(bus).play_s <= 150


# --- presence ---------------------------------------------------------------------------

def x11_loginctl(fixture="show-session-x11-locked.txt"):
    text = (Path(__file__).parent / "fixtures" / fixture).read_text()
    return Loginctl(lambda argv: "7\n" if argv[0] == "show-user" else text)


def test_x11_locked_session_reported_with_vnc_url(env):
    agent, bus, tk, clock = env
    cfg = dataclasses.replace(agent.cfg, remote_host="pc1")
    agent = Agent(cfg, bus, tk, agent._meter_factory, clock, x11_loginctl())
    agent.start()
    agent.tick()
    assert Sessions.from_json(bus.retained[topics.sessions(HOST, KID)]) == Sessions(
        count=1, locked=1, state="locked", kind="x11", connect="vnc://pc1:5901")


@pytest.mark.parametrize("found,state,kind,connect", [
    ([], "none", "none", ""),
    ([Session("1", "user", "wayland", "active", False, False)], "active", "wayland", "rdp://kid-a@pc1:3389"),
    ([Session("1", "user", "wayland", "online", False, False)], "away", "wayland", "rdp://kid-a@pc1:3389"),
    ([Session("1", "user", "tty", "active", False, True)], "active", "tty", ""),
    ([Session("1", "user", "unspecified", "online", False, True)], "away", "tty", ""),
    ([Session("1", "user", "wayland", "closing", False, False)], "none", "none", ""),
])
def test_presence_fields(env, found, state, kind, connect):
    agent, bus, tk, clock = env
    fs = FakeSessions()
    fs.by_user[USER] = found
    agent = Agent(dataclasses.replace(agent.cfg, remote_host="pc1"), bus, tk, agent._meter_factory, clock, fs)
    agent.start()
    agent.tick()
    r = Sessions.from_json(bus.retained[topics.sessions(HOST, KID)])
    assert (r.state, r.kind, r.connect) == (state, kind, connect)


def test_sessions_report_uses_rustdesk_link(env):
    agent, bus, tk, clock = env
    fs = FakeSessions()
    fs.by_user[USER] = [Session("1", "user", "wayland", "active", False, False)]
    up = [True]
    agent = Agent(dataclasses.replace(agent.cfg, remote_host="pc1"), bus, tk, agent._meter_factory, clock, fs,
                  rustdesk=lambda: up[0])
    agent.start()
    agent.tick()
    assert Sessions.from_json(bus.retained[topics.sessions(HOST, KID)]).connect == "rustdesk://connect/pc1:21118"
    up[0] = False
    agent.tick()
    assert Sessions.from_json(bus.retained[topics.sessions(HOST, KID)]).connect == "rdp://kid-a@pc1:3389"


def test_presence_change_alone_republishes(senv):
    agent, bus, tk, clock, fs = senv
    fs.by_user[USER] = [sess("1")]
    agent.tick()
    fs.by_user[USER] = [sess("1", state="online")]
    agent.tick()
    states = [Sessions.from_json(p).state for t, p, _ in bus.published if t == topics.sessions(HOST, KID)]
    assert states == ["active", "away"]


# --- immediate apply and acks --------------------------------------------------------------

def send_rev(bus, total_s, rev, kid=KID):
    bus.publish(topics.remaining(kid), Remaining(week=WEEK, total_s=total_s, limited=True, rev=rev).to_json(),
                retain=True)


def acks(bus, kid=KID):
    return [(Applied.from_json(p).rev, r) for t, p, r in bus.published if t == topics.applied(HOST, kid)]


def test_new_remaining_wakes_and_is_acked_once(env):
    agent, bus, tk, _ = env
    agent.start()
    agent.tick()
    assert not agent.wake.is_set()
    send_rev(bus, 600, rev=3)
    assert agent.wake.is_set()
    assert acks(bus) == []  # acked after the tick that applied it, not on receipt
    agent.tick()
    agent.tick()
    assert tk.writes == [(USER, 600)]
    assert acks(bus) == [(3, True)]


def test_redelivered_remaining_does_not_wake(env):
    agent, bus, tk, _ = env
    agent.start()
    send_rev(bus, 600, rev=3)
    agent.tick()
    agent.wake.clear()
    bus.drop()
    bus.reconnect()  # retained remaining re-delivered unchanged
    assert not agent.wake.is_set()


def test_same_values_new_rev_wakes_acks_and_keeps_receipt(env):
    agent, bus, tk, _ = env
    agent.start()
    send_rev(bus, 600, rev=3)
    agent.tick()
    tk.run(300)
    agent.tick()
    agent.wake.clear()
    send_rev(bus, 600, rev=4)  # the parent set the same value again
    assert agent.wake.is_set()
    agent.tick()
    assert tk.writes == [(USER, 600)]  # receipt point unchanged: 300 s left, nothing written
    assert acks(bus) == [(3, True), (4, True)]


def test_logged_out_user_not_acked(env):
    agent, bus, tk, _ = env
    tk.logged_out.add(USER)
    agent.start()
    send_rev(bus, 600, rev=3)
    agent.tick()
    assert acks(bus) == []
    tk.logged_out.discard(USER)
    agent.tick()
    assert acks(bus) == [(3, True)]


def test_settings_only_change_wakes_and_is_acked(env):
    agent, bus, tk, _ = env
    agent.start()
    send_rev(bus, 600, rev=3)
    agent.tick()
    agent.wake.clear()
    bus.publish(topics.settings(KID), Settings(time_up_action="lock", rev=4).to_json(), retain=True)
    assert agent.wake.is_set()
    agent.tick()
    assert acks(bus) == [(3, True), (4, True)]


def test_settings_same_action_new_rev_wakes(env):
    agent, bus, tk, _ = env
    agent.start()
    send_rev(bus, 600, rev=1)
    bus.publish(topics.settings(KID), Settings(time_up_action="lock", rev=1).to_json(), retain=True)
    agent.tick()
    agent.wake.clear()
    bus.publish(topics.settings(KID), Settings(time_up_action="lock", rev=2).to_json(), retain=True)
    assert agent.wake.is_set()
    agent.tick()
    assert acks(bus) == [(1, True), (2, True)]


def test_rev_zero_acked_once_snapshot_exists(env):
    agent, bus, tk, _ = env
    agent.start()
    send_remaining(bus, 600)
    agent.tick()
    assert acks(bus) == [(0, True)]
    agent.tick()
    assert acks(bus) == [(0, True)]  # unchanged rev: no repeat


def test_no_ack_before_any_snapshot(env):
    agent, bus, tk, _ = env
    agent.start()
    agent.tick()
    assert acks(bus) == []


def test_lower_rev_after_higher_is_acked(env):
    agent, bus, tk, _ = env
    agent.start()
    send_rev(bus, 600, rev=5)
    agent.tick()
    send_rev(bus, 600, rev=1)  # budget DB was reset
    agent.tick()
    assert acks(bus) == [(5, True), (1, True)]


def test_failed_tick_not_acked(env):
    agent, bus, tk, _ = env
    agent.start()
    send_rev(bus, 600, rev=3)

    def boom(user, seconds):
        raise RuntimeError("timekpra down")

    tk.set_time_left_s = boom
    agent.tick()
    assert acks(bus) == []


def test_remaining_rev_persisted_and_reacked_after_restart(env, tmp_path):
    agent, bus, tk, clock = env
    agent.start()
    send_rev(bus, 600, rev=3)
    agent.tick()
    agent2 = new_agent(agent, InMemoryBus(), tk, clock, tmp_path)  # no broker: rev from the snapshot file
    agent2.start()
    agent2.tick()
    assert acks(agent2._bus) == [(3, True)]


def test_old_snapshot_without_rev_loads_as_zero(env, tmp_path):
    agent, bus, tk, clock = env
    (tmp_path / f"{USER}.remaining.json").write_text(json.dumps(
        {"week": WEEK, "total_s": 600, "receipt_week": WEEK, "receipt_usage_s": 0}))
    agent.start()
    agent.tick()
    assert tk.writes == [(USER, 600)]
    assert acks(bus) == [(0, True)]


def test_reconnect_reacks(env):
    agent, bus, tk, _ = env
    agent.start()
    send_rev(bus, 600, rev=3)
    agent.tick()
    bus.drop()
    bus.reconnect()
    agent.tick()
    assert acks(bus) == [(3, True), (3, True)]


def test_usage_driven_remaining_does_not_wake(env):
    """tk-budget republishes remaining after every usage report with the same rev: waking on that
    would tick again at once, publish usage again, and loop as fast as the broker answers."""
    agent, bus, tk, _ = env
    agent.start()
    send_rev(bus, 600, rev=3)
    agent.tick()
    agent.wake.clear()
    tk.run(45)
    agent.tick()
    send_rev(bus, 555, rev=3)  # tk-budget's answer to the usage report
    assert not agent.wake.is_set()
    agent.tick()
    assert acks(bus) == [(3, True)]


# --- what is played -------------------------------------------------------------------------

class FakeProcs:
    def __init__(self, procs=None) -> None:
        self.procs = procs or []
        self.calls = 0
        self.error: Exception | None = None

    def processes(self, user: str) -> list[tuple[str, str]]:
        self.calls += 1
        if self.error:
            raise self.error
        return list(self.procs)


@pytest.fixture
def penv(env):
    agent, bus, tk, clock = env
    fs, fp = FakeSessions(), FakeProcs()
    fs.by_user[USER] = [sess("1")]
    agent = Agent(agent.cfg, bus, tk, agent._meter_factory, clock, fs, fp)
    agent.start()
    return agent, bus, tk, fp


def last_playing(bus):
    return Sessions.from_json(bus.retained[topics.sessions(HOST, KID)]).playing


def test_playing_reported_while_an_activity_runs(penv, caplog):
    agent, bus, tk, fp = penv
    tk.activities = ".*java.*;.*Factorio.*[Factorio]"
    fp.procs = [("/usr/lib/jvm/bin/java", "java -jar mc.jar"), ("/usr/bin/bash", "bash")]
    agent.tick()
    assert last_playing(bus) == "" and fp.calls == 0  # timekpr counts no activity: no scan
    tk.run(60, playing=True)
    agent.tick()
    assert last_playing(bus) == "java"
    fp.procs.append(("/opt/Factorio/bin/factorio", "factorio"))
    tk.run(60, playing=True)
    agent.tick()
    assert last_playing(bus) == "Factorio, java"
    tk.run(60, playing=False)
    agent.tick()
    assert last_playing(bus) == ""


def test_playing_scan_failure_reports_nothing_and_warns_once(penv, caplog):
    agent, bus, tk, fp = penv
    tk.activities = ".*java.*"
    fp.error = PermissionError("no /proc")
    for _ in range(3):
        tk.run(60, playing=True)
        agent.tick()
    assert last_playing(bus) == ""
    assert len([r for r in caplog.records if "PlayTime activities" in r.getMessage()]) == 1


def test_playing_without_scanner_reports_nothing(senv):
    agent, bus, tk, clock, fs = senv
    fs.by_user[USER] = [sess("1")]
    tk.activities = ".*java.*"
    tk.run(60, playing=True)
    agent.tick()
    assert last_playing(bus) == "" and tk.activities_calls == 0


# --- played without play time ---------------------------------------------------------------------

class FakeDetector:
    def __init__(self) -> None:
        self.items: list[tuple[str, str]] = []
        self.observed: list[float] = []
        self.resets = 0
        self.error: Exception | None = None

    def observe(self, user: str, now: float) -> list[tuple[str, str]]:
        self.observed.append(now)
        if self.error:
            raise self.error
        return list(self.items)

    def reset(self, user: str) -> None:
        self.resets += 1


@pytest.fixture
def uenv(env):
    agent, bus, tk, clock = env
    fs, fd = FakeSessions(), FakeDetector()
    fs.by_user[USER] = [sess("1")]
    agent = Agent(agent.cfg, bus, tk, agent._meter_factory, clock, fs, FakeProcs(), detector=fd)
    agent.start()
    return agent, bus, tk, fs, fd


def unmatched(bus):
    from tk_protocol.payloads import Unmatched, decode_programs
    return [(decode_programs(Unmatched.from_json(p).programs), r) for t, p, r in bus.published
            if t == topics.unmatched(HOST, KID)]


GAME = ("/opt/g/game", "game")


def test_unmatched_published_while_no_activity(uenv):
    agent, bus, tk, fs, fd = uenv
    fd.items = [GAME]
    tk.run(60, playing=False)
    agent.tick()
    assert unmatched(bus) == [([GAME], False)]


def test_unmatched_repeated_every_tick(uenv):
    agent, bus, tk, fs, fd = uenv
    fd.items = [GAME]
    for _ in range(2):
        tk.run(60, playing=False)
        agent.tick()
    assert unmatched(bus) == [([GAME], False)] * 2


def test_unmatched_empty_once(uenv):
    agent, bus, tk, fs, fd = uenv
    fd.items = [GAME]
    tk.run(60, playing=False)
    agent.tick()
    fd.items = []
    for _ in range(2):
        tk.run(60, playing=False)
        agent.tick()
    assert unmatched(bus) == [([GAME], False), ([], False)]


def test_unmatched_not_while_playing(uenv):
    agent, bus, tk, fs, fd = uenv
    fd.items = [GAME]
    tk.run(60, playing=True)
    agent.tick()
    assert unmatched(bus) == [] and fd.observed == [] and fd.resets >= 1


def test_unmatched_not_when_locked(uenv):
    agent, bus, tk, fs, fd = uenv
    fs.by_user[USER] = [sess("1", locked=True)]
    fd.items = [GAME]
    tk.run(60, playing=False)
    agent.tick()
    assert unmatched(bus) == [] and fd.observed == [] and fd.resets >= 1


def test_detector_error_logged_once(uenv, caplog):
    agent, bus, tk, fs, fd = uenv
    fd.error = PermissionError("no /proc")
    for _ in range(2):
        tk.run(60, playing=False)
        agent.tick()
    assert unmatched(bus) == []
    assert len([r for r in caplog.records if "game-like" in r.getMessage()]) == 1


# --- screenshots ---------------------------------------------------------------------------------

class FakeCapturer:
    def __init__(self, result=(True, "", "aGk=")):
        self.result = result
        self.captured = []
        self.notified = []

    def capture(self, kid, session):
        self.captured.append((kid, session))
        return self.result

    def notify(self, kid, session, text):
        self.notified.append((kid, session.id, text))

    window = ("Krunker.io – Mozilla Firefox", "firefox")
    windows_read = 0

    messages = None

    def message(self, kid, session, title, text):
        if self.messages is None:
            self.messages = []
        self.messages.append((kid, session.id, title, text))

    def active_window(self, kid, session):
        self.windows_read += 1
        return self.window


@pytest.fixture
def shot_env(env):
    from tk_protocol.payloads import ScreenshotResult  # noqa: F401  (import check)
    agent, bus, tk, clock = env
    fs = FakeSessions()
    fs.by_user[USER] = [sess("2")]
    cap = FakeCapturer()
    jobs = []
    agent = Agent(agent.cfg, bus, tk, agent._meter_factory, clock, fs, capturer=cap, spawn=jobs.append)
    agent.start()
    agent.tick()
    return agent, bus, clock, cap, jobs


def take(bus, ts, notify="", kid=KID, host=HOST):
    from tk_protocol.payloads import Screenshot
    bus.publish(topics.screenshot_take(host, kid), Screenshot(ts=ts, notify=notify).to_json(), retain=False)


def results(bus):
    from tk_protocol.payloads import ScreenshotResult
    return [(ScreenshotResult.from_json(p), r) for t, p, r in bus.published if t == topics.screenshot(HOST, KID)]


def test_screenshot_request_answered_not_retained(shot_env):
    agent, bus, clock, cap, jobs = shot_env
    ts = clock.now().isoformat()
    take(bus, ts, notify="A parent took a screenshot of your screen.")
    assert results(bus) == []  # runs on a worker
    jobs.pop()()
    [(res, retained)] = results(bus)
    assert (res.ts, res.ok, res.reason, res.image, retained) == (ts, True, "", "aGk=", False)
    assert cap.captured[0][1].id == "2"
    assert cap.notified == [(KID, "2", "A parent took a screenshot of your screen.")]


def test_screenshot_without_notify_text_or_failed_does_not_notify(shot_env):
    agent, bus, clock, cap, jobs = shot_env
    take(bus, clock.now().isoformat())
    jobs.pop()()
    cap.result = (False, "locked", "")
    take(bus, clock.now().isoformat(), notify="x")
    jobs.pop()()
    assert cap.notified == []
    assert [r.reason for r, _ in results(bus)] == ["", "locked"]


def test_screenshot_capture_crash_reports_failed(shot_env):
    agent, bus, clock, cap, jobs = shot_env

    def boom(kid, session):
        raise RuntimeError("x")
    cap.capture = boom
    take(bus, clock.now().isoformat())
    jobs.pop()()
    assert [(r.ok, r.reason) for r, _ in results(bus)] == [(False, "failed")]


def test_screenshot_ignored_stale_unknown_malformed_other_host(shot_env):
    agent, bus, clock, cap, jobs = shot_env
    take(bus, (clock.now() - timedelta(minutes=3)).isoformat())
    take(bus, clock.now().isoformat(), kid="kid-b")
    take(bus, clock.now().isoformat(), host="pc2")
    bus.publish(topics.screenshot_take(HOST, KID), "nope", retain=False)
    assert jobs == [] and results(bus) == []


def test_screenshot_one_at_a_time(shot_env):
    agent, bus, clock, cap, jobs = shot_env
    take(bus, clock.now().isoformat())
    take(bus, clock.now().isoformat())
    assert len(jobs) == 1
    jobs.pop()()
    take(bus, clock.now().isoformat())
    assert len(jobs) == 1


def test_no_screenshot_subscription_without_capturer(senv):
    agent, bus, tk, clock, fs = senv
    take(bus, clock.now().isoformat())
    assert results(bus) == []


def test_screenshot_request_older_than_the_add_on_waits_is_ignored(shot_env):
    agent, bus, clock, cap, jobs = shot_env
    take(bus, (clock.now() - timedelta(seconds=20)).isoformat())
    assert jobs == []  # the parents already saw "no answer": no capture, no notification


def test_screenshot_lock_released_before_notifying(shot_env):
    agent, bus, clock, cap, jobs = shot_env
    seen = []

    def notify(kid, session, text):
        take(bus, clock.now().isoformat())  # a press while the kid is being told
        seen.append(len(jobs))
    cap.notify = notify
    take(bus, clock.now().isoformat(), notify="x")
    jobs.pop()()
    assert seen == [1]


def test_start_and_reconnect_publish_the_agent_version(env):
    import tk_agent
    agent, bus, *_ = env
    agent.start()
    assert bus.retained[topics.version(HOST)] == tk_agent.__version__
    bus.publish(topics.version(HOST), "", retain=True)
    bus.drop()
    bus.reconnect()
    assert bus.retained[topics.version(HOST)] == tk_agent.__version__


def test_version_matches_the_packaging():
    import re
    from pathlib import Path

    import tk_agent
    root = Path(__file__).resolve().parents[1]
    assert re.search(r'^version = "([^"]+)"', (root / "pyproject.toml").read_text(), re.M)[1] == tk_agent.__version__
    assert re.search(r"^pkgver=(\S+)", (root / "packaging" / "PKGBUILD").read_text(), re.M)[1] == tk_agent.__version__


# --- remote update -----------------------------------------------------------------------------------

class FakeUpdater:
    def __init__(self, packaged=False, fail=None):
        self.is_packaged, self.fail, self.prepared, self.launched = packaged, fail, [], []

    def packaged(self):
        return self.is_packaged

    def prepare(self, tag):
        if self.fail == "prepare":
            raise ValueError("HTTP Error 404: Not Found")
        self.prepared.append(tag)
        return f"/x/{tag}/install.sh"

    def launch(self, path):
        if self.fail == "launch":
            raise RuntimeError("systemd-run failed: boom")
        self.launched.append(path)


@pytest.fixture
def upd_env(env):
    agent, bus, tk, clock = env
    up, jobs = FakeUpdater(), []
    agent = Agent(agent.cfg, bus, tk, agent._meter_factory, clock, updater=up, spawn=jobs.append)
    agent.start()
    return agent, bus, up, jobs


def ask_update(bus, tag="v0.99.0", version="0.99.1", raw=None):
    from tk_protocol.payloads import AgentUpdate
    bus.publish(topics.agent_update(HOST), raw or AgentUpdate(tag=tag, version=version).to_json())


def update_results(bus):
    from tk_protocol.payloads import AgentUpdateResult
    return [AgentUpdateResult.from_json(p) for t, p, r in bus.published
            if t == topics.agent_update_result(HOST) and not r]


def run_jobs(jobs):
    while jobs:
        jobs.pop(0)()


def test_update_downloads_and_launches(upd_env):
    agent, bus, up, jobs = upd_env
    ask_update(bus)
    run_jobs(jobs)
    assert up.prepared == ["v0.99.0"] and up.launched == ["/x/v0.99.0/install.sh"]
    assert [(r.tag, r.state) for r in update_results(bus)] == [("v0.99.0", "started")]


def test_update_skips_own_version(upd_env):
    from tk_agent import __version__
    agent, bus, up, jobs = upd_env
    ask_update(bus, version=__version__)
    run_jobs(jobs)
    assert up.prepared == []
    assert [r.state for r in update_results(bus)] == ["skipped"]


def test_update_refused_for_the_pacman_package(upd_env):
    agent, bus, up, jobs = upd_env
    up.is_packaged = True
    ask_update(bus)
    run_jobs(jobs)
    assert up.prepared == []
    (r,) = update_results(bus)
    assert r.state == "skipped" and "makepkg" in r.detail


@pytest.mark.parametrize("step", ["prepare", "launch"])
def test_update_failure_is_reported(upd_env, step):
    agent, bus, up, jobs = upd_env
    up.fail = step
    ask_update(bus)
    run_jobs(jobs)
    (r,) = update_results(bus)
    assert r.state == "failed" and r.detail


def test_update_one_at_a_time(upd_env):
    agent, bus, up, jobs = upd_env
    ask_update(bus)
    ask_update(bus)
    assert len(jobs) == 1
    run_jobs(jobs)
    ask_update(bus)  # a failed or finished attempt frees the next one
    assert len(jobs) == 1


def test_update_ignores_malformed_requests(upd_env):
    agent, bus, up, jobs = upd_env
    ask_update(bus, raw='{"tag": "main", "version": "1.0.0"}')
    ask_update(bus, raw="not json")
    assert jobs == [] and update_results(bus) == []


def test_no_update_subscription_without_updater(env):
    agent, bus, tk, clock = env
    agent.start()
    ask_update(bus)
    assert update_results(bus) == []


# --- PlayTime writes show only after timekpr's next poll ---------------------------------------------

def test_play_write_is_checked_after_timekpr_recalculated(env, caplog):
    """Seen on a PC: the read right after --setplaytimeleft showed the previous value, so the agent
    took PlayTime for off, left it alone for 15 min, and timekpr kept the old 0."""
    agent, bus, tk, _ = env
    tk.play_left = 0
    agent.start()
    send_play(bus, 3963)
    with caplog.at_level("INFO"):
        agent.tick()
        tk.run(45, playing=False)
        agent.tick()
    assert tk.play_writes == [(USER, 3963)]
    assert tk.play_left_s(USER) == 3963
    assert not [r for r in caplog.records if "PlayTime" in r.getMessage() and "off" in r.getMessage()]
    assert usage(bus).play_s == 0


def test_play_no_second_write_while_timekpr_recalculates(env):
    agent, bus, tk, _ = env
    tk.play_left = 0
    agent.start()
    send_play(bus, 3963)
    agent.tick()
    agent.tick()  # a wake-up right after the write still reads the old 0
    assert tk.play_writes == [(USER, 3963)]


def test_play_lowered_value_is_no_play(env):
    agent, bus, tk, _ = env
    agent.start()
    send_play(bus, 3600)
    agent.tick()
    tk.run(45, playing=False)
    agent.tick()
    send_play(bus, 600)  # a parent took play time away
    agent.tick()
    tk.run(45, playing=True)  # playing, but the drop from 3600 to 600 is the write, not play
    agent.tick()
    assert tk.play_writes == [(USER, 3600), (USER, 600)]
    assert usage(bus).play_s <= 45


# --- active window (add-on option experimental.window_title) ------------------------------------------

def window_settings(bus, on, rev=1):
    bus.publish(topics.settings(KID), Settings(time_up_action="lock", rev=rev, window_title=on).to_json(), retain=True)


def last_sessions(bus):
    return Sessions.from_json(bus.retained[topics.sessions(HOST, KID)])


def test_active_window_only_when_parents_switched_it_on(shot_env):
    agent, bus, clock, cap, _ = shot_env
    agent.tick()
    assert cap.windows_read == 0 and last_sessions(bus).window == ""
    window_settings(bus, True)
    agent.tick()
    r = last_sessions(bus)
    assert (r.window, r.window_app) == ("Krunker.io – Mozilla Firefox", "firefox")
    window_settings(bus, False, rev=2)
    agent.tick()
    assert cap.windows_read == 1 and last_sessions(bus).window == ""


def test_active_window_not_read_in_a_locked_session(shot_env):
    agent, bus, clock, cap, _ = shot_env
    agent._sessions.by_user[USER] = [sess("2", locked=True)]
    window_settings(bus, True)
    agent.tick()
    assert cap.windows_read == 0 and last_sessions(bus).window == ""


def test_active_window_change_is_published(shot_env):
    agent, bus, clock, cap, _ = shot_env
    window_settings(bus, True)
    agent.tick()
    cap.window = ("Minecraft 1.21", "java")
    agent.tick()
    assert last_sessions(bus).window == "Minecraft 1.21"


# --- message to the kid (add-on option experimental.messages) -----------------------------------------

def send_message(bus, clock, text="Dinner in 10 minutes", ts=None):
    a = Action(op="message", ts=ts or clock.now().isoformat(), title="Message from your parents", text=text)
    bus.publish(topics.action(KID), a.to_json())


def test_message_shown_in_the_kids_session(shot_env):
    agent, bus, clock, cap, jobs = shot_env
    send_message(bus, clock)
    assert cap.messages is None            # not in the MQTT callback: in its own job
    jobs.pop()()
    assert cap.messages == [(USER, "2", "Message from your parents", "Dinner in 10 minutes")]
    assert agent._sessions.ended_users == []   # not taken for an "end inactive"


def test_message_old_or_without_graphical_session_is_dropped(shot_env):
    agent, bus, clock, cap, jobs = shot_env
    send_message(bus, clock, ts=(clock.now() - timedelta(minutes=5)).isoformat())
    agent._sessions.by_user[USER] = []
    send_message(bus, clock)
    for job in jobs:
        job()
    assert cap.messages is None


# --- play time on demand (spec 2026-12-23-play-session-design.md) ----------------------------------

class FakePlay:
    def __init__(self) -> None:
        self.on: dict[str, int] = {}
        self.stopped: list[str] = []
        self.killed: list[tuple[str, list[str]]] = []
        self.installed = 0

    def install(self) -> None:
        self.installed += 1

    def running(self, kid):
        return kid in self.on

    def start(self, kid, seconds):
        if kid in self.on:
            return False
        self.on[kid] = seconds
        return True

    def stop(self, kid):
        self.stopped.append(kid)
        self.on.pop(kid, None)

    def kill_games(self, kid, activities):
        self.killed.append((kid, [a.label for a in activities]))
        return []


PLAY_ACTS = ".*/g/game[Game];.*/tk-agent/tk-playtime[Play time]"


@pytest.fixture
def odenv(env):
    agent, bus, tk, clock = env
    fs, fp = FakeSessions(), FakePlay()
    fs.by_user[USER] = [sess("1")]
    tk.activities = PLAY_ACTS
    agent = Agent(agent.cfg, bus, tk, agent._meter_factory, clock, fs, play=fp, spawn=lambda job: job())
    agent.start()
    agent.tick()
    return agent, bus, tk, clock, fs, fp


def play_action(bus, op, clock, seconds=0, kid=KID):
    bus.publish(topics.action(kid), Action(op=op, ts=clock.now().isoformat(), seconds=seconds).to_json())


def test_placeholder_installed_at_start(odenv):
    assert odenv[5].installed == 1


def test_play_start_runs_the_placeholder_in_an_active_session(odenv):
    agent, bus, tk, clock, fs, fp = odenv
    play_action(bus, "play_start", clock, 1800)
    assert fp.on == {USER: 1800}


@pytest.mark.parametrize("session", [sess("1", locked=True), sess("1", state="online"),
                                     Session(id="1", cls="user", type="tty", state="active", locked=False,
                                             remote=False)])
def test_play_start_needs_an_active_unlocked_desktop(odenv, session):
    agent, bus, tk, clock, fs, fp = odenv
    fs.by_user[USER] = [session]
    play_action(bus, "play_start", clock, 1800)
    assert fp.on == {}


def test_play_stop_ends_placeholder_and_games(odenv):
    agent, bus, tk, clock, fs, fp = odenv
    play_action(bus, "play_start", clock, 1800)
    play_action(bus, "play_stop", clock)
    assert fp.on == {} and fp.stopped == [USER]
    assert fp.killed == [(USER, ["Game", "Play time"])]


def test_placeholder_ends_at_logout(odenv):
    agent, bus, tk, clock, fs, fp = odenv
    play_action(bus, "play_start", clock, 1800)
    fs.by_user[USER] = []
    agent.tick()
    assert fp.on == {}


def test_placeholder_ends_after_5_minutes_locked(odenv):
    agent, bus, tk, clock, fs, fp = odenv
    play_action(bus, "play_start", clock, 1800)
    fs.by_user[USER] = [sess("1", locked=True)]
    agent.tick()
    clock.set(clock.now() + timedelta(minutes=4))
    agent.tick()
    assert fp.on == {USER: 1800}
    clock.set(clock.now() + timedelta(minutes=1, seconds=1))
    agent.tick()
    assert fp.on == {}


def test_placeholder_survives_a_short_lock(odenv):
    agent, bus, tk, clock, fs, fp = odenv
    play_action(bus, "play_start", clock, 1800)
    fs.by_user[USER] = [sess("1", locked=True)]
    agent.tick()
    clock.set(clock.now() + timedelta(minutes=4))
    fs.by_user[USER] = [sess("1")]
    agent.tick()
    fs.by_user[USER] = [sess("1", locked=True)]
    clock.set(clock.now() + timedelta(minutes=4))
    agent.tick()
    assert fp.on == {USER: 1800}


def test_placeholder_ends_when_its_mask_is_gone(odenv):
    agent, bus, tk, clock, fs, fp = odenv
    play_action(bus, "play_start", clock, 1800)
    tk.activities = ".*/g/game[Game]"
    agent.tick()
    assert fp.on == {}


def test_play_stop_reports_again_at_once(odenv):
    agent, bus, tk, clock, fs, fp = odenv
    agent.tick()
    agent.wake.clear()
    play_action(bus, "play_stop", clock)
    assert agent.wake.is_set() and USER not in agent._sess_sent


def test_one_activities_read_per_report_while_the_placeholder_runs(env):
    agent, bus, tk, clock = env
    fs, fp, procs = FakeSessions(), FakePlay(), FakeProcs([("/usr/local/lib/tk-agent/tk-playtime", "tk-playtime 600")])
    fs.by_user[USER] = [sess("1")]
    tk.activities = PLAY_ACTS
    agent = Agent(agent.cfg, bus, tk, agent._meter_factory, clock, fs, procs, play=fp, spawn=lambda job: job())
    agent.start()
    agent.tick()
    play_action(bus, "play_start", clock, 600)
    tk.run(60, playing=True)
    agent.tick()
    before = tk.activities_calls
    tk.run(60, playing=True)
    agent.tick()
    assert fp.on and procs.calls and tk.activities_calls - before == 1  # read once, used by the placeholder watch and "Playing"
