"""The settings document behind the page "Screen time settings" (spec 2026-12-15-settings-page-design.md)."""

import pytest

from tk_budget import settings_doc as sd
from tk_budget.store import Store

OLD = {
    "db_path": "/data/tk-budget.db", "link_port": 8099, "broker_host": "",
    "dashboard_kids": ["kid-a"], "dashboard_style": "mushroom", "dashboard_language": "de",
    "kid_dashboard": True, "parents": [{"name": "Mum", "telegram_id": 42}],
    "familylink": [{"kid": "kid-a", "entity": "sensor.kid_a_daily_screen_time"}],
    "game_lock": [{"kid": "kid-a", "pihole_client": "192.0.2.5", "pihole_group": "block-games", "when": "both"},
                  {"kid": "kid-b", "entity": "switch.games", "on_when_locked": True},
                  {"kid": "kid-a", "action": "script.x", "data": '{"enable": "$locked"}', "when": "locked"}],
    "pihole_url": "http://pi.hole", "pihole_password": "secret", "pihole_verify_tls": False,
    "play_groups": [{"name": "Minecraft", "masks": ".*java.*", "default": True}],
    "link_base_url": "http://homeassistant.local:8199",
    "experimental": {"screenshot": True, "window_title": False},
}


def test_migrate_keeps_every_setting_and_drops_technical_ones():
    doc = sd.migrate(OLD)
    for k in sd.DOC_KEYS:
        if k == "play_groups":  # kept, with the default groups added since
            assert doc[k][:len(OLD[k])] == OLD[k]
        elif k in OLD and k != "experimental":
            assert doc[k] == OLD[k], k
    assert doc["experimental"]["screenshot"] is True and doc["experimental"]["messages"] is False  # filled in
    assert "db_path" not in doc and "broker_host" not in doc


def test_migrate_fills_defaults_for_a_new_install():
    doc = sd.migrate({})
    assert [g["name"] for g in doc["play_groups"]][:2] == ["Minecraft", "Steam"]
    assert doc["link_base_url"] == "http://homeassistant.local:8199"
    assert doc["experimental"]["screenshot_notify_kid"] is True and doc["experimental"]["screenshot"] is False
    assert (doc["dashboard_style"], doc["dashboard_language"]) == ("builtin", "en")


def test_view_groups_by_kid_and_never_shows_the_password():
    v = sd.view(sd.migrate(OLD), kids=["kid-c"], hosts={"kid-a": ["pc1"]})
    assert list(v["kids"]) == ["kid-a", "kid-b", "kid-c"]
    a = v["kids"]["kid-a"]
    assert a["familylink"] == "sensor.kid_a_daily_screen_time" and a["hosts"] == ["pc1"]
    assert [(e.get("pihole_clients") or e.get("action")) for e in a["game_lock"]] == [["192.0.2.5"], "script.x"]
    assert a["game_lock"][0] == {"pihole_group": "block-games", "pihole_pc": False, "pihole_clients": ["192.0.2.5"]}
    assert all("kid" not in e for e in a["game_lock"])
    g = v["general"]
    assert "pihole_password" not in g and g["pihole_has_password"] is True
    assert "secret" not in repr(v)


def test_apply_kid_replaces_only_that_kids_entries_in_place():
    doc = sd.apply_kid(sd.migrate(OLD), "kid-a", {
        "familylink": "", "game_lock": [{"entity": "switch.pc_games", "when": "both"}]})
    assert doc["familylink"] == []
    assert [(e["kid"], e.get("entity")) for e in doc["game_lock"]] == [("kid-a", "switch.pc_games"),
                                                                         ("kid-b", "switch.games")]


def test_apply_kid_refuses_an_invalid_entry_with_its_index():
    with pytest.raises(sd.SettingsError) as e:
        sd.apply_kid(sd.migrate(OLD), "kid-a", {"familylink": "", "game_lock": [
            {"entity": "switch.ok"}, {"action": "script.x", "data": "client: x"}]})
    assert e.value.field == "game_lock.1" and "JSON" in e.value.msg
    with pytest.raises(sd.SettingsError) as e:
        sd.apply_kid(sd.migrate(OLD), "kid-a", {"familylink": "light.x", "game_lock": []})
    assert e.value.field == "familylink"
    with pytest.raises(sd.SettingsError):
        sd.apply_kid(sd.migrate(OLD), "Not A Kid", {"familylink": "", "game_lock": []})


def general(doc, **changes):
    g = sd.view(doc, [], {})["general"]
    g.pop("pihole_has_password")
    g["pihole_password"] = ""
    g.update(changes)
    return g


def test_apply_general_keeps_the_password_when_left_empty():
    doc = sd.migrate(OLD)
    assert sd.apply_general(doc, general(doc))["pihole_password"] == "secret"
    assert sd.apply_general(doc, general(doc, pihole_password="new"))["pihole_password"] == "new"
    assert sd.apply_general(doc, general(doc, pihole_url=""))["pihole_url"] == ""


@pytest.mark.parametrize("change,field", [
    ({"dashboard_style": "fancy"}, "dashboard_style"),
    ({"parents": [{"name": "Mum", "telegram_id": "abc"}]}, "parents.0"),
    ({"parents": [{"name": "A", "telegram_id": 1}, {"name": "B", "telegram_id": 1}]}, "parents.1"),
    ({"play_groups": [{"name": "Bad/Name", "masks": ".*x.*"}]}, "play_groups.0"),
    ({"play_groups": [{"name": "Ok", "masks": "(unclosed"}]}, "play_groups.0"),
    ({"pihole_url": "pi.hole"}, "pihole_url"),
    ({"link_base_url": "homeassistant:8199"}, "link_base_url"),
])
def test_apply_general_refuses_invalid_values(change, field):
    doc = sd.migrate(OLD)
    with pytest.raises(sd.SettingsError) as e:
        sd.apply_general(doc, general(doc, **change))
    assert e.value.field == field


def test_apply_general_keeps_kid_settings_and_only_known_experimental_keys():
    doc = sd.migrate(OLD)
    new = sd.apply_general(doc, general(doc, experimental={"messages": True, "bogus": True}))
    assert new["experimental"]["messages"] is True and "bogus" not in new["experimental"]
    assert new["game_lock"] == doc["game_lock"] and new["familylink"] == doc["familylink"]


def test_remove_kid():
    doc = sd.remove_kid(sd.migrate(OLD), "kid-a")
    assert doc["familylink"] == [] and [e["kid"] for e in doc["game_lock"]] == ["kid-b"]
    assert doc["dashboard_kids"] == []


def test_store_config_and_delete_kid(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    assert store.get_config() is None
    store.set_config({"a": 1})
    assert store.get_config() == {"a": 1}
    for kid in ("kid-a", "kid-b"):
        store.add_kid(kid)
        store.set_setting(kid, "weekly_total_min", "600")
        store.add_adjustment_s(kid, "2026-W51", 900)
    store.delete_kid("kid-a")
    assert store.kids() == ["kid-b"]
    assert store.get_setting("kid-a", "weekly_total_min") is None
    assert store.get_adjustment_s("kid-a", "2026-W51") == 0
    assert store.get_setting("kid-b", "weekly_total_min") == "600"


def test_service_remove_kid_clears_everything_retained(tmp_path):
    import json as _json

    from tk_budget import discovery
    from tk_budget.service import BudgetService
    from tk_protocol import topics
    from tk_protocol.bus import InMemoryBus
    from tk_protocol.clock import FixedClock
    from tk_protocol.payloads import Sessions, Usage

    from test_service import MONDAY

    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    svc = BudgetService(bus, store, FixedClock(MONDAY), features={"messages": True, "package_manager": True})
    svc.start()
    for kid in ("testuser", "kid-b"):
        bus.publish(topics.usage("pc1", kid), Usage(week="2026-W47", total_s=60, day="2026-11-16",
                                                   total_day_s=60).to_json(), retain=True)
        bus.publish(topics.sessions("pc1", kid), Sessions(count=1, locked=0).to_json(), retain=True)
    assert "testuser" in store.kids()
    svc.remove_kid("testuser")
    left = [t for t, p in bus.retained.items() if p and "testuser" in t]
    assert left == [], left
    assert store.kids() == ["kid-b"]
    assert any(p for t, p in bus.retained.items() if "kid-b" in t and t.startswith("homeassistant/"))
    # a fresh add-on on the same broker does not bring the kid back
    bus2 = InMemoryBus()
    bus2.retained.update({t: p for t, p in bus.retained.items() if p})
    BudgetService(bus2, store, FixedClock(MONDAY)).start()
    assert store.kids() == ["kid-b"]


# --- Pi-hole follows the login (spec 2026-12-16-pihole-follows-login-design.md) --------------------

def test_view_lists_all_known_pcs_and_their_clients():
    doc = sd.migrate({**OLD, "pc_clients": {"pc1": ["kid-a-desktop"]}})
    v = sd.view(doc, ["kid-a", "kid-b"], {"kid-a": ["pc1"], "kid-b": ["pc2", "pc1"]})
    assert v["general"]["pc_hosts"] == ["pc1", "pc2"]
    assert v["general"]["pc_clients"] == {"pc1": ["kid-a-desktop"]}


def test_apply_kid_saves_the_new_pihole_entry():
    doc = sd.apply_kid(sd.migrate(OLD), "kid-a", {"familylink": "", "game_lock": [
        {"pihole_group": "block-games", "pihole_pc": True, "pihole_clients": [" kid-a-phone ", ""],
         "when": "locked", "pihole_client": ""}]})
    (e,) = [e for e in doc["game_lock"] if e["kid"] == "kid-a"]
    assert e == {"kid": "kid-a", "pihole_group": "block-games", "pihole_pc": True, "pihole_clients": ["kid-a-phone"]}


def test_apply_kid_refuses_a_pihole_entry_without_pc_or_client():
    with pytest.raises(sd.SettingsError) as err:
        sd.apply_kid(sd.migrate(OLD), "kid-a", {"familylink": "", "game_lock": [
            {"pihole_group": "block-games", "pihole_pc": False, "pihole_clients": []}]})
    assert err.value.field == "game_lock.0" and "pihole_pc or a client" in err.value.msg


def test_apply_general_pc_clients():
    doc = sd.migrate(OLD)
    g = sd.view(doc, [], {})["general"]
    g["pc_clients"] = {"pc1": [" kid-a-desktop ", "kid-a-desktop", ""], "pc2": []}
    new = sd.apply_general(doc, g)
    assert new["pc_clients"] == {"pc1": ["kid-a-desktop"]}
    g["pc_clients"] = {"pc1": ["a\nb"]}
    with pytest.raises(sd.SettingsError) as err:
        sd.apply_general(doc, g)
    assert err.value.field == "pc_clients.pc1"


def test_dashboard_style_app_is_accepted():
    doc = sd.migrate(OLD)
    assert sd.apply_general(doc, general(doc, dashboard_style="app"))["dashboard_style"] == "app"
    with pytest.raises(sd.SettingsError):
        sd.apply_general(doc, general(doc, dashboard_style="app_kid"))


def test_migrate_upgrades_old_default_masks():
    doc = sd.migrate({"play_groups": [{"name": "Steam", "masks": ".*/ubuntu12_32/reaper; .*/x", "default": True}]})
    assert doc["play_groups"][0]["masks"] == ".*/(ubuntu12_32/reaper|steamapps/common/.*);.*/x"


def test_game_lock_mode_per_kid():
    doc = sd.migrate({})
    assert doc["game_lock_mode"] == {}
    doc = sd.apply_kid(doc, "kid-a", {"game_lock": [], "game_lock_mode": "running"})
    assert doc["game_lock_mode"] == {"kid-a": "running"}
    assert sd.view(doc, ["kid-a"], {})["kids"]["kid-a"]["game_lock_mode"] == "running"
    doc = sd.apply_kid(doc, "kid-a", {"game_lock": [], "game_lock_mode": "left"})
    assert doc["game_lock_mode"] == {}  # the default is not stored
    assert sd.view(doc, ["kid-a"], {})["kids"]["kid-a"]["game_lock_mode"] == "left"
    with pytest.raises(sd.SettingsError):
        sd.apply_kid(doc, "kid-a", {"game_lock": [], "game_lock_mode": "sometimes"})


def test_migrate_upgrades_the_lunar_mask():
    from tk_budget.play_groups import LUNAR_MASK
    doc = sd.migrate({"play_groups": [{"name": "Minecraft", "masks": ".*java.*;.*(L|l)unar.*", "default": True}]})
    assert doc["play_groups"][0]["masks"] == f".*java.*;{LUNAR_MASK}"


def test_migrate_splits_the_minecraft_group_of_0_27():
    from tk_budget.play_groups import LAUNCHER_MASKS, MINECRAFT_MASKS, WINDOWS_GAMES_MASK
    from tests.test_play_groups import OLD_MINECRAFT
    doc = sd.migrate({"play_groups": [{"name": "Minecraft", "masks": OLD_MINECRAFT, "default": True}]})
    assert doc["play_groups"] == [
        {"name": "Minecraft", "masks": ";".join(MINECRAFT_MASKS), "default": True},
        {"name": "Launchers", "masks": ";".join(LAUNCHER_MASKS), "default": False},
        {"name": "Windows games", "masks": WINDOWS_GAMES_MASK, "default": True}]


def _names(doc):
    return [g["name"] for g in doc["play_groups"]]


def test_migrate_offers_windows_games_once_to_stored_groups():
    stored = [{"name": "Steam", "masks": ".*/x", "default": True}]
    doc = sd.migrate({"play_groups": stored, "advanced": {}})   # groups of 0.27.3: no record what was offered
    assert _names(doc) == ["Steam", "Windows games"] and doc["play_groups"][1]["default"] is True
    assert "Windows games" in doc["play_groups_offered"]
    doc["play_groups"] = stored                                 # the parents removed it again
    assert _names(sd.migrate(doc)) == ["Steam"]


def test_migrate_of_a_new_install_offers_every_default():
    from tk_budget.play_groups import DEFAULT_PLAY_GROUPS
    doc = sd.migrate({})
    assert _names(doc) == [g.name for g in DEFAULT_PLAY_GROUPS] and set(doc["play_groups_offered"]) >= set(_names(doc))
