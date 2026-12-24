"""The card style "App" (2026-12-17): the add-on's own card custom:tk-budget-card, delivered to
/config/www/tk-budget/ and registered as a dashboard resource."""
from pathlib import Path

import yaml

from tk_budget import cards, dashboard, frontend

KID = "kid-a"
IDS = cards.default_ids(KID)


def test_parent_card_gets_every_existing_entity():
    c = cards.card(KID, IDS.get, "app", "de")
    assert c["type"] == "custom:tk-budget-card" and c["kid"] == KID and c["mode"] == "parent" and c["lang"] == "de"
    assert c["entities"]["remaining_total"] == IDS["remaining_total"]
    assert c["entities"]["bonus_book"] == IDS["bonus_book"] and c["request_none"]
    assert c["request_kinds"]["Tag freischalten"] == "unlock" and c["request_kinds"]["Unlock the day"] == "unlock"
    without_play = {o: e for o, e in IDS.items() if not o.startswith("play_") and o != "remaining_play"}
    assert "remaining_play" not in cards.card(KID, without_play.get, "app", "en")["entities"]


def test_kid_card_has_no_parent_controls():
    c = cards.card(KID, IDS.get, "app_kid", "en")
    assert c["mode"] == "kid"
    ents = c["entities"]
    assert "request_send" in ents and "remaining_total" in ents and "presence" in ents
    for parent_only in ("bonus_book", "request_approve", "adjust_plus_15", "weekly_total_budget", "unlock_day"):
        assert parent_only not in ents, parent_only


def test_install_writes_the_card_once(tmp_path):
    url, fresh = frontend.install_card(tmp_path)
    f = tmp_path / "www" / "tk-budget" / "tk-budget-card.js"
    assert f.read_bytes() == frontend.CARD.read_bytes()
    assert url.startswith("/local/tk-budget/tk-budget-card.js?v=") and fresh is True
    mtime = f.stat().st_mtime_ns
    assert frontend.install_card(tmp_path) == (url, False)
    assert f.stat().st_mtime_ns == mtime


def test_install_without_the_config_folder_gives_none(tmp_path):
    assert frontend.install_card(tmp_path / "missing") == (None, False)


class Calls:
    def __init__(self, resources):
        self.resources, self.log = resources, []

    def __call__(self, kind, **kw):
        self.log.append((kind, kw))
        if kind == "lovelace/resources":
            return self.resources
        return None


def test_resource_created_updated_or_kept():
    url = "/local/tk-budget/tk-budget-card.js?v=abc"
    c = Calls([{"id": "1", "type": "module", "url": "/local/other.js"}])
    dashboard.ensure_resource(c, url)
    assert ("lovelace/resources/create", {"res_type": "module", "url": url}) in c.log
    c = Calls([{"id": "7", "type": "module", "url": "/local/tk-budget/tk-budget-card.js?v=old"}])
    dashboard.ensure_resource(c, url)
    assert ("lovelace/resources/update", {"resource_id": "7", "res_type": "module", "url": url}) in c.log
    c = Calls([{"id": "7", "type": "module", "url": url}])
    dashboard.ensure_resource(c, url)
    assert [k for k, _ in c.log] == ["lovelace/resources"]


def test_addon_may_write_the_config_folder():
    cfg = yaml.safe_load((Path(__file__).parents[1] / "config.yaml").read_text())
    assert {"type": "homeassistant_config", "read_only": False} in cfg["map"]


def test_app_is_offered_for_the_dashboard():
    assert "app" in cards.DASHBOARD_STYLES and cards.APP_STYLES == ("app", "app_kid")


def test_sync_with_the_app_style_registers_the_card_and_uses_it():
    from test_dashboard import FakeHa

    class Ha(FakeHa):
        resources: list = []

        def __call__(self, type_, **kw):
            if type_ == "lovelace/resources":
                self.calls.append(type_)
                return self.resources
            if type_ == "lovelace/resources/create":
                self.calls.append(type_)
                self.resources.append({"id": "r1", **kw})
                return None
            return super().__call__(type_, **kw)

    ha = Ha()
    res = dashboard.sync(ha, ["kid-a"], style="app", lang="de", kid_dashboards=True, card_url="/local/x.js?v=1")
    assert res.added == ["kid-a"] and ha.calls[:2] == ["lovelace/resources", "lovelace/resources/create"]
    parents = [c for s in ha.configs[dashboard.URL_PATH]["views"][0]["sections"] for c in s["cards"]]
    assert any(c.get("type") == "custom:tk-budget-card" and c["mode"] == "parent" for c in parents)
    kid = ha.configs["kid-a-tk-budget"]["views"][0]["cards"][0]
    assert kid["type"] == "custom:tk-budget-card" and kid["mode"] == "kid"


def test_play_groups_from_the_registry_reach_the_app_card():
    reg = [{"platform": "mqtt", "unique_id": f"tk_{KID}_{o}", "entity_id": e} for o, e in IDS.items()]
    reg.append({"platform": "mqtt", "unique_id": f"tk_{KID}_play_group_minecraft", "entity_id": "switch.mc"})
    ids = cards.ids_from_registry(KID, reg)
    assert ids["play_group_minecraft"] == "switch.mc"
    c = cards.card(KID, ids.get, "app", "en", play_groups=cards.play_group_ids(ids))
    assert c["play_groups"] == ["switch.mc"]
    assert "play_groups" not in cards.card(KID, ids.get, "app_kid", "en", play_groups=cards.play_group_ids(ids))


def test_game_lock_switch_and_window_reach_the_parents_card():
    ents = cards.card(KID, IDS.get, "app", "en")["entities"]
    assert "game_lock_active" in ents and "active_window" in ents and "packages" in ents
    assert "active_window" not in cards.card(KID, IDS.get, "app_kid", "en")["entities"]


def test_app_card_shows_whether_play_runs():
    js = frontend.CARD.read_text()
    assert "status_play" in js and ".dot.play" in js


def test_app_card_has_play_start_and_stop():
    js = frontend.CARD.read_text()
    assert "'play_start'" in js and "'play_stop'" in js and "play_duration" in js and "play_session" in js


def test_app_card_offers_stop_while_a_started_session_runs():
    js = frontend.CARD.read_text()
    assert "this.a('play_session', 'running')" in js


def test_app_card_asks_before_stopping_play_time():
    js = frontend.CARD.read_text()
    assert "if (confirm(t.play_stop_confirm)) this.press('play_stop')" in js
    assert js.count("play_stop_confirm:") == 2  # en and de


def test_app_card_names_the_game_next_to_stop_when_no_session_was_started():
    js = frontend.CARD.read_text()
    # beside Stop: the started session's text, or what plays (not "not started" while a game runs)
    assert "const note = running ? this.v('play_session') : (on ? `${t.playing} ${this.v('playing')}` : this.v('play_session'));" in js
