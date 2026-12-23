import json
from datetime import datetime, timedelta

import pytest

from tk_budget import discovery
from tk_budget.service import BudgetService
from tk_budget.store import Store
from tk_protocol import topics
from tk_protocol.bus import InMemoryBus
from tk_protocol.clock import FixedClock
from tk_protocol.payloads import Action, Applied, Cmd, Remaining, Sessions, Settings, Usage

KID = "kid-a"
MONDAY = datetime(2026, 11, 16, 10, 0)


@pytest.fixture
def env(tmp_path):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    store.set_setting(KID, "weekly_total_min", "600")
    store.set_setting(KID, "limit_active", "ON")
    clock = FixedClock(MONDAY)
    svc = BudgetService(bus, store, clock, features={"remote_connect": True})
    svc.start()
    return bus, store, clock, svc


def remaining(bus, kid=KID):
    return Remaining.from_json(bus.retained[topics.remaining(kid)])


def report(bus, host, total_s, week="2026-W47", day="2026-11-16", day_s=None, kid=KID):
    u = Usage(week=week, total_s=total_s, day=day, total_day_s=total_s if day_s is None else day_s)
    bus.publish(topics.usage(host, kid), u.to_json(), retain=True)


def test_initial_remaining_published_on_start(env):
    bus, *_ = env
    assert remaining(bus) == Remaining(week="2026-W47", total_s=36000)


def test_remaining_published_after_usage(env):
    bus, *_ = env
    report(bus, "pc1", 3600)
    assert remaining(bus) == Remaining(week="2026-W47", total_s=600 * 60 - 3600)


def test_two_hosts_share_budget(env):
    bus, *_ = env
    report(bus, "pc1", 3600)
    report(bus, "pc2", 1800)
    assert remaining(bus).total_s == 36000 - 5400


def test_resent_usage_not_counted_twice(env):
    bus, *_ = env
    report(bus, "pc1", 3600)
    report(bus, "pc1", 3600)
    report(bus, "pc1", 1000)
    assert remaining(bus).total_s == 36000 - 3600


def test_adjust_cmd_changes_remaining_and_resets_next_week(env):
    bus, store, clock, svc = env
    bus.publish(topics.cmd(KID), Cmd(op="adjust_total", minutes=15).to_json())
    assert remaining(bus).total_s == 36000 + 900
    clock.set(datetime(2026, 11, 23, 0, 0, 30))
    svc.tick()
    assert remaining(bus) == Remaining(week="2026-W48", total_s=36000, rev=1)


def test_negative_adjust_clamps_at_zero(env):
    bus, *_ = env
    bus.publish(topics.cmd(KID), Cmd(op="adjust_total", minutes=-100000).to_json())
    assert remaining(bus).total_s == 0


def test_malformed_and_unknown_kid_ignored(env):
    bus, store, *_ = env
    before = remaining(bus)
    bus.publish(topics.usage("pc1", KID), "garbage", retain=True)
    bus.publish(topics.usage("pc1", KID), '{"week": "2026-W47"}', retain=True)
    bus.publish(topics.cmd(KID), "garbage")
    bus.publish(topics.cmd("x"), Cmd(op="adjust_total", minutes=15).to_json())
    assert remaining(bus) == before
    assert topics.remaining("x") not in bus.retained
    assert store.load_usage() == []


def test_stale_week_usage_ignored(env):
    bus, store, *_ = env
    report(bus, "pc1", 7200, week="2026-W46", day="2026-11-15")
    assert remaining(bus).total_s == 36000
    assert store.load_usage() == []


def test_daily_stats_recorded(env):
    bus, store, *_ = env
    report(bus, "pc1", 5000, day_s=1200)
    assert store.daily_totals(KID, "2026-11-16") == {"pc1": 1200}


def test_state_shows_today_and_budget(env):
    bus, *_ = env
    report(bus, "pc1", 5000, day_s=1200)
    report(bus, "pc2", 600, day_s=600)
    state = json.loads(bus.retained[discovery.state_topic(KID)])
    assert state["today_s"] == 1800
    assert state["weekly_total_min"] == 600
    assert state["remaining_s"] == 36000 - 5600


def test_restart_restores_state(env, tmp_path):
    bus, store, clock, _ = env
    bus.publish(topics.cmd(KID), Cmd(op="adjust_total", minutes=15).to_json())
    report(bus, "pc1", 3600)
    expected = remaining(bus)
    bus2 = InMemoryBus()
    BudgetService(bus2, store, clock).start()
    assert remaining(bus2) == expected


def test_budget_number_command_sets_budget(env):
    bus, store, *_ = env
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "120.0")
    assert store.get_setting(KID, "weekly_total_min") == "120"
    assert remaining(bus).total_s == 7200
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "nope")
    assert remaining(bus).total_s == 7200


def test_time_up_action_select_publishes_settings(env):
    bus, store, *_ = env
    assert Settings.from_json(bus.retained[topics.settings(KID)]).time_up_action == "lock"
    bus.publish(discovery.set_topic(KID, "time_up_action"), "shutdown")
    assert Settings.from_json(bus.retained[topics.settings(KID)]) == Settings(time_up_action="shutdown", rev=1)
    bus.publish(discovery.set_topic(KID, "time_up_action"), "explode")
    assert Settings.from_json(bus.retained[topics.settings(KID)]) == Settings(time_up_action="shutdown", rev=1)


def test_limit_on_without_budget_is_zero(tmp_path):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    BudgetService(bus, store, FixedClock(MONDAY)).start()
    report(bus, "pc1", 60, kid="kid-b")
    bus.publish(discovery.set_topic("kid-b", "limit_active"), "ON")
    assert remaining(bus, "kid-b") == Remaining(week="2026-W47", total_s=0, limited=True, rev=1)


def test_kid_learned_from_usage_and_persisted(env):
    bus, store, clock, _ = env
    report(bus, "pc1", 60, kid="kid-b")
    assert "homeassistant/switch/tk_kid-b/limit_active/config" in bus.retained
    assert remaining(bus, "kid-b") == Remaining(week="2026-W47", total_s=0, limited=False)
    assert store.kids() == ["kid-a", "kid-b"]
    bus2 = InMemoryBus()
    BudgetService(bus2, store, clock).start()
    assert "homeassistant/switch/tk_kid-b/limit_active/config" in bus2.retained
    assert remaining(bus2, "kid-b").limited is False


@pytest.mark.parametrize("bad", ["_budget", "Kid", "a.b"])
def test_invalid_kid_ignored(env, bad):
    bus, store, *_ = env
    report(bus, "pc1", 60, kid=bad)
    assert store.kids() == ["kid-a"]
    assert not any(t.startswith(f"homeassistant/switch/tk_{bad}/") for t in bus.retained)
    assert topics.remaining(bad) not in bus.retained


def test_cmd_and_set_for_unknown_kid_do_not_create_it(env):
    bus, store, *_ = env
    bus.publish(topics.cmd("kid-z"), Cmd(op="adjust_total", minutes=15).to_json())
    bus.publish(discovery.set_topic("kid-z", "limit_active"), "ON")
    assert store.kids() == ["kid-a"]
    assert topics.remaining("kid-z") not in bus.retained


def test_limit_off_means_unlimited(env):
    bus, store, *_ = env
    bus.publish(discovery.set_topic(KID, "limit_active"), "OFF")
    assert remaining(bus) == Remaining(week="2026-W47", total_s=0, limited=False, rev=1)
    report(bus, "pc1", 600, day_s=600)
    state = json.loads(bus.retained[discovery.state_topic(KID)])
    assert state["today_s"] == 600 and state["limited"] is False
    bus.publish(discovery.set_topic(KID, "limit_active"), "ON")
    assert remaining(bus) == Remaining(week="2026-W47", total_s=36000 - 600, limited=True, rev=2)


def test_limit_active_rejects_other_payloads(env):
    bus, store, *_ = env
    bus.publish(discovery.set_topic(KID, "limit_active"), "maybe")
    assert store.get_setting(KID, "limit_active") == "ON"
    assert remaining(bus).limited is True


def test_discovery_published_retained_on_start(env):
    bus, *_ = env
    for topic, payload in discovery.entities(KID):
        assert json.loads(bus.retained[topic]) == payload


def test_discovery_has_all_entities():
    ents = discovery.entities(KID)
    by_id = {p["unique_id"]: (t, p) for t, p in ents}
    assert len(ents) == 38 + 23  # + play time on demand (4), game lock, playtime reserve, kid request controls, parent corner, relock, playing without play time; session buttons: parents' device
    expected = {
        "tk_kid-a_daily_total_limit": "number",
        "tk_kid-a_daily_limit_active": "switch",
        "tk_kid-a_remaining_week": "sensor",
        "tk_kid-a_remaining_today": "sensor",
        "tk_kid-a_week_left_pct": "sensor",
        "tk_kid-a_today_left_pct": "sensor",
        "tk_kid-a_remaining_total": "sensor",
        "tk_kid-a_total_today": "sensor",
        "tk_kid-a_weekly_total_budget": "number",
        "tk_kid-a_adjust_plus_15": "button",
        "tk_kid-a_adjust_minus_15": "button",
        "tk_kid-a_time_up_action": "select",
        "tk_kid-a_limit_active": "switch",
        "tk_kid-a_sessions": "sensor",
        "tk_kid-a_play_limit_active": "switch",
        "tk_kid-a_weekly_play_budget": "number",
        "tk_kid-a_daily_play_active": "switch",
        "tk_kid-a_daily_play_limit": "number",
        "tk_kid-a_play_today": "sensor",
        "tk_kid-a_remaining_play": "sensor",
        "tk_kid-a_play_week_left_pct": "sensor",
        "tk_kid-a_play_today_left_pct": "sensor",
        "tk_kid-a_play_plus_15": "button",
        "tk_kid-a_play_minus_15": "button",
        "tk_kid-a_applying": "binary_sensor",
        "tk_kid-a_presence": "sensor",
        "tk_kid-a_playing": "sensor",
        "tk_kid-a_week_paused": "switch",
        "tk_kid-a_play_week_paused": "switch",
    }
    for uid, component in expected.items():
        topic, payload = by_id[uid]
        assert topic.startswith(f"homeassistant/{component}/") and topic.endswith("/config")
    plus = by_id["tk_kid-a_adjust_plus_15"][1]
    assert plus["command_topic"] == topics.cmd(KID)
    assert Cmd.from_json(plus["payload_press"]) == Cmd(op="adjust_total", minutes=15)
    minus = by_id["tk_kid-a_adjust_minus_15"][1]
    assert Cmd.from_json(minus["payload_press"]) == Cmd(op="adjust_total", minutes=-15)
    assert by_id["tk_kid-a_time_up_action"][1]["options"] == ["shutdown", "lock", "terminate", "suspend"]
    sw = by_id["tk_kid-a_limit_active"][1]
    assert sw["command_topic"] == discovery.set_topic(KID, "limit_active")
    assert (sw["payload_on"], sw["payload_off"]) == ("ON", "OFF")
    assert sw["name"] == "Weekly limit active" and "week_limited" in sw["value_template"]
    num = by_id["tk_kid-a_daily_total_limit"][1]
    assert num["command_topic"] == discovery.set_topic(KID, "daily_total_min")
    assert (num["step"], num["max"]) == (5, 1440)
    for uid in ("tk_kid-a_week_left_pct", "tk_kid-a_today_left_pct"):
        p = by_id[uid][1]
        assert p["unit_of_measurement"] == "%"
        assert p["json_attributes_topic"] == discovery.state_topic(KID)
        assert "remaining_min" in p["json_attributes_template"] and "limit_min" in p["json_attributes_template"]


def test_upgrade_kid_with_budget_stays_limited(tmp_path):
    # 0.2.0 stored budgets for configured kids but had no kids table and no limit switch
    store = Store(str(tmp_path / "db.sqlite"))
    store.set_setting("kid-b", "weekly_total_min", "120")
    bus = InMemoryBus()
    BudgetService(bus, store, FixedClock(MONDAY)).start()
    report(bus, "pc1", 600, kid="kid-b")
    assert remaining(bus, "kid-b") == Remaining(week="2026-W47", total_s=7200 - 600, limited=True)
    assert store.get_setting("kid-b", "limit_active") == "ON"


def test_discovery_sets_default_entity_id():
    # HA >= 2025.10 ignores object_id; default_entity_id fixes the entity id on first discovery
    for topic, p in discovery.entities(KID):
        component, obj = topic.split("/")[1], topic.split("/")[3]
        assert p["default_entity_id"] == f"{component}.tk_kid_a_{obj}"
        assert "object_id" not in p


def state(bus, kid=KID):
    return json.loads(bus.retained[discovery.state_topic(kid)])


def set_daily(bus, minutes, on="ON"):
    if minutes is not None:
        bus.publish(discovery.set_topic(KID, "daily_total_min"), str(minutes))
    bus.publish(discovery.set_topic(KID, "daily_limit_active"), on)


def test_daily_limit_binds(env):
    bus, *_ = env
    set_daily(bus, 60)
    report(bus, "pc1", 1800, day_s=1800)
    assert remaining(bus).total_s == 1800
    st = state(bus)
    assert st["limits"]["day"]["pct"] == 50
    assert st["limits"]["week"]["remaining_s"] == 36000 - 1800


def test_daily_only_kid_is_limited(env):
    bus, *_ = env
    bus.publish(discovery.set_topic(KID, "limit_active"), "OFF")
    set_daily(bus, 30)
    assert remaining(bus) == Remaining(week="2026-W47", total_s=1800, limited=True, rev=3)
    st = state(bus)
    assert st["week_limited"] is False and st["limited"] is True and st["daily_limited"] is True


def test_daily_on_without_value_is_zero(env):
    bus, *_ = env
    set_daily(bus, None)
    assert remaining(bus).total_s == 0
    assert remaining(bus).limited is True


def test_adjust_adds_to_week_and_today(env):
    bus, store, clock, svc = env
    set_daily(bus, 60)
    bus.publish(topics.cmd(KID), Cmd(op="adjust_total", minutes=15).to_json())
    assert remaining(bus).total_s == 4500
    clock.set(datetime(2026, 11, 17, 0, 0, 30))
    svc.tick()
    st = state(bus)
    assert st["limits"]["day"]["allowance_s"] == 3600
    assert st["limits"]["week"]["allowance_s"] == 36000 + 900


def test_day_rollover_by_tick(env):
    bus, store, clock, svc = env
    set_daily(bus, 60)
    report(bus, "pc1", 3600, day_s=3600)
    assert remaining(bus).total_s == 0
    clock.set(datetime(2026, 11, 17, 0, 0, 30))
    svc.tick()
    assert remaining(bus).total_s == 3600


def test_today_excludes_familylink_host(env):
    bus, store, *_ = env
    store.record_daily(KID, "2026-11-16", "_familylink", 1200)
    report(bus, "pc1", 600, day_s=600)
    assert state(bus)["today_s"] == 600


def test_limit_switch_reflects_weekly_only(env):
    bus, *_ = env
    bus.publish(discovery.set_topic(KID, "limit_active"), "OFF")
    set_daily(bus, 30)
    assert state(bus)["week_limited"] is False
    sw = dict((p["unique_id"], p) for _, p in discovery.entities(KID))["tk_kid-a_limit_active"]
    assert "week_limited" in sw["value_template"]


def test_daily_settings_validation(env):
    bus, store, *_ = env
    bus.publish(discovery.set_topic(KID, "daily_total_min"), "nope")
    assert store.get_setting(KID, "daily_total_min") is None
    bus.publish(discovery.set_topic(KID, "daily_total_min"), "99999")
    assert store.get_setting(KID, "daily_total_min") == "1440"
    bus.publish(discovery.set_topic(KID, "daily_total_min"), "-5")
    assert store.get_setting(KID, "daily_total_min") == "0"
    bus.publish(discovery.set_topic(KID, "daily_limit_active"), "maybe")
    assert store.get_setting(KID, "daily_limit_active") is None


# --- combined PC + phone limit ---------------------------------------------------

@pytest.fixture
def penv(tmp_path):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    store.add_kid("kid-b")
    store.set_setting(KID, "weekly_total_min", "600")
    store.set_setting(KID, "limit_active", "ON")
    clock = FixedClock(MONDAY)
    svc = BudgetService(bus, store, clock, phone_kids=[KID])
    svc.start()
    return bus, store, clock, svc


def set_combined(bus, minutes, on="ON"):
    bus.publish(discovery.set_topic(KID, "combined_total_min"), str(minutes))
    bus.publish(discovery.set_topic(KID, "combined_limit_active"), on)


def test_combined_limit_counts_phone_and_pc(penv):
    bus, store, clock, svc = penv
    set_combined(bus, 60)
    report(bus, "pc1", 1200, day_s=1200)
    svc.set_phone_minutes(KID, 20)
    st = state(bus)
    assert st["limits"]["combined"]["remaining_s"] == 3600 - 2400
    assert st["combined_limited"] is True and st["combined_total_min"] == 60
    assert st["phone_today_s"] == 1200
    assert st["today_s"] == 1200
    assert st["limits"]["week"]["remaining_s"] == 36000 - 1200
    assert st["limits"]["day"]["on"] is False
    assert remaining(bus).total_s == 3600 - 2400


def test_phone_ignored_when_combined_off(penv):
    bus, store, clock, svc = penv
    report(bus, "pc1", 1200, day_s=1200)
    svc.set_phone_minutes(KID, 20)
    assert remaining(bus).total_s == 36000 - 1200
    assert state(bus)["combined_limited"] is False


def test_phone_value_never_lowers(penv):
    bus, store, clock, svc = penv
    svc.set_phone_minutes(KID, 40)
    svc.set_phone_minutes(KID, 30)
    assert state(bus)["phone_today_s"] == 2400


def test_midnight_guard(penv):
    bus, store, clock, svc = penv
    store.record_daily(KID, "2026-11-15", "_familylink", 90 * 60)
    clock.set(datetime(2026, 11, 16, 0, 5))
    svc.set_phone_minutes(KID, 90)
    assert "_familylink" not in store.daily_totals(KID, "2026-11-16")
    svc.set_phone_minutes(KID, 3)
    assert store.daily_totals(KID, "2026-11-16")["_familylink"] == 180
    clock.set(datetime(2026, 11, 17, 0, 20))
    store.record_daily(KID, "2026-11-16", "_familylink", 90 * 60)
    svc.set_phone_minutes(KID, 95)
    assert store.daily_totals(KID, "2026-11-17")["_familylink"] == 95 * 60


def test_phone_ignored_for_other_or_unknown_kids(penv):
    bus, store, clock, svc = penv
    svc.set_phone_minutes("kid-b", 10)
    svc.set_phone_minutes("nobody", 10)
    assert store.daily_totals("kid-b", "2026-11-16") == {}
    assert store.daily_totals("nobody", "2026-11-16") == {}


def test_combined_entities_only_for_phone_kids(penv):
    bus, *_ = penv
    for obj in ("daily_combined_limit", "combined_limit_active", "remaining_combined",
                "combined_left_pct", "phone_today"):
        comp = {"daily_combined_limit": "number", "combined_limit_active": "switch"}.get(obj, "sensor")
        assert (f"homeassistant/{comp}/tk_kid-b/{obj}/config", "", True) in bus.published
        assert f"homeassistant/{comp}/tk_kid-b/{obj}/config" not in bus.retained
        assert bus.retained[f"homeassistant/{comp}/tk_kid-a/{obj}/config"] != ""


# --- sessions and actions -----------------------------------------------------

def report_sessions(bus, host, count, locked, kid=KID):
    bus.publish(topics.sessions(host, kid), Sessions(count, locked).to_json(), retain=True)


def test_sessions_summed_over_hosts(env):
    bus, *_ = env
    report(bus, "pc1", 60)
    report_sessions(bus, "pc1", 1, 0)
    report_sessions(bus, "pc2", 2, 1)
    st = state(bus)
    assert (st["sessions"], st["sessions_locked"]) == (3, 1)
    assert st["sessions_by_host"] == {"pc1": 1, "pc2": 2}


def test_offline_host_counts_zero_until_it_reports_again(env):
    bus, *_ = env
    report(bus, "pc1", 60)
    report_sessions(bus, "pc1", 1, 0)
    report_sessions(bus, "pc2", 2, 1)
    bus.publish("timekpr/pc2/status", "offline", retain=True)
    st = state(bus)
    assert (st["sessions"], st["sessions_locked"]) == (1, 0)
    assert st["sessions_by_host"] == {"pc1": 1}
    bus.publish("timekpr/pc2/status", "online", retain=True)
    assert state(bus)["sessions"] == 3  # its stored report counts again
    report_sessions(bus, "pc2", 1, 1)
    assert state(bus)["sessions"] == 2


def test_stale_sessions_after_offline_status_count_zero(env):
    """Retained replay order is random: the offline status may arrive before the stale sessions."""
    bus, *_ = env
    report(bus, "pc1", 60)
    report_sessions(bus, "pc1", 1, 0)
    bus.publish("timekpr/pc2/status", "offline", retain=True)
    report_sessions(bus, "pc2", 2, 1)
    st = state(bus)
    assert (st["sessions"], st["sessions_locked"]) == (1, 0)
    assert st["sessions_by_host"] == {"pc1": 1}
    bus.publish("timekpr/pc2/status", "online", retain=True)
    st = state(bus)
    assert (st["sessions"], st["sessions_locked"]) == (3, 1)
    assert st["sessions_by_host"] == {"pc1": 1, "pc2": 2}


def test_reconnect_republishes_budget_online(env):
    bus, *_ = env
    bus.publish(discovery.STATUS_TOPIC, "offline", retain=True)  # the broker fired the last will
    bus.drop()
    bus.reconnect()
    assert bus.retained[discovery.STATUS_TOPIC] == "online"


@pytest.mark.parametrize("cmd", [Cmd(op="logout"), Cmd(op="end_inactive"), Cmd(op="adjust_total", minutes=15)])
def test_retained_cmd_from_before_start_ignored(tmp_path, cmd):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    store.set_setting(KID, "weekly_total_min", "600")
    store.set_setting(KID, "limit_active", "ON")
    bus.publish(topics.cmd(KID), cmd.to_json(), retain=True)  # e.g. a retained publish by hand
    BudgetService(bus, store, FixedClock(MONDAY)).start()
    bus.drop()
    bus.reconnect()
    assert not [t for t, *_ in bus.published if t == topics.action(KID)]
    assert remaining(bus).total_s == 36000


def test_sessions_for_unknown_kid_ignored(env):
    bus, store, *_ = env
    report_sessions(bus, "pc1", 1, 0, kid="nobody")
    assert store.kids() == [KID]
    assert topics.remaining("nobody") not in bus.retained


def test_malformed_sessions_ignored(env):
    bus, *_ = env
    bus.publish(topics.sessions("pc1", KID), "garbage", retain=True)
    assert state(bus)["sessions"] == 0


def start_with(tmp_path, **features):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    svc = BudgetService(bus, store, FixedClock(MONDAY), features=features)
    svc.start()
    return bus, svc


@pytest.mark.parametrize("op", ["logout", "end_inactive"])
def test_action_cmd_publishes_non_retained_action(tmp_path, op):
    bus, _ = start_with(tmp_path, end_sessions=True)
    before = len(bus.published)
    bus.publish(topics.cmd(KID), Cmd(op=op).to_json())
    acts = [(t, p, r) for t, p, r in bus.published[before:] if t == topics.action(KID)]
    assert len(acts) == 1
    t, p, r = acts[0]
    assert r is False and topics.action(KID) not in bus.retained
    a = Action.from_json(p)
    assert a.op == op and a.ts == "2026-11-16T10:00:00"


def test_action_cmd_for_unknown_kid_does_nothing(env):
    bus, *_ = env
    bus.publish(topics.cmd("nobody"), Cmd(op="logout").to_json())
    assert not [t for t, *_ in bus.published if t == topics.action("nobody")]


@pytest.mark.parametrize("op", ["logout", "end_inactive"])
def test_end_session_cmd_ignored_when_off(env, op):
    bus, *_ = env
    bus.publish(topics.cmd(KID), Cmd(op=op).to_json())
    assert not [t for t, *_ in bus.published if t == topics.action(KID)]


def test_session_buttons_on_parents_device():
    ents = discovery.session_entities(KID)
    assert {p["unique_id"] for _, p in ents} == {"tk_kid-a_end_inactive_sessions", "tk_kid-a_logout"}
    assert {p["default_entity_id"] for _, p in ents} == {"button.tk_kid_a_end_inactive_sessions",
                                                         "button.tk_kid_a_logout"}
    for _, p in ents:
        assert p["device"]["identifiers"] == ["tk_budget_kid-a_parents"]
        assert p["device"]["name"] == "Screen time kid-a · Parents"
    assert [t for t, _ in ents] == discovery.session_topics(KID)
    assert not {p["unique_id"] for _, p in discovery.entities(KID)} & {p["unique_id"] for _, p in ents}


def test_no_experimental_in_discovery():
    for topic, payload in discovery.entities(KID) + discovery.session_entities(KID):
        assert "experimental" not in (topic + json.dumps(payload)).lower()


def test_session_buttons_announced_when_on(tmp_path):
    bus, _ = start_with(tmp_path, end_sessions=True)
    for topic, payload in discovery.session_entities(KID):
        assert json.loads(bus.retained[topic]) == payload


def test_session_buttons_cleared_when_off(tmp_path):
    bus, _ = start_with(tmp_path)
    for topic in discovery.session_topics(KID):
        assert (topic, "", True) in bus.published and topic not in bus.retained


def test_session_entities():
    by_id = {p["unique_id"]: p for _, p in discovery.entities(KID) + discovery.session_entities(KID)}
    s = by_id["tk_kid-a_sessions"]
    assert s["value_template"] == "{{ value_json.sessions }}" and s["icon"] == "mdi:account-multiple"
    assert s["json_attributes_topic"] == discovery.state_topic(KID)
    assert "locked" in s["json_attributes_template"] and "by_host" in s["json_attributes_template"]
    assert "tojson" in s["json_attributes_template"]
    e = by_id["tk_kid-a_end_inactive_sessions"]
    assert e["name"] == "End inactive sessions" and e["icon"] == "mdi:account-lock"
    assert e["command_topic"] == topics.cmd(KID)
    assert Cmd.from_json(e["payload_press"]) == Cmd(op="end_inactive")
    lo = by_id["tk_kid-a_logout"]
    assert lo["name"] == "Log out everywhere" and lo["icon"] == "mdi:logout"
    assert Cmd.from_json(lo["payload_press"]) == Cmd(op="logout")


# --- play limits ----------------------------------------------------------------

def play_report(bus, host, play_s, play_day_s=None, total_s=None, kid=KID):
    """Usage with play; the total defaults to the play time (play is part of the total)."""
    play_day_s = play_s if play_day_s is None else play_day_s
    total_day_s = play_day_s if total_s is None else total_s
    total_s = play_s if total_s is None else total_s
    u = Usage(week="2026-W47", total_s=total_s, day="2026-11-16", total_day_s=total_day_s,
              play_s=play_s, play_day_s=play_day_s)
    bus.publish(topics.usage(host, kid), u.to_json(), retain=True)


def set_play(bus, weekly=None, daily=None, week_on="ON", day_on="ON"):
    if weekly is not None:
        bus.publish(discovery.set_topic(KID, "weekly_play_min"), str(weekly))
        bus.publish(discovery.set_topic(KID, "play_limit_active"), week_on)
    if daily is not None:
        bus.publish(discovery.set_topic(KID, "daily_play_min"), str(daily))
        bus.publish(discovery.set_topic(KID, "daily_play_active"), day_on)


def test_weekly_play_limit(env):
    bus, *_ = env
    set_play(bus, weekly=120)
    play_report(bus, "pc1", 1800)
    r = remaining(bus)
    assert (r.play_s, r.play_limited) == (5400, True)
    st = state(bus)
    assert st["play_limited"] is True and st["play_week_limited"] is True
    assert st["weekly_play_min"] == 120 and st["play_today_s"] == 1800
    assert st["play_remaining_s"] == 5400
    assert st["limits"]["play_week"]["remaining_s"] == 5400
    assert st["limits"]["play_day"]["on"] is False


def test_play_sums_over_hosts(env):
    bus, *_ = env
    set_play(bus, weekly=120)
    play_report(bus, "pc1", 1800)
    play_report(bus, "pc2", 600)
    assert remaining(bus).play_s == 7200 - 2400
    assert state(bus)["play_today_s"] == 2400


def test_daily_play_binds(env):
    bus, *_ = env
    set_play(bus, weekly=120, daily=30)
    play_report(bus, "pc1", 600)
    assert remaining(bus).play_s == 1200
    assert state(bus)["limits"]["play_day"]["remaining_s"] == 1200


def test_play_capped_by_total(env):
    bus, *_ = env
    set_play(bus, weekly=120)
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "15")
    report(bus, "pc1", 0)
    r = remaining(bus)
    assert r.total_s == 900 and r.play_s == 900 and r.play_limited


def test_play_off_means_unlimited_and_total_unchanged(env):
    bus, *_ = env
    set_play(bus, weekly=120)
    set_play(bus, weekly=120, week_on="OFF")
    play_report(bus, "pc1", 1800, total_s=600)
    r = remaining(bus)
    assert (r.play_limited, r.play_s) == (False, 0)
    assert r.total_s == 36000 - 600 and r.limited
    assert state(bus)["play_remaining_s"] == 0


def test_play_limit_does_not_change_total(env):
    bus, *_ = env
    before = remaining(bus).total_s
    set_play(bus, weekly=1, daily=1)
    assert remaining(bus).total_s == before


def test_adjust_play_changes_both_play_limits(env):
    bus, store, *_ = env
    set_play(bus, weekly=120, daily=30)
    bus.publish(topics.cmd(KID), Cmd(op="adjust_play", minutes=15).to_json())
    st = state(bus)
    assert st["limits"]["play_week"]["allowance_s"] == 7200 + 900
    assert st["limits"]["play_day"]["allowance_s"] == 1800 + 900
    assert store.get_adjustment_s(KID, "2026-W47") == 900  # play given also moves total time (bonus spec decision 10)
    assert remaining(bus).total_s == 36000 + 900


def test_adjust_total_does_not_touch_play(env):
    bus, *_ = env
    set_play(bus, weekly=120)
    bus.publish(topics.cmd(KID), Cmd(op="adjust_total", minutes=15).to_json())
    assert state(bus)["limits"]["play_week"]["allowance_s"] == 7200


def test_play_never_more_than_total_on_the_same_host(env):
    """An over-counted play report (old agent) is capped by that host's total use."""
    bus, *_ = env
    set_play(bus, weekly=120, daily=60)
    play_report(bus, "pc1", 80000, play_day_s=76000, total_s=3600)
    play_report(bus, "pc2", 600, total_s=600)
    st = state(bus)
    assert st["limits"]["play_week"]["remaining_s"] == 7200 - 3600 - 600
    assert st["play_today_s"] == 3600 + 600
    assert st["limits"]["play_day"]["remaining_s"] == 0


def test_play_cap_per_host_not_across_hosts(env):
    """Total use on one PC does not make room for play counted on another."""
    bus, *_ = env
    set_play(bus, weekly=120)
    play_report(bus, "pc1", 0, total_s=5000)
    play_report(bus, "pc2", 3000, total_s=1000)
    assert state(bus)["limits"]["play_week"]["remaining_s"] == 7200 - 1000


def test_play_over_count_of_an_earlier_day_removed_from_week(env):
    """A day where play exceeded total (old agent) only keeps that day's total in the week."""
    bus, store, clock, _ = env
    set_play(bus, weekly=120)
    # Monday: 1000 s total, 1000 s play; the agent's day report then claims 5000 s play
    play_report(bus, "pc1", 1000, total_s=1000)
    store.record_play_daily(KID, "2026-11-16", "pc1", 5000)  # stored over-count of Monday
    clock.set(clock.now() + timedelta(days=1))  # Tuesday: 3000 s total, week play report 6000 s
    u = Usage(week="2026-W47", total_s=4000, day="2026-11-17", total_day_s=3000,
              play_s=6000, play_day_s=1000)
    bus.publish(topics.usage("pc1", KID), u.to_json(), retain=True)
    # week play 6000 - Monday's excess (5000 - 1000) = 2000; within the week total 4000
    assert state(bus)["limits"]["play_week"]["remaining_s"] == 7200 - 2000


def test_play_ledger_restored_after_restart(env, tmp_path):
    bus, store, clock, svc = env
    set_play(bus, weekly=120)
    play_report(bus, "pc1", 1800)
    bus2 = InMemoryBus()
    svc2 = BudgetService(bus2, store, clock)
    svc2.start()
    r = Remaining.from_json(bus2.retained[topics.remaining(KID)])
    assert r.play_s == 5400 and r.play_limited


def test_play_settings_validation(env):
    bus, store, *_ = env
    bus.publish(discovery.set_topic(KID, "weekly_play_min"), "99999")
    assert store.get_setting(KID, "weekly_play_min") == "10080"
    bus.publish(discovery.set_topic(KID, "daily_play_min"), "-5")
    assert store.get_setting(KID, "daily_play_min") == "0"
    bus.publish(discovery.set_topic(KID, "daily_play_min"), "abc")
    assert store.get_setting(KID, "daily_play_min") == "0"
    bus.publish(discovery.set_topic(KID, "play_limit_active"), "maybe")
    assert store.get_setting(KID, "play_limit_active") is None


def test_play_entities():
    by_id = {p["unique_id"]: p for _, p in discovery.entities(KID)}
    sw = by_id["tk_kid-a_play_limit_active"]
    assert sw["name"] == "Weekly play limit active" and "play_week_limited" in sw["value_template"]
    assert sw["command_topic"] == discovery.set_topic(KID, "play_limit_active")
    assert by_id["tk_kid-a_daily_play_active"]["command_topic"] == discovery.set_topic(KID, "daily_play_active")
    w = by_id["tk_kid-a_weekly_play_budget"]
    assert (w["step"], w["max"]) == (15, 10080)
    assert w["command_topic"] == discovery.set_topic(KID, "weekly_play_min")
    d = by_id["tk_kid-a_daily_play_limit"]
    assert (d["step"], d["max"]) == (5, 1440)
    assert d["command_topic"] == discovery.set_topic(KID, "daily_play_min")
    assert by_id["tk_kid-a_play_today"]["unit_of_measurement"] == "min"
    assert "play_limited" in by_id["tk_kid-a_remaining_play"]["value_template"]
    for uid, key in (("tk_kid-a_play_week_left_pct", "play_week"), ("tk_kid-a_play_today_left_pct", "play_day")):
        p = by_id[uid]
        assert f"limits.{key}" in p["value_template"]
        assert p["json_attributes_topic"] == discovery.state_topic(KID)
        assert "none" in p["json_attributes_template"]
    assert Cmd.from_json(by_id["tk_kid-a_play_plus_15"]["payload_press"]) == Cmd(op="adjust_play", minutes=15)
    assert Cmd.from_json(by_id["tk_kid-a_play_minus_15"]["payload_press"]) == Cmd(op="adjust_play", minutes=-15)


# --- revisions, apply feedback and presence -------------------------------------

def presence(bus, host, count=1, locked=0, st="active", kind="wayland", connect="", kid=KID, playing=""):
    s = Sessions(count, locked, state=st, kind=kind, connect=connect, playing=playing)
    bus.publish(topics.sessions(host, kid), s.to_json(), retain=True)


def ack(bus, host, rev, kid=KID):
    bus.publish(topics.applied(host, kid), Applied(rev=rev).to_json(), retain=True)


def test_rev_increments_on_accepted_input_only(env):
    bus, store, *_ = env
    assert remaining(bus).rev == 0 and state(bus)["rev"] == 0
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "300")
    assert remaining(bus).rev == 1 and store.get_setting(KID, "rev") == "1"
    bus.publish(discovery.set_topic(KID, "limit_active"), "maybe")  # rejected
    assert remaining(bus).rev == 1
    bus.publish(discovery.set_topic(KID, "unknown_key"), "1")
    assert remaining(bus).rev == 1
    bus.publish(topics.cmd(KID), Cmd(op="adjust_total", minutes=15).to_json())
    assert remaining(bus).rev == 2
    bus.publish(topics.cmd(KID), Cmd(op="adjust_play", minutes=15).to_json())
    assert remaining(bus).rev == 3
    report(bus, "pc1", 600)
    bus.publish(topics.cmd(KID), Cmd(op="logout").to_json())
    bus.publish(topics.cmd(KID), Cmd(op="end_inactive").to_json())
    presence(bus, "pc1")
    ack(bus, "pc1", 3)
    assert remaining(bus).rev == 3 and state(bus)["rev"] == 3
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "300")  # same value: still parent input
    assert remaining(bus).rev == 4


def test_settings_carry_rev(env):
    bus, store, *_ = env
    bus.publish(discovery.set_topic(KID, "daily_total_min"), "60")
    bus.publish(discovery.set_topic(KID, "time_up_action"), "suspend")
    assert Settings.from_json(bus.retained[topics.settings(KID)]) == Settings(time_up_action="suspend", rev=2)
    assert remaining(bus).rev == 2


def test_rev_survives_restart(env):
    bus, store, clock, _ = env
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "300")
    bus2 = InMemoryBus()
    BudgetService(bus2, store, clock).start()
    assert remaining(bus2).rev == 1
    assert Settings.from_json(bus2.retained[topics.settings(KID)]).rev == 1


def test_applying_until_session_host_acks(env):
    bus, store, *_ = env
    report(bus, "pc1", 60)
    presence(bus, "pc1")
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "300")
    ack(bus, "pc1", 1)
    assert state(bus)["applying"] is False
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "200")
    assert state(bus)["applying"] is True
    ack(bus, "pc1", 2)
    assert state(bus)["applying"] is False


def test_applying_off_when_host_goes_offline(env):
    bus, *_ = env
    report(bus, "pc1", 60)
    presence(bus, "pc1")
    ack(bus, "pc1", 0)
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "200")
    assert state(bus)["applying"] is True
    bus.publish("timekpr/pc1/status", "offline", retain=True)
    assert state(bus)["applying"] is False


def test_applying_off_when_kid_logs_out(env):
    bus, *_ = env
    report(bus, "pc1", 60)
    presence(bus, "pc1")
    ack(bus, "pc1", 0)
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "200")
    assert state(bus)["applying"] is True
    presence(bus, "pc1", count=0, st="none", kind="none")
    assert state(bus)["applying"] is False


def test_host_that_never_acked_is_not_waited_for(env):
    bus, *_ = env
    report(bus, "pc1", 60)
    presence(bus, "pc1")  # old agent: no acks
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "200")
    assert state(bus)["applying"] is False


def test_applying_times_out_via_tick(env, caplog):
    bus, store, clock, svc = env
    report(bus, "pc1", 60)
    presence(bus, "pc1")
    ack(bus, "pc1", 0)
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "200")
    clock.set(MONDAY + timedelta(seconds=119))
    svc.tick()
    assert state(bus)["applying"] is True
    caplog.set_level("INFO", logger="tk_budget.service")
    clock.set(MONDAY + timedelta(seconds=121))
    svc.tick()
    assert state(bus)["applying"] is False
    svc.tick()
    late = [r for r in caplog.records if "pc1" in r.getMessage() and "applied" in r.getMessage()]
    assert len(late) == 1


def test_no_applying_after_restart(env):
    bus, store, clock, _ = env
    report(bus, "pc1", 60)
    presence(bus, "pc1")
    ack(bus, "pc1", 0)
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "200")
    assert state(bus)["applying"] is True
    bus2 = InMemoryBus()
    bus2.retained.update(bus.retained)
    BudgetService(bus2, store, clock).start()
    assert state(bus2)["applying"] is False


def test_where_and_presence_for_two_hosts(env):
    bus, *_ = env
    report(bus, "pc1", 60)
    presence(bus, "pc2", locked=1, st="locked", kind="x11", connect="vnc://pc2.lan:5900")
    presence(bus, "pc1", st="active", kind="wayland", connect="rdp://full%20address=s:pc1.lan")
    presence(bus, "pc3", count=0, st="none", kind="none")
    st = state(bus)
    assert st["where"] == [
        {"host": "pc1", "state": "active", "kind": "wayland", "connect": "rdp://full%20address=s:pc1.lan",
         "link": "/connect/kid-a/pc1", "playing": "",
         "window": "", "window_app": ""},
        {"host": "pc2", "state": "locked", "kind": "x11", "connect": "vnc://pc2.lan:5900",
         "link": "/connect/kid-a/pc2", "playing": "",
         "window": "", "window_app": ""},
    ]
    assert st["presence"] == "pc1: active (Wayland) · pc2: locked (X11)"


def test_presence_without_connect_and_text_session(env):
    bus, *_ = env
    report(bus, "pc1", 60)
    presence(bus, "pc1", st="away", kind="tty")
    st = state(bus)
    assert st["where"][0]["link"] == "" and st["where"][0]["connect"] == ""
    assert st["presence"] == "pc1: away (Text)"


def test_presence_not_logged_in(env):
    bus, *_ = env
    assert state(bus)["where"] == [] and state(bus)["presence"] == "not logged in"
    report(bus, "pc1", 60)
    presence(bus, "pc1", connect="vnc://pc1.lan")
    bus.publish("timekpr/pc1/status", "offline", retain=True)
    assert state(bus)["where"] == [] and state(bus)["presence"] == "not logged in"


def test_connect_url(env):
    bus, store, clock, svc = env
    report(bus, "pc1", 60)
    presence(bus, "pc1", connect="vnc://pc1.lan:5900")
    presence(bus, "pc2", count=0, st="none", kind="none", connect="vnc://pc2.lan")
    assert svc.connect_url(KID, "pc1") == "vnc://pc1.lan:5900"
    assert svc.connect_url(KID, "pc2") is None
    assert svc.connect_url(KID, "nope") is None
    assert svc.connect_url("kid-z", "pc1") is None
    bus.publish("timekpr/pc1/status", "offline", retain=True)
    assert svc.connect_url(KID, "pc1") is None


def test_where_without_links_when_remote_off(tmp_path):
    bus, _ = start_with(tmp_path)
    report(bus, "pc1", 60)
    presence(bus, "pc1", connect="rdp://full%20address=s:pc1.lan")
    where = state(bus)["where"]
    assert where[0]["host"] == "pc1" and where[0]["connect"] == "" and where[0]["link"] == ""


def test_connect_url_none_when_remote_off(tmp_path):
    bus, svc = start_with(tmp_path)
    report(bus, "pc1", 60)
    presence(bus, "pc1", connect="vnc://pc1.lan:5900")
    assert svc.connect_url(KID, "pc1") is None


def test_malformed_ack_ignored(env):
    bus, *_ = env
    report(bus, "pc1", 60)
    presence(bus, "pc1")
    bus.publish(topics.applied("pc1", KID), "garbage", retain=True)
    bus.publish(discovery.set_topic(KID, "weekly_total_min"), "200")
    assert state(bus)["applying"] is False


def test_playing_over_hosts(env):
    bus, *_ = env
    report(bus, "pc1", 60)
    assert state(bus)["playing"] == "none" and state(bus)["playing_by_host"] == {}
    presence(bus, "pc1", playing="java")
    presence(bus, "pc2", playing="Factorio, java")
    presence(bus, "pc3", count=0, st="none", kind="none", playing="stale")
    st = state(bus)
    assert st["playing"] == "Factorio, java"
    assert st["playing_by_host"] == {"pc1": "java", "pc2": "Factorio, java"}
    assert [w["playing"] for w in st["where"]] == ["java", "Factorio, java"]
    bus.publish("timekpr/pc2/status", "offline", retain=True)
    assert state(bus)["playing"] == "java"


def test_playing_entity():
    by_id = {p["unique_id"]: (t, p) for t, p in discovery.entities(KID)}
    t, p = by_id["tk_kid-a_playing"]
    assert t == "homeassistant/sensor/tk_kid-a/playing/config"
    assert p["name"] == "Playing" and p["icon"] == "mdi:gamepad-square"
    assert "value_json.playing" in p["value_template"] and "255" in p["value_template"]
    assert p["json_attributes_topic"] == discovery.state_topic(KID)
    assert "playing_by_host" in p["json_attributes_template"]


def test_presence_entities():
    by_id = {p["unique_id"]: (t, p) for t, p in discovery.entities(KID)}
    t, a = by_id["tk_kid-a_applying"]
    assert t == "homeassistant/binary_sensor/tk_kid-a/applying/config"
    assert a["name"] == "Applying" and a["icon"] == "mdi:timer-sand"
    assert (a["payload_on"], a["payload_off"]) == ("ON", "OFF")
    assert "value_json.applying" in a["value_template"]
    assert a["state_topic"] == discovery.state_topic(KID)
    _, p = by_id["tk_kid-a_presence"]
    assert "value_json.presence" in p["value_template"] and "255" in p["value_template"]
    assert p["json_attributes_topic"] == discovery.state_topic(KID)
    assert "where" in p["json_attributes_template"]


# --- weekly limit off for this week -----------------------------------------------------------

def pause_week(bus, on="ON"):
    bus.publish(discovery.set_topic(KID, "week_paused"), on)


def test_week_paused_lifts_only_the_weekly_limit(env):
    bus, *_ = env
    report(bus, "pc1", 36000, day_s=0)  # week used up
    assert remaining(bus).total_s == 0 and remaining(bus).limited
    rev = state(bus)["rev"]
    pause_week(bus)
    r = remaining(bus)
    assert (r.limited, r.total_s) == (False, 0)
    st = state(bus)
    assert st["week_paused"] is True and st["week_limited"] is True  # the weekly switch stays on
    assert st["limits"]["week"]["on"] is False and st["rev"] == rev + 1


def test_week_paused_other_limits_still_bind(env):
    bus, *_ = env
    set_daily(bus, 60)
    report(bus, "pc1", 36000, day_s=600)
    pause_week(bus)
    r = remaining(bus)
    assert (r.limited, r.total_s) == (True, 3000)


def test_week_paused_ends_with_the_week(env):
    bus, store, clock, svc = env
    report(bus, "pc1", 36000, day_s=0)
    pause_week(bus)
    assert not remaining(bus).limited
    clock.set(clock.now() + timedelta(days=6, hours=13))  # Sunday 23:00: still this week
    svc.tick()
    assert not remaining(bus).limited and state(bus)["week_paused"] is True
    clock.set(clock.now() + timedelta(hours=2))  # Monday 01:00: a new week, a new budget
    svc.tick()
    r = remaining(bus)
    assert r.limited and r.total_s == 36000
    assert state(bus)["week_paused"] is False


def test_week_paused_off_again(env):
    bus, *_ = env
    report(bus, "pc1", 36000, day_s=0)
    pause_week(bus)
    pause_week(bus, "OFF")
    assert remaining(bus).limited and remaining(bus).total_s == 0
    assert state(bus)["week_paused"] is False


def test_week_paused_bad_payload_ignored(env):
    bus, *_ = env
    rev = state(bus)["rev"]
    pause_week(bus, "maybe")
    assert state(bus)["week_paused"] is False and state(bus)["rev"] == rev


def test_week_paused_entity():
    by_id = {p["unique_id"]: (t, p) for t, p in discovery.entities(KID)}
    t, p = by_id["tk_kid-a_week_paused"]
    assert t == "homeassistant/switch/tk_kid-a/week_paused/config"
    assert p["name"] == "Weekly limit off this week" and p["icon"] == "mdi:calendar-remove"
    assert p["command_topic"] == discovery.set_topic(KID, "week_paused")
    assert (p["payload_on"], p["payload_off"]) == ("ON", "OFF")
    assert "value_json.week_paused" in p["value_template"]


# --- weekly play limit off for this week --------------------------------------------------------

def pause_play_week(bus, on="ON"):
    bus.publish(discovery.set_topic(KID, "play_week_paused"), on)


def test_play_week_paused_lifts_only_the_weekly_play_limit(env):
    bus, *_ = env
    set_play(bus, weekly=60, daily=120)
    play_report(bus, "pc1", 3600, play_day_s=600, total_s=3600)
    assert remaining(bus).play_s == 0
    rev = state(bus)["rev"]
    pause_play_week(bus)
    r = remaining(bus)
    assert r.play_limited and r.play_s == 7200 - 600  # the daily play limit still binds
    st = state(bus)
    assert st["play_week_paused"] is True and st["play_week_limited"] is True
    assert st["limits"]["play_week"]["on"] is False and st["rev"] == rev + 1
    assert r.limited and r.total_s == 36000 - 3600  # the total is untouched


def test_play_week_paused_only_limit_means_unlimited_play(env):
    bus, *_ = env
    set_play(bus, weekly=60)
    play_report(bus, "pc1", 3600)
    pause_play_week(bus)
    assert (remaining(bus).play_limited, remaining(bus).play_s) == (False, 0)


def test_play_week_paused_ends_with_the_week(env):
    bus, store, clock, svc = env
    set_play(bus, weekly=60)
    play_report(bus, "pc1", 3600)
    pause_play_week(bus)
    assert not remaining(bus).play_limited
    clock.set(clock.now() + timedelta(days=7))
    svc.tick()
    r = remaining(bus)
    assert r.play_limited and r.play_s == 3600
    assert state(bus)["play_week_paused"] is False


def test_play_week_paused_off_again_and_bad_payload(env):
    bus, *_ = env
    set_play(bus, weekly=60)
    play_report(bus, "pc1", 3600)
    pause_play_week(bus)
    pause_play_week(bus, "OFF")
    assert remaining(bus).play_limited and remaining(bus).play_s == 0
    rev = state(bus)["rev"]
    pause_play_week(bus, "maybe")
    assert state(bus)["play_week_paused"] is False and state(bus)["rev"] == rev


def test_play_week_paused_entity():
    by_id = {p["unique_id"]: (t, p) for t, p in discovery.entities(KID)}
    t, p = by_id["tk_kid-a_play_week_paused"]
    assert t == "homeassistant/switch/tk_kid-a/play_week_paused/config"
    assert p["name"] == "Weekly play limit off this week" and p["icon"] == "mdi:gamepad-variant-outline"
    assert p["command_topic"] == discovery.set_topic(KID, "play_week_paused")
    assert "value_json.play_week_paused" in p["value_template"]


# --- one three-way control per weekly limit -----------------------------------------------------

@pytest.mark.parametrize("mode_key, switch_key, paused_key, state_on, state_paused", [
    ("week_mode", "limit_active", "week_paused", "week_limited", "week_paused"),
    ("play_week_mode", "play_limit_active", "play_week_paused", "play_week_limited", "play_week_paused"),
])
def test_week_mode_sets_switch_and_pause(env, mode_key, switch_key, paused_key, state_on, state_paused):
    bus, *_ = env
    set_mode = lambda v: bus.publish(discovery.set_topic(KID, mode_key), v)  # noqa: E731
    set_mode("off")
    assert (state(bus)[state_on], state(bus)[state_paused]) == (False, False)
    set_mode("off this week")
    assert (state(bus)[state_on], state(bus)[state_paused]) == (True, True)
    set_mode("on")
    assert (state(bus)[state_on], state(bus)[state_paused]) == (True, False)
    rev = state(bus)["rev"]
    set_mode("sometimes")
    assert state(bus)["rev"] == rev


def test_week_mode_blocks_and_lifts_the_limit(env):
    bus, *_ = env
    report(bus, "pc1", 36000, day_s=0)
    bus.publish(discovery.set_topic(KID, "week_mode"), "off this week")
    assert not remaining(bus).limited
    bus.publish(discovery.set_topic(KID, "week_mode"), "on")
    assert remaining(bus).limited and remaining(bus).total_s == 0


def test_week_mode_entities():
    by_id = {p["unique_id"]: (t, p) for t, p in discovery.entities(KID)}
    for obj, name in (("week_mode", "Weekly limit"), ("play_week_mode", "Weekly play limit")):
        t, p = by_id[f"tk_kid-a_{obj}"]
        assert t == f"homeassistant/select/tk_kid-a/{obj}/config"
        assert p["name"] == name and p["options"] == ["on", "off this week", "off"]
        assert p["command_topic"] == discovery.set_topic(KID, obj)


# --- full link URLs from the add-on option ------------------------------------------------------

def test_link_with_base_url(tmp_path):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    svc = BudgetService(bus, store, FixedClock(MONDAY), link_base="http://homeassistant.local:8199",
                        features={"remote_connect": True})
    svc.start()
    report(bus, "pc1", 60)
    presence(bus, "pc1", connect="rdp://pc1.lan")
    presence(bus, "pc2", connect="")
    by_host = {w["host"]: w["link"] for w in state(bus)["where"]}
    assert by_host == {"pc1": "http://homeassistant.local:8199/connect/kid-a/pc1", "pc2": ""}


def test_play_adjust_also_raises_total(env):
    bus, store, clock, svc = env
    set_play(bus, weekly=60)
    report(bus, "pc1", 600 * 60)                      # weekly total used up
    bus.publish(topics.cmd(KID), Cmd(op="adjust_play", minutes=15).to_json())
    r = remaining(bus)
    assert (r.total_s, r.play_s) == (15 * 60, 15 * 60)
    bus.publish(topics.cmd(KID), Cmd(op="adjust_play", minutes=-15).to_json())
    assert remaining(bus).total_s == 0


def test_state_has_ready_made_status_texts(tmp_path):
    bus, store = InMemoryBus(), Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    store.set_setting(KID, "weekly_total_min", "600")
    store.set_setting(KID, "limit_active", "ON")
    BudgetService(bus, store, FixedClock(MONDAY), lang="de").start()
    report(bus, "pc1", 3600)
    presence(bus, "pc1")
    s = state(bus)
    assert s["limited_by"] == "Woche"
    assert s["presence_text"] == "pc1: aktiv (Wayland)"
    assert s["status"] == "540 min heute noch"
    assert s["status_bound"] == "begrenzt durch Woche"
    assert s["status_detail"] == "begrenzt durch Woche · Playtime läuft nicht · unbegrenzt"


def test_status_text_entities_discovered():
    by_id = {p["unique_id"]: p for _, p in discovery.entities(KID)}
    for obj in ("limited_by", "presence_text", "status"):
        p = by_id[f"tk_{KID}_{obj}"]
        assert p["state_topic"] == discovery.state_topic(KID) and obj in p["value_template"]
    assert "status_bound" in by_id[f"tk_{KID}_status"]["json_attributes_template"]


# --- screenshots -------------------------------------------------------------------------------------

def test_screenshot_entities_on_parents_device():
    ents = dict(discovery.screenshot_entities(KID, ["pc1", "pc2"]))
    by_eid = {p["default_entity_id"]: p for p in ents.values()}
    assert set(by_eid) == {"select.tk_kid_a_screenshot_host", "button.tk_kid_a_screenshot",
                           "image.tk_kid_a_screenshot", "sensor.tk_kid_a_screenshot_status"}
    for p in by_eid.values():
        assert p["device"]["identifiers"] == ["tk_budget_kid-a_parents"]
    sel = by_eid["select.tk_kid_a_screenshot_host"]
    assert sel["options"] == ["pc1", "pc2"] and sel["command_topic"] == discovery.set_topic(KID, "screenshot_host")
    assert sel["state_topic"] == topics.screenshot_status(KID)
    btn = by_eid["button.tk_kid_a_screenshot"]
    assert btn["command_topic"] == topics.cmd(KID) and Cmd.from_json(btn["payload_press"]).op == "screenshot"
    img = by_eid["image.tk_kid_a_screenshot"]
    assert img["image_topic"] == topics.screenshot_image(KID) and img["image_encoding"] == "b64"
    assert img["content_type"] == "image/jpeg" and img["unique_id"] == "tk_kid-a_screenshot_image"
    assert by_eid["sensor.tk_kid_a_screenshot_status"]["state_topic"] == topics.screenshot_status(KID)
    assert list(ents) == discovery.screenshot_topics(KID)
    assert "experimental" not in json.dumps(list(ents.items())).lower()
    assert dict(discovery.screenshot_entities(KID, []))[discovery.screenshot_topics(KID)[0]]["options"] == ["—"]


class Timers:
    def __init__(self):
        self.jobs = []

    def __call__(self, seconds, fn):
        self.jobs.append((seconds, fn))


def shot_env(tmp_path, lang="en", **features):
    tmp_path.mkdir(parents=True, exist_ok=True)
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    clock = FixedClock(MONDAY)
    timers = Timers()
    svc = BudgetService(bus, store, clock, lang=lang, features={"screenshot": True, **features}, timer=timers)
    svc.start()
    return bus, clock, svc, timers


def logged_in(bus, host="pc1", count=1, kind="wayland"):
    bus.publish(topics.status(host), "online", retain=True)
    bus.publish(topics.sessions(host, KID), Sessions(count=count, locked=0, state="active" if count else "none",
                                                     kind=kind).to_json(), retain=True)


def press(bus):
    bus.publish(topics.cmd(KID), Cmd(op="screenshot").to_json())


def takes(bus, host="pc1"):
    from tk_protocol.payloads import Screenshot
    return [(Screenshot.from_json(p), r) for t, p, r in bus.published if t == topics.screenshot_take(host, KID)]


def status_texts(bus):
    return [json.loads(p)["text"] for t, p, r in bus.published if t == topics.screenshot_status(KID)]


def answer(bus, ts, ok=True, reason="", image="aGk=", host="pc1"):
    from tk_protocol.payloads import ScreenshotResult
    bus.publish(topics.screenshot(host, KID), ScreenshotResult(ts=ts, ok=ok, reason=reason, image=image).to_json())


def test_screenshot_off_clears_entities_and_ignores_press(tmp_path):
    bus, _ = start_with(tmp_path)
    for topic in discovery.screenshot_topics(KID):
        assert (topic, "", True) in bus.published and topic not in bus.retained
    logged_in(bus)
    press(bus)
    assert takes(bus) == []


def test_screenshot_select_follows_the_hosts(tmp_path):
    bus, clock, svc, timers = shot_env(tmp_path)
    sel = discovery.screenshot_topics(KID)[0]
    assert json.loads(bus.retained[sel])["options"] == ["—"]
    logged_in(bus, "pc2")
    logged_in(bus, "pc1")
    assert json.loads(bus.retained[sel])["options"] == ["pc1", "pc2"]


def test_screenshot_request(tmp_path):
    bus, clock, svc, timers = shot_env(tmp_path)
    logged_in(bus)
    press(bus)
    [(req, retained)] = takes(bus)
    assert retained is False and topics.screenshot_take("pc1", KID) not in bus.retained
    assert req.ts == "2026-11-16T10:00:00" and req.notify == "A parent took a screenshot of your screen."
    assert status_texts(bus)[-1] == "waiting for pc1 …"
    assert [s for s, _ in timers.jobs] == [15]


def test_screenshot_notify_off_and_german(tmp_path):
    bus, *_ = shot_env(tmp_path / "a", screenshot_notify_kid=False)
    logged_in(bus)
    press(bus)
    assert takes(bus)[0][0].notify == ""
    bus, *_ = shot_env(tmp_path / "b", lang="de")
    logged_in(bus)
    press(bus)
    assert takes(bus)[0][0].notify == "Ein Elternteil hat ein Bildschirmfoto deines Bildschirms gemacht."
    assert status_texts(bus)[-1] == "warte auf pc1 …"


@pytest.mark.parametrize("count,kind,offline", [(0, "none", False), (1, "tty", False), (1, "wayland", True)])
def test_screenshot_not_logged_in(tmp_path, count, kind, offline):
    bus, *_ = shot_env(tmp_path)
    logged_in(bus, count=count, kind=kind)
    if offline:
        bus.publish(topics.status("pc1"), "offline", retain=True)
    press(bus)
    assert takes(bus) == [] and status_texts(bus)[-1] == "pc1: not logged in"


def test_screenshot_without_any_host(tmp_path):
    bus, *_ = shot_env(tmp_path)
    press(bus)
    assert takes(bus) == [] and status_texts(bus)[-1] == "no PC known yet"


def test_screenshot_rate_limit(tmp_path):
    bus, clock, svc, timers = shot_env(tmp_path)
    logged_in(bus)
    press(bus)
    clock.set(MONDAY + timedelta(seconds=5))
    press(bus)
    assert len(takes(bus)) == 1 and status_texts(bus)[-1] == "pc1: please wait"
    clock.set(MONDAY + timedelta(seconds=11))
    press(bus)
    assert len(takes(bus)) == 2


def test_screenshot_no_answer(tmp_path):
    bus, clock, svc, timers = shot_env(tmp_path)
    logged_in(bus)
    press(bus)
    timers.jobs[-1][1]()
    assert status_texts(bus)[-1] == "pc1: no answer"


def test_screenshot_result_forwarded_not_retained(tmp_path):
    bus, clock, svc, timers = shot_env(tmp_path)
    logged_in(bus)
    press(bus)
    answer(bus, "2026-11-16T09:59:00")  # an older request: ignored
    assert not [t for t, *_ in bus.published if t == topics.screenshot_image(KID)]
    answer(bus, "2026-11-16T10:00:00")
    assert (topics.screenshot_image(KID), "aGk=", False) in bus.published
    assert topics.screenshot_image(KID) not in bus.retained
    assert status_texts(bus)[-1] == "pc1 · 10:00"
    timers.jobs[-1][1]()  # the timeout after the answer changes nothing
    assert status_texts(bus)[-1] == "pc1 · 10:00"


@pytest.mark.parametrize("reason,text", [("locked", "pc1: screen locked"), ("no_session", "pc1: not logged in"),
                                         ("unsupported_desktop", "pc1: not possible on this desktop"),
                                         ("tool_missing", "pc1: screenshot tool missing"), ("failed", "pc1: failed")])
def test_screenshot_reasons(tmp_path, reason, text):
    bus, clock, svc, timers = shot_env(tmp_path)
    logged_in(bus)
    press(bus)
    answer(bus, "2026-11-16T10:00:00", ok=False, reason=reason, image="")
    assert status_texts(bus)[-1] == text
    assert not [t for t, *_ in bus.published if t == topics.screenshot_image(KID)]


def test_screenshot_host_chosen_by_select(tmp_path):
    bus, *_ = shot_env(tmp_path)
    logged_in(bus, "pc1")
    logged_in(bus, "pc2")
    bus.publish(discovery.set_topic(KID, "screenshot_host"), "pc2")
    bus.publish(discovery.set_topic(KID, "screenshot_host"), "pc9")  # unknown: ignored
    press(bus)
    assert takes(bus, "pc1") == [] and len(takes(bus, "pc2")) == 1


def test_screenshot_of_a_locked_screen_is_asked_for(tmp_path):
    bus, *_ = shot_env(tmp_path)
    bus.publish(topics.status("pc1"), "online", retain=True)
    bus.publish(topics.sessions("pc1", KID), Sessions(count=1, locked=1, state="locked", kind="wayland").to_json(),
                retain=True)
    press(bus)
    assert len(takes(bus)) == 1  # the agent answers "locked"


# --- switch "On dashboard" -------------------------------------------------------------------------

def dash_env(tmp_path, dashboard_kids=(KID,)):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    svc = BudgetService(bus, store, FixedClock(MONDAY), dashboard_kids=dashboard_kids)
    changes = []
    svc.set_dashboard_listener(lambda: changes.append(1))
    svc.start()
    return bus, store, svc, changes


def test_dashboard_switch_on_the_parents_device(tmp_path):
    bus, _, svc, _ = dash_env(tmp_path)
    cfg = json.loads(bus.retained[f"homeassistant/switch/tk_{KID}/{discovery.DASHBOARD_KEY}/config"])
    assert cfg["name"] == "On dashboard" and cfg["device"]["identifiers"] == [f"tk_budget_{KID}_parents"]
    assert cfg["state_topic"] == f"timekpr/{KID}/on_dashboard"
    assert cfg["command_topic"] == f"timekpr/{KID}/set/on_dashboard"
    assert bus.retained[f"timekpr/{KID}/on_dashboard"] == "ON"  # listed in dashboard_kids
    assert svc.dashboard_kids() == [KID]


def test_new_kid_starts_off_the_dashboard(tmp_path):
    bus, _, svc, _ = dash_env(tmp_path)
    report(bus, "pc1", 60, kid="kid-new")
    assert bus.retained["timekpr/kid-new/on_dashboard"] == "OFF"
    assert svc.dashboard_kids() == [KID]


def test_dashboard_switch_turns_on_and_off_without_the_agents(tmp_path):
    bus, store, svc, changes = dash_env(tmp_path, dashboard_kids=())
    rev = store.get_setting(KID, "rev")
    bus.publish(discovery.set_topic(KID, discovery.DASHBOARD_KEY), "ON")
    assert bus.retained[f"timekpr/{KID}/on_dashboard"] == "ON" and svc.dashboard_kids() == [KID]
    assert changes == [1]
    bus.publish(discovery.set_topic(KID, discovery.DASHBOARD_KEY), "OFF")
    assert svc.dashboard_kids() == [] and changes == [1, 1] and svc.dashboard_kids_off() == [KID]
    bus.publish(discovery.set_topic(KID, discovery.DASHBOARD_KEY), "maybe")
    assert svc.dashboard_kids() == [] and changes == [1, 1]
    assert store.get_setting(KID, "rev") == rev  # nothing for the agents


def test_dashboard_option_only_sets_the_first_value(tmp_path):
    bus, store, svc, _ = dash_env(tmp_path)
    bus.publish(discovery.set_topic(KID, discovery.DASHBOARD_KEY), "OFF")
    svc2 = BudgetService(InMemoryBus(), store, FixedClock(MONDAY), dashboard_kids=(KID,))
    svc2.start()  # a restart with the kid still in dashboard_kids
    assert svc2.dashboard_kids() == []


def test_usage_beyond_the_time_passed_is_capped(env, caplog):
    """A PC can report at most the time passed today / this week (plus clock skew): more is a
    counting error, and kept by MAX it would lock the kid out until the day or week ends."""
    bus, store, clock, svc = env
    skew = BudgetService.CLOCK_SKEW_S
    report(bus, "pc1", 400000, day_s=286200)  # Monday 10:00: 36000 s of day and week have passed
    assert store.daily_totals(KID, "2026-11-16") == {"pc1": 36000 + skew}
    assert remaining(bus).total_s == 0  # the week total is capped the same way
    assert "pc1" in caplog.text and "286200" in caplog.text


def test_usage_of_a_past_day_is_capped_at_one_day(env):
    bus, store, clock, svc = env
    clock.set(datetime(2026, 11, 17, 0, 5))
    report(bus, "pc1", 90000, day="2026-11-16", day_s=90000)  # late report of Monday
    assert store.daily_totals(KID, "2026-11-16") == {"pc1": 86400}


def test_agent_versions_on_the_parents_device(env):
    bus, store, clock, svc = env
    topic, cfg = discovery.agents_entity(KID)
    assert json.loads(bus.retained[topic]) == cfg
    assert cfg["device"]["identifiers"] == [f"tk_budget_{KID}_parents"]
    assert cfg["entity_category"] == "diagnostic"
    report(bus, "pc1", 60)
    report(bus, "pc2", 60)
    bus.publish(topics.version("pc1"), "0.7.3", retain=True)
    st = json.loads(bus.retained[discovery.state_topic(KID)])
    assert st["agents"] == "pc1 0.7.3 · pc2 before 0.7.3"
    assert st["agents_by_host"] == {"pc1": "0.7.3", "pc2": None}


def test_dashboard_switch_carries_the_agent_versions(env):
    _, cfg = discovery.dashboard_entity(KID)
    assert cfg["json_attributes_topic"] == discovery.state_topic(KID)
    assert "value_json.agents" in cfg["json_attributes_template"]


def test_agent_versions_text_in_the_card_language(tmp_path):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    BudgetService(bus, store, FixedClock(MONDAY), lang="de").start()
    report(bus, "pc2", 60)
    assert json.loads(bus.retained[discovery.state_topic(KID)])["agents"] == "pc2 vor 0.7.3"


def test_agent_versions_only_for_pcs_the_kid_uses(env):
    """Every agent reports every timekpr account: only PCs with use this week or a session now count."""
    bus, store, clock, svc = env
    report(bus, "pc1", 60)                                    # used this week
    report(bus, "pc2", 0)                                     # account exists there, never used
    bus.publish(topics.sessions("pc3", KID), Sessions(0, 0).to_json(), retain=True)   # no session
    bus.publish(topics.sessions("pc4", KID), Sessions(1, 0, state="active").to_json(), retain=True)
    bus.publish(topics.sessions("pc5", KID), Sessions(1, 0, state="active").to_json(), retain=True)
    bus.publish(topics.status("pc5"), "offline", retain=True)  # a session reported before it went offline
    st = json.loads(bus.retained[discovery.state_topic(KID)])
    assert list(st["agents_by_host"]) == ["pc1", "pc4"]


def test_daily_limit_off_falls_back_to_the_week(env):
    bus, *_ = env
    set_daily(bus, 60)
    report(bus, "pc1", 1800, day_s=1800)
    assert remaining(bus).total_s == 1800
    rev = remaining(bus).rev
    set_daily(bus, None, on="OFF")
    r = remaining(bus)
    assert r.total_s == 36000 - 1800 and r.limited is True and r.rev > rev


def test_daily_limit_off_frees_a_daily_only_kid(env):
    bus, *_ = env
    bus.publish(discovery.set_topic(KID, "limit_active"), "OFF")
    set_daily(bus, 30)
    rev = remaining(bus).rev
    set_daily(bus, None, on="OFF")
    r = remaining(bus)
    assert r.limited is False and r.rev > rev


def test_limits_carry_this_weeks_adjustment(env):
    bus, *_ = env
    bus.publish(topics.cmd(KID), Cmd(op="adjust_total", minutes=15).to_json())
    bus.publish(topics.cmd(KID), Cmd(op="adjust_total", minutes=15).to_json())
    limits = json.loads(bus.retained[discovery.state_topic(KID)])["limits"]
    assert limits["week"]["adjust_s"] == 1800 and limits["week"]["allowance_s"] == 36000 + 1800
