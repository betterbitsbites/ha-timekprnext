from datetime import datetime, timedelta

import pytest

from tk_agent.meter import UsageMeter
from tk_protocol.clock import FixedClock

MON = datetime(2026, 11, 16, 10, 0)


@pytest.fixture
def clock():
    return FixedClock(MON)


@pytest.fixture
def state(tmp_path):
    return str(tmp_path / "kid-a.json")


def later(clock, seconds=120):
    """Let time pass: the meter never counts more than the time passed."""
    clock.set(clock.now() + timedelta(seconds=seconds))


def test_usage_is_last_written_minus_now(state, clock):
    m = UsageMeter(state, clock)
    m.wrote(3600)
    later(clock)
    assert m.observe(3500) == 100
    assert m.week_total_s("2026-W47") == 100
    assert m.day_total_s("2026-11-16") == 100


def test_external_increase_is_not_negative_usage(state, clock):
    m = UsageMeter(state, clock)
    m.wrote(3600)
    assert m.observe(4000) == 0
    assert m.week_total_s("2026-W47") == 0


def test_max_used_caps_counted_drop_and_moves_baseline(state, clock):
    m = UsageMeter(state, clock)
    m.wrote(80000)
    later(clock)
    assert m.observe(60, max_used=30) == 30  # a cut to 60 s: only 30 s were really used
    later(clock)
    assert m.observe(40, max_used=100) == 20  # the baseline moved to 60, not to 80000 - 30
    assert m.week_total_s("2026-W47") == 50


def test_observe_without_write_measures_from_previous_observation(state, clock):
    m = UsageMeter(state, clock)
    assert m.observe(5000) == 0  # first ever reading: nothing to compare with
    later(clock)
    assert m.observe(4900) == 100
    later(clock)
    assert m.observe(4850) == 50
    assert m.week_total_s("2026-W47") == 150


def test_restart_keeps_last_written_and_counters(state, clock):
    m = UsageMeter(state, clock)
    m.wrote(3600)
    later(clock)
    m.observe(3500)
    m.wrote(3000)
    later(clock)
    m2 = UsageMeter(state, clock)
    assert m2.week_total_s("2026-W47") == 100
    assert m2.day_total_s("2026-11-16") == 100
    assert m2.observe(2900) == 100
    assert m2.week_total_s("2026-W47") == 200


def test_new_day_resets_day_counter_but_not_week(state, clock):
    m = UsageMeter(state, clock)
    m.wrote(3600)
    later(clock, 600)
    m.observe(3000)  # 600 on Monday
    m.wrote(3000)
    clock.set(datetime(2026, 11, 17, 0, 0, 20))
    assert m.observe(86380) == 0  # timekpr reset at midnight: delta across midnight discarded
    assert m.day_total_s("2026-11-17") == 0
    assert m.day_total_s("2026-11-16") == 0  # only the current day is kept
    m.wrote(2400)
    later(clock)
    assert m.observe(2300) == 100
    assert m.day_total_s("2026-11-17") == 100
    assert m.week_total_s("2026-W47") == 700


def test_new_week_resets_week_counter(state, clock):
    clock.set(datetime(2026, 11, 22, 23, 57, 0))  # Sunday
    m = UsageMeter(state, clock)
    m.wrote(600)
    later(clock)
    m.observe(500)
    assert m.week_total_s("2026-W47") == 100
    clock.set(datetime(2026, 11, 23, 0, 0, 30))  # Monday
    m.observe(86370)
    m.wrote(1000)
    later(clock)
    assert m.observe(900) == 100
    assert m.week_total_s("2026-W48") == 100
    assert m.week_total_s("2026-W47") == 0


def test_counters_roll_over_without_observation(state, clock):
    m = UsageMeter(state, clock)
    m.wrote(3600)
    m.observe(3000)
    clock.set(datetime(2026, 11, 23, 9, 0))
    assert m.week_total_s("2026-W48") == 0
    assert m.day_total_s("2026-11-23") == 0


def test_seed_raises_counters_but_never_lowers(state, clock):
    m = UsageMeter(state, clock)
    m.wrote(3600)
    m.observe(3500)
    m.seed("2026-W47", 5000, "2026-11-16", 1200)
    assert m.week_total_s("2026-W47") == 5000
    assert m.day_total_s("2026-11-16") == 1200
    m.seed("2026-W47", 10, "2026-11-16", 10)
    assert m.week_total_s("2026-W47") == 5000
    m.seed("2026-W46", 99999, "2026-11-15", 99999)  # other week/day: ignored
    assert m.week_total_s("2026-W47") == 5000
    assert UsageMeter(state, clock).week_total_s("2026-W47") == 5000


def test_corrupt_state_starts_fresh(state, clock):
    with open(state, "w") as f:
        f.write("{not json")
    m = UsageMeter(state, clock)
    assert m.week_total_s("2026-W47") == 0
    assert m.observe(100) == 0


def test_state_file_written_atomically(state, clock, tmp_path):
    m = UsageMeter(state, clock)
    m.wrote(100)
    assert [p.name for p in tmp_path.iterdir()] == ["kid-a.json"]


def test_observe_without_count_moves_baseline_only(state, clock):
    m = UsageMeter(state, clock)
    m.wrote(3600)
    assert m.observe(3500, count=False) == 0
    assert m.week_total_s("2026-W47") == 0
    later(clock)
    assert m.observe(3450) == 50  # measured from the moved baseline
    later(clock)
    m2 = UsageMeter(state, clock)  # persisted
    assert m2.observe(3400) == 50


def test_drop_beyond_the_time_passed_is_not_usage(state, clock):
    """timekpr's time left falls at most 1:1 with the clock; a bigger drop (limits reset by the
    setup script, a timekpr restart, a stale read-back) is not usage."""
    from datetime import timedelta
    m = UsageMeter(state, clock)
    m.wrote(80000)
    clock.set(MON + timedelta(seconds=60))
    assert m.observe(3000) == 60 + UsageMeter.SLACK_S
    clock.set(MON + timedelta(seconds=90))
    assert m.observe(2970) == 30  # the baseline moved to 3000


def test_time_passed_counts_across_a_restart(state, clock):
    from datetime import timedelta
    UsageMeter(state, clock).wrote(7200)
    clock.set(MON + timedelta(hours=1))
    assert UsageMeter(state, clock).observe(3600) == 3600  # used while the agent was down


def test_state_from_older_agents_is_kept(state, clock):
    import json
    with open(state, "w") as f:
        json.dump({"baseline": 3600, "baseline_day": "2026-11-16", "week": "2026-W47", "week_total_s": 500,
                   "day": "2026-11-16", "day_total_s": 200}, f)
    m = UsageMeter(state, clock)
    assert m.week_total_s("2026-W47") == 500
    assert m.observe(3500) == 100  # no time of the last look known: not capped once
