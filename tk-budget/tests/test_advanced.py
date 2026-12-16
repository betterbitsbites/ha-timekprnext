"""Basic, advanced and experimental features (2026-12-17): a new install has day and week time only;
advanced features are switched on on the settings page, and only then have entities and effects."""
import json

import pytest

from tk_budget import cards, discovery, settings_doc as sd
from tk_budget.service import BudgetService
from tk_budget.store import Store
from tk_protocol import topics
from tk_protocol.bus import InMemoryBus
from tk_protocol.payloads import Remaining, Settings

from test_service import KID, MONDAY, FixedClock, presence, report  # noqa: F401

ALL_OFF = dict.fromkeys(sd.ADVANCED_FEATURES, False)


def test_new_install_starts_with_the_basics_only():
    assert sd.migrate({})["advanced"] == ALL_OFF


def test_an_existing_install_keeps_everything():
    old = sd.migrate({})
    del old["advanced"]
    old["parents"] = []                                # a stored document from before: keys present
    assert sd.migrate(old)["advanced"] == dict.fromkeys(sd.ADVANCED_FEATURES, True)


def test_settings_page_switches_advanced_features():
    doc = sd.migrate({})
    new = sd.apply_general(doc, {**sd.view(doc, [], {})["general"], "advanced": {"play_time": True, "bogus": True}})
    assert new["advanced"] == {**ALL_OFF, "play_time": True}


def test_options_leave_out_switched_off_features():
    from tk_budget.main import options_from_doc
    doc = {**sd.migrate({}), "familylink": [{"kid": "kid-a", "entity": "sensor.kid_a_phone"}],
           "game_lock": [{"kid": "kid-a", "entity": "switch.games"}]}
    opts = options_from_doc(doc)
    assert opts["advanced"] == ALL_OFF and opts["familylink"] == {} and opts["game_lock"] == {}
    doc["advanced"] = {**ALL_OFF, "phone_time": True, "game_lock": True}
    opts = options_from_doc(doc)
    assert opts["familylink"] == {"kid-a": "sensor.kid_a_phone"} and opts["game_lock"]


@pytest.mark.parametrize("obj,on,kept", [
    ("remaining_total", {}, True), ("weekly_total_budget", {}, True), ("adjust_plus_15", {}, True),
    ("time_up_action", {}, True),
    ("remaining_play", {}, False), ("remaining_play", {"play_time": True}, True),
    ("playing", {}, False), ("play_plus_15", {}, False),
    ("unlock_day", {}, False), ("unlock_day", {"day_unlock": True}, True),
    ("bonus", {}, False), ("bonus", {"bonus": True}, True),
    ("request", {}, False), ("request", {"day_unlock": True}, True), ("request", {"bonus": True}, True),
    ("game_lock", {}, False), ("game_lock", {"game_lock": True}, True),
])
def test_entities_belong_to_features(obj, on, kept):
    assert discovery.kept(obj, {**ALL_OFF, **on}) is kept


@pytest.fixture
def basic(tmp_path):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    store.set_setting(KID, "weekly_total_min", "600")
    store.set_setting(KID, "limit_active", "ON")
    for k in ("play_daily_active", discovery.PLAY_DAY_KEY):
        store.set_setting(KID, k, "ON")
    store.set_setting(KID, "daily_play_min", "10")
    store.set_setting(KID, discovery.DAY_UNLOCK_KEY, "ON")
    svc = BudgetService(bus, store, FixedClock(MONDAY), advanced=ALL_OFF)
    svc.start()
    return bus, store, svc


def topic_of(component, obj):
    return f"homeassistant/{component}/tk_{KID}/{obj}/config"


def test_basic_install_announces_only_the_basics(basic):
    bus, *_ = basic
    assert json.loads(bus.retained[topic_of("sensor", "remaining_total")])
    for component, obj in (("sensor", "remaining_play"), ("button", "unlock_day"), ("sensor", "bonus"),
                           ("binary_sensor", "game_lock"), ("button", "play_plus_15")):
        assert not bus.retained.get(topic_of(component, obj)), obj


def test_switched_off_features_have_no_effect(basic):
    bus, *_ = basic
    r = Remaining.from_json(bus.retained[topics.remaining(KID)])
    assert r.play_limited is False and r.total_s == 600 * 60  # no play limit, the day is not gated
    s = Settings.from_json(bus.retained[topics.settings(KID)])
    assert s.play_activities == ""                     # no play groups for timekpr


def test_cards_leave_out_what_is_not_there():
    ids = {o: e for o, e in cards.default_ids(KID).items()
           if discovery.kept(o, ALL_OFF)}
    for style in ("builtin", "mushroom", "kid"):
        text = json.dumps(cards.card(KID, ids.get, style, "en"))
        assert ("status" if style == "kid" else "remaining_total") in text
        for obj in ("remaining_play", "bonus_book", "unlock_day", "play_plus_15", "daily_play_limit"):
            assert obj not in text, (style, obj)


def test_screenshots_get_a_wide_column_and_open_full_size():
    from tk_budget import dashboard
    ids = cards.default_ids(KID)
    shot = cards.experimental_card(KID, ids.get, "builtin", "en", {"screenshot": True})
    pic = next(c for c in shot["cards"] if c["type"] == "picture-entity")
    assert pic["tap_action"] == {"action": "more-info"}
    registry = [{"entity_id": e, "unique_id": f"tk_{KID}_{o}", "platform": "mqtt"} for o, e in ids.items()]
    config, _ = dashboard.build_config(registry, [KID], "builtin", "en", "Screen time", features={"screenshot": True})
    kid_sections = [s for s in config["views"][0]["sections"] if s.get("column_span") == 2]
    assert len(kid_sections) == 1


def test_commands_of_switched_off_features_are_refused(basic):
    bus, store, svc = basic
    bus.publish(discovery.set_topic(KID, "weekly_play_min"), "120")
    bus.publish(discovery.set_topic(KID, "unlock_day"), "PRESS")
    bus.publish(discovery.set_topic(KID, "bonus_book"), "PRESS")
    assert store.get_setting(KID, "weekly_play_min") is None
    assert not store.get_setting(KID, "unlocked_day")
    assert store.bonus_balance_s(KID) == 0


def test_requests_need_their_feature(tmp_path):
    from test_bonus_service import PARENTS
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    svc = BudgetService(bus, store, FixedClock(MONDAY), parents=PARENTS,
                        advanced={**ALL_OFF, "day_unlock": True})
    svc.start()
    bus.publish(discovery.set_topic(KID, "request_kind"), "redeem")
    bus.publish(discovery.set_topic(KID, "request_send"), "PRESS")
    assert store.latest_request(KID) is None         # bonus is off: no bonus requests
