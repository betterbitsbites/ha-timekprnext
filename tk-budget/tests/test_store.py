from tk_budget.store import Store


def test_settings_roundtrip(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    assert s.get_setting("kid-a", "weekly_total_min") is None
    assert s.get_setting("kid-a", "weekly_total_min", "0") == "0"
    s.set_setting("kid-a", "weekly_total_min", "600")
    s.set_setting("kid-a", "weekly_total_min", "300")
    assert s.get_setting("kid-a", "weekly_total_min") == "300"
    assert s.get_setting("kid-b", "weekly_total_min") is None


def test_adjustments_accumulate_per_week(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    assert s.get_adjustment_s("kid-a", "2026-W47") == 0
    assert s.add_adjustment_s("kid-a", "2026-W47", 900) == 900
    assert s.add_adjustment_s("kid-a", "2026-W47", -300) == 600
    assert s.get_adjustment_s("kid-a", "2026-W47") == 600
    assert s.get_adjustment_s("kid-a", "2026-W48") == 0
    assert s.get_adjustment_s("kid-b", "2026-W47") == 0


def test_daily_record_keeps_max(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    s.record_daily("kid-a", "2026-11-16", "pc1", 100)
    s.record_daily("kid-a", "2026-11-16", "pc1", 50)
    s.record_daily("kid-a", "2026-11-16", "pc2", 70)
    assert s.daily_totals("kid-a", "2026-11-16") == {"pc1": 100, "pc2": 70}
    assert s.daily_totals("kid-a", "2026-11-17") == {}


def test_usage_keeps_max(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    s.save_usage("kid-a", "pc1", "2026-W47", 3600)
    s.save_usage("kid-a", "pc1", "2026-W47", 100)
    assert s.load_usage() == [("kid-a", "pc1", "2026-W47", 3600)]


def test_data_survives_reopen(tmp_path):
    path = str(tmp_path / "db.sqlite")
    s = Store(path)
    s.set_setting("kid-a", "time_up_action", "lock")
    s.add_adjustment_s("kid-a", "2026-W47", 900)
    s.record_daily("kid-a", "2026-11-16", "pc1", 1200)
    s.save_usage("kid-a", "pc1", "2026-W47", 3600)
    s.close()

    s2 = Store(path)
    assert s2.get_setting("kid-a", "time_up_action") == "lock"
    assert s2.get_adjustment_s("kid-a", "2026-W47") == 900
    assert s2.daily_totals("kid-a", "2026-11-16") == {"pc1": 1200}
    assert s2.load_usage() == [("kid-a", "pc1", "2026-W47", 3600)]


def test_add_kid_reports_new_once(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    assert s.add_kid("kid-b") is True
    assert s.add_kid("kid-b") is False
    assert s.add_kid("kid-a") is True
    assert s.kids() == ["kid-a", "kid-b"]


def test_day_adjustments_accumulate_per_day(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    assert s.add_day_adjustment_s("k", "2026-11-16", 900) == 900
    assert s.add_day_adjustment_s("k", "2026-11-16", 900) == 1800
    assert s.get_day_adjustment_s("k", "2026-11-16") == 1800
    assert s.get_day_adjustment_s("k", "2026-11-17") == 0


def test_play_usage_keeps_max_and_loads(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    s.save_play_usage("kid-a", "pc1", "2026-W47", 100)
    s.save_play_usage("kid-a", "pc1", "2026-W47", 50)
    s.save_play_usage("kid-a", "pc2", "2026-W47", 70)
    assert s.load_play_usage() == [("kid-a", "pc1", "2026-W47", 100), ("kid-a", "pc2", "2026-W47", 70)]
    assert s.load_usage() == []


def test_play_daily_keeps_max(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    s.record_play_daily("kid-a", "2026-11-16", "pc1", 100)
    s.record_play_daily("kid-a", "2026-11-16", "pc1", 50)
    s.record_play_daily("kid-a", "2026-11-16", "pc2", 70)
    assert s.play_daily_totals("kid-a", "2026-11-16") == {"pc1": 100, "pc2": 70}
    assert s.play_daily_totals("kid-a", "2026-11-17") == {}
    assert s.daily_totals("kid-a", "2026-11-16") == {}


def test_play_adjustments_accumulate(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    assert s.get_play_adjustment_s("kid-a", "2026-W47") == 0
    assert s.add_play_adjustment_s("kid-a", "2026-W47", 900) == 900
    assert s.add_play_adjustment_s("kid-a", "2026-W47", -300) == 600
    assert s.get_play_adjustment_s("kid-a", "2026-W48") == 0
    assert s.get_adjustment_s("kid-a", "2026-W47") == 0
    assert s.get_play_day_adjustment_s("kid-a", "2026-11-16") == 0
    assert s.add_play_day_adjustment_s("kid-a", "2026-11-16", 900) == 900
    assert s.add_play_day_adjustment_s("kid-a", "2026-11-16", -100) == 800
    assert s.get_day_adjustment_s("kid-a", "2026-11-16") == 0


# --- bonus account, requests, learning, markers ----------------------------------------------------

def test_bookings_and_balance(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    assert s.bonus_balance_s("kid-a") == 0
    s.add_booking("kid-a", "2026-11-16T10:00:00", 30 * 60, "credit", "helped", "Parent A")
    s.add_booking("kid-a", "2026-11-16T11:00:00", -20 * 60, "redeem", "", "Parent A")
    assert s.bonus_balance_s("kid-a") == 600
    assert s.bonus_balance_s("kid-b") == 0
    b = s.bookings("kid-a", 5)
    assert [x["kind"] for x in b] == ["redeem", "credit"]
    assert b[1] == {"ts": "2026-11-16T10:00:00", "delta_min": 30, "kind": "credit", "reason": "helped",
                    "by": "Parent A"}


def test_request_lifecycle(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    rid = s.add_request("kid-a", "redeem", 60, "Minecraft", "2026-11-16T10:00:00", "2026-11-17T00:00:00")
    r = s.open_request("kid-a")
    assert r["id"] == rid and r["state"] == "pending" and r["minutes"] == 60 and r["notified"] == 0
    assert [x["id"] for x in s.pending_requests()] == [rid]
    s.mark_notified(rid)
    s.set_request_state(rid, "approved", "Parent A", 45)
    assert s.open_request("kid-a") is None
    r = s.get_request(rid)
    assert (r["state"], r["decided_by"], r["granted_min"], r["notified"]) == ("approved", "Parent A", 45, 1)
    assert s.latest_request("kid-a")["id"] == rid
    assert s.get_request(999) is None


def test_request_survives_reopen(tmp_path):
    path = str(tmp_path / "db.sqlite")
    s = Store(path)
    rid = s.add_request("kid-a", "credit", 30, "helped", "2026-11-16T10:00:00", "2026-11-23T10:00:00")
    s.add_request_message(rid, 111, 5001)
    s.add_request_message(rid, 222, 5002)
    s.close()
    s2 = Store(path)
    assert s2.open_request("kid-a")["id"] == rid
    assert sorted(s2.request_messages(rid)) == [(111, 5001), (222, 5002)]


def test_markers_idempotent(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    assert not s.rolled("kid-a", "2026-W47")
    assert s.mark_rolled("kid-a", "2026-W47", 3000) is True
    assert s.mark_rolled("kid-a", "2026-W47", 3000) is False
    assert s.rolled("kid-a", "2026-W47")
    assert s.mark_returned("kid-a", "2026-11-16", 600) is True
    assert s.mark_returned("kid-a", "2026-11-16", 600) is False
    assert s.returned("kid-a", "2026-11-16") and not s.returned("kid-a", "2026-11-17")


def test_learn_and_redeem_per_day(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    s.add_learn_s("kid-a", "2026-11-16", 1800)
    s.add_learn_s("kid-a", "2026-11-16", 600)
    s.add_learn_s("kid-a", "2026-11-23", 300)
    assert s.learn_grants("kid-a", ["2026-11-16", "2026-11-17"]) == {"2026-11-16": 2400}
    s.add_redeemed_s("kid-a", "2026-11-16", 3600)
    s.add_redeemed_s("kid-a", "2026-11-16", 600)
    assert s.redeemed_days("kid-a") == {"2026-11-16": 4200}


# --- played without play time --------------------------------------------------------------------

def _t(seconds):
    from datetime import datetime, timedelta
    return datetime(2026, 12, 22, 18, 0) + timedelta(seconds=seconds)


def test_record_and_minutes(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    for sec in (0, 60, 300):
        s.record_unmatched("kid-a", "pc1", [("/opt/g/game", "game")], _t(sec))
    [row] = s.unmatched("kid-a")
    assert row["host"] == "pc1" and row["exe"] == "/opt/g/game" and row["name"] == "game"
    assert row["minutes"] == 3.0  # 1 min, then a 240 s gap capped at 120 s
    assert row["first_seen"] == _t(0).isoformat() and row["last_seen"] == _t(300).isoformat()


def test_unmatched_newest_first(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    s.record_unmatched("kid-a", "pc1", [("/a", "a")], _t(0))
    s.record_unmatched("kid-a", "pc2", [("/b", "b")], _t(60))
    assert [r["exe"] for r in s.unmatched("kid-a")] == ["/b", "/a"]
    assert s.unmatched("kid-b") == []


def test_ignore_hides_on_every_host(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    for host in ("pc1", "pc2"):
        s.record_unmatched("kid-a", host, [("/opt/g/game", "game")], _t(0))
    s.ignore_unmatched("kid-a", "/opt/g/game")
    assert s.unmatched("kid-a") == []
    s.record_unmatched("kid-a", "pc1", [("/opt/g/game", "game")], _t(60))
    assert s.unmatched("kid-a") == []


def test_expire_after_14_days(tmp_path):
    from datetime import timedelta
    s = Store(str(tmp_path / "db.sqlite"))
    s.record_unmatched("kid-a", "pc1", [("/old", "old")], _t(0))
    s.record_unmatched("kid-a", "pc1", [("/new", "new")], _t(0) + timedelta(days=10))
    s.expire_unmatched(_t(0) + timedelta(days=14, seconds=1))
    assert [r["exe"] for r in s.unmatched("kid-a")] == ["/new"]


def test_delete_kid_drops_rows(tmp_path):
    s = Store(str(tmp_path / "db.sqlite"))
    s.record_unmatched("kid-a", "pc1", [("/opt/g/game", "game")], _t(0))
    s.ignore_unmatched("kid-a", "/x")
    s.delete_kid("kid-a")
    s.record_unmatched("kid-a", "pc1", [("/x", "x")], _t(60))
    assert [r["exe"] for r in s.unmatched("kid-a")] == ["/x"]
