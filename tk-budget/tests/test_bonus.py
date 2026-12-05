from tk_budget import bonus


def test_offered_amounts():
    assert bonus.offered_amounts(60) == [60, 45, 30, 15]
    assert bonus.offered_amounts(50) == [50, 40, 25, 15]   # 37.5→40, 25, 12.5→15
    assert bonus.offered_amounts(10) == [10, 5]
    assert bonus.offered_amounts(5) == [5]


def test_rollover_capped_by_total_room():
    assert bonus.rollover_s(300 * 60, 250 * 60, 600 * 60) == 50 * 60        # learning did not cost bonus
    assert bonus.rollover_s(700 * 60, 600 * 60, 600 * 60) == 0              # play limit above total limit
    assert bonus.rollover_s(300 * 60, 100 * 60, None) == 200 * 60           # no weekly total limit
    assert bonus.rollover_s(300 * 60, 400 * 60, 600 * 60) == 0


def test_return_s():
    assert bonus.return_s(60 * 60, 40 * 60) == 40 * 60
    assert bonus.return_s(60 * 60, 90 * 60) == 60 * 60
    assert bonus.return_s(60 * 60, None) == 60 * 60
    assert bonus.return_s(60 * 60, -5) == 0


def test_learn_credit():
    g = {"2026-11-16": 3600, "2026-11-17": 1800, "2026-11-18": 900}
    u = {"2026-11-16": 1200, "2026-11-17": 9000}
    assert bonus.learn_credit_s(g, u, "2026-11-18") == 900 + 1200 + 1800


def test_callback_roundtrip():
    assert bonus.parse_callback(bonus.callback_data(12, 45)) == (12, 45)
    assert bonus.parse_callback(bonus.callback_data(12, None)) == (12, None)
    for bad in ("/yes", "/tkb x 5", "/tkb 1 5 6", "tkb 1 5", "/tkb 1 -5", "", None):
        assert bonus.parse_callback(bad) is None
