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
