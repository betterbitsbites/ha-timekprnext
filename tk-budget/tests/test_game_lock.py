"""Game lock: option entries, and the worker that switches entities or calls actions on each change."""

import json
from pathlib import Path

import pytest

from tk_budget.game_lock import GameLockWorker, Target, target_from_option
from tk_budget.main import load_options, start_game_lock

ROOT = Path(__file__).resolve().parents[1]

ALLOW = Target(entity="switch.pfsense_rule_games_kid_a")
BLOCK = Target(entity="switch.block_rule_kid_a", on_when_locked=True)
PIHOLE = Target(action="script.pihole_clients_set_group",
                data={"client": "<client-host>", "group": "block-games", "enable": "$locked"})


class FakeHa:
    def __init__(self, fail: int = 0, bad: frozenset = frozenset()):
        self.calls: list[tuple] = []
        self.fail = fail  # connects that raise before calls go through
        self.bad = bad  # entity ids / actions HA refuses
        self.closed = 0

    def connect(self):
        if self.fail:
            self.fail -= 1
            raise ConnectionError("HA not reachable")
        return self

    def __call__(self, type_, domain, service, service_data):
        assert type_ == "call_service"
        if service_data.get("entity_id") in self.bad or f"{domain}.{service}" in self.bad:
            raise RuntimeError("not found")
        self.calls.append((f"{domain}.{service}", service_data))

    def close(self):
        self.closed += 1


def test_allow_entity_off_when_locked_on_when_unlocked():
    ha = FakeHa()
    w = GameLockWorker(ha.connect, {"kid-a": [ALLOW]})
    w.set("kid-a", True)
    assert w.apply_once() is True
    w.set("kid-a", False)
    assert w.apply_once() is True
    assert w.apply_once() is None
    entity = {"entity_id": "switch.pfsense_rule_games_kid_a"}
    assert ha.calls == [("homeassistant.turn_off", entity), ("homeassistant.turn_on", entity)]
    assert ha.closed == 2


def test_on_when_locked_inverts():
    ha = FakeHa()
    w = GameLockWorker(ha.connect, {"kid-a": [BLOCK]})
    w.set("kid-a", True)
    w.apply_once()
    w.set("kid-a", False)
    w.apply_once()
    assert [c[0] for c in ha.calls] == ["homeassistant.turn_on", "homeassistant.turn_off"]


def test_action_gets_locked_and_unlocked_filled_in():
    ha = FakeHa()
    t = Target(action="script.x", data={"enable": "$locked", "deep": [{"allow": "$unlocked"}], "keep": "x $locked"})
    w = GameLockWorker(ha.connect, {"kid-a": [t]})
    w.set("kid-a", True)
    w.apply_once()
    w.set("kid-a", False)
    w.apply_once()
    assert ha.calls == [
        ("script.x", {"enable": True, "deep": [{"allow": False}], "keep": "x $locked"}),
        ("script.x", {"enable": False, "deep": [{"allow": True}], "keep": "x $locked"}),
    ]


def test_every_target_of_a_kid_is_applied():
    ha = FakeHa()
    w = GameLockWorker(ha.connect, {"kid-a": [ALLOW, PIHOLE]})
    w.set("kid-a", True)
    assert (w.apply_once(), w.apply_once(), w.apply_once()) == (True, True, None)
    assert ha.calls == [
        ("homeassistant.turn_off", {"entity_id": "switch.pfsense_rule_games_kid_a"}),
        ("script.pihole_clients_set_group", {"client": "<client-host>", "group": "block-games", "enable": True}),
    ]


def test_kid_without_targets_makes_no_call():
    ha = FakeHa()
    w = GameLockWorker(ha.connect, {"kid-a": [ALLOW]})
    w.set("kid-b", True)
    assert w.apply_once() is None
    assert ha.calls == []


def test_failed_call_is_retried_and_newest_wins():
    ha = FakeHa(fail=1)
    w = GameLockWorker(ha.connect, {"kid-a": [ALLOW]})
    w.set("kid-a", True)
    assert w.apply_once() is False          # HA down: stays pending
    w.set("kid-a", False)                   # newer state replaces the pending one
    assert w.apply_once() is True
    assert [c[0] for c in ha.calls] == ["homeassistant.turn_on"]
    assert w.apply_once() is None


def test_one_failing_target_does_not_block_the_others():
    ha = FakeHa(bad=frozenset({"switch.typo"}))
    w = GameLockWorker(ha.connect, {"kid-a": [Target(entity="switch.typo")], "kid-b": [PIHOLE]})
    w.set("kid-a", True)
    w.set("kid-b", True)
    assert w.apply_once() is False          # kid-a's target fails and goes to the back
    assert w.apply_once() is True           # kid-b's is applied anyway
    assert [c[0] for c in ha.calls] == ["script.pihole_clients_set_group"]
    assert w.apply_once() is False          # kid-a's keeps being retried


KILL = Target(action="pfsense.kill_states", when="locked",
              data={"entity_id": "binary_sensor.<pfsense>", "source": "<kid-pc-ip>/32"})


def test_when_locked_runs_only_on_lock():
    ha = FakeHa()
    w = GameLockWorker(ha.connect, {"kid-a": [ALLOW, KILL]})
    w.set("kid-a", True)
    while w.apply_once():
        pass
    w.set("kid-a", False)
    while w.apply_once():
        pass
    assert [c[0] for c in ha.calls] == ["homeassistant.turn_off", "pfsense.kill_states", "homeassistant.turn_on"]


def test_unlock_drops_a_pending_lock_only_target():
    ha = FakeHa(fail=1)
    w = GameLockWorker(ha.connect, {"kid-a": [ALLOW, KILL]})
    w.set("kid-a", True)
    assert w.apply_once() is False
    w.set("kid-a", False)
    assert (w.apply_once(), w.apply_once()) == (True, None)
    assert [c[0] for c in ha.calls] == ["homeassistant.turn_on"]


def test_targets_of_a_kid_run_in_their_order():
    ha = FakeHa(fail=1)
    w = GameLockWorker(ha.connect, {"kid-a": [ALLOW, KILL]})
    w.set("kid-a", True)
    assert w.apply_once() is False          # the rule failed: the state reset must still wait for it
    assert (w.apply_once(), w.apply_once()) == (True, True)
    assert [c[0] for c in ha.calls] == ["homeassistant.turn_off", "pfsense.kill_states"]


def test_target_from_option():
    assert target_from_option({"kid": "kid-a", "action": "pfsense.kill_states", "when": "locked"}) == \
        ("kid-a", Target(action="pfsense.kill_states", when="locked"))
    assert target_from_option({"kid": "kid-a", "entity": " switch.a "}) == ("kid-a", Target(entity="switch.a"))
    assert target_from_option({"kid": "kid-a", "entity": "switch.a", "on_when_locked": True}) == \
        ("kid-a", Target(entity="switch.a", on_when_locked=True))
    assert target_from_option({"kid": "kid-a", "action": "script.pihole_clients_set_group",
                               "data": '{"client": "pc", "enable": "$locked"}'}) == \
        ("kid-a", Target(action="script.pihole_clients_set_group", data={"client": "pc", "enable": "$locked"}))
    assert target_from_option({"kid": "kid-a", "action": "script.go"}) == ("kid-a", Target(action="script.go"))


@pytest.mark.parametrize("item", [
    {"kid": "Bad Kid", "entity": "switch.a"},
    {"kid": "kid-a"},                                              # neither entity nor action
    {"kid": "kid-a", "entity": "switch.a", "action": "script.a"},  # both
    {"kid": "kid-a", "action": "script"},                          # not domain.action
    {"kid": "kid-a", "action": "script.a", "data": "{enable: true}"},  # not JSON
    {"kid": "kid-a", "action": "script.a", "data": "[1]"},         # not an object
    {"kid": "kid-a", "action": "script.a", "when": "sometimes"},
    {"kid": "kid-a", "pihole_client": "pc1"},                      # no group
    {"kid": "kid-a", "pihole_group": "block-games"},               # no client
    {"kid": "kid-a", "pihole_client": "pc1", "pihole_group": "g", "entity": "switch.a"},  # two kinds
    "junk",
])
def test_target_from_option_rejects(item):
    with pytest.raises(ValueError):
        target_from_option(item)


def test_game_lock_option_parsing(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({"game_lock": [
        {"kid": "kid-a", "entity": "switch.a"},
        {"kid": "kid-a", "action": "script.b", "data": '{"enable": "$locked"}'},
        {"kid": "Bad Kid", "entity": "switch.c"}, {"kid": "kid-b", "entity": ""}, "junk"]}))
    assert load_options(str(p))["game_lock"] == {
        "kid-a": [Target(entity="switch.a"), Target(action="script.b", data={"enable": "$locked"})]}
    p.write_text(json.dumps({}))
    assert load_options(str(p))["game_lock"] == {}


def test_settings_page_explains_game_lock_data():
    page = (ROOT / "tk_budget" / "web" / "settings.html").read_text()
    assert page.count("$locked") >= 2 and "api/pihole" in page
    for key in ("pihole_pc", "pihole_clients", "pc_clients", "pc_hosts"):
        assert key in page, key


class Svc:
    def __init__(self):
        self.listener = None

    def set_game_lock_listener(self, fn):
        self.listener = fn


def test_start_game_lock_needs_entries_and_token():
    svc = Svc()
    assert start_game_lock({"game_lock": {}}, {"SUPERVISOR_TOKEN": "t"}, svc) == (None, None)
    assert start_game_lock({"game_lock": {"kid-a": [ALLOW]}}, {}, svc) == (None, None)
    assert svc.listener is None
    worker, rec = start_game_lock({"game_lock": {"kid-a": [ALLOW]}}, {"SUPERVISOR_TOKEN": "t"}, svc)
    assert isinstance(worker, GameLockWorker) and rec is None and svc.listener is not None


# --- Pi-hole: follows the login (spec 2026-12-16-pihole-follows-login-design.md) --------------------

from tk_budget.pihole_lock import PiholeEntry, PiholeReconciler  # noqa: E402

PH = PiholeEntry("block-games", pc=True, clients=("kid-a-phone",))


class PresenceSvc(Svc):
    def __init__(self):
        super().__init__()
        self.presence = None

    def set_presence_listener(self, fn):
        self.presence = fn


def test_pihole_entries_loaded_apart_from_targets(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({"game_lock": [
        {"kid": "kid-a", "entity": "switch.a"},
        {"kid": "kid-a", "pihole_group": "block-games", "pihole_pc": True, "pihole_clients": ["kid-a-phone"]},
        {"kid": "kid-b", "pihole_client": "pc2.lan", "pihole_group": "block-games"}],
        "pc_clients": {"pc1": [" kid-a-desktop ", ""], "pc2": "junk", "pc3": []}}))
    o = load_options(str(p))
    assert o["game_lock"] == {"kid-a": [Target(entity="switch.a")]}
    assert o["pihole_lock"] == {"kid-a": [PH], "kid-b": [PiholeEntry("block-games", clients=("pc2.lan",))]}
    assert o["pc_clients"] == {"pc1": ["kid-a-desktop"]}


def test_start_game_lock_with_pihole_only_needs_no_token():
    svc = PresenceSvc()
    opts = {"game_lock": {}, "pihole_lock": {"kid-a": [PH]}, "pc_clients": {"pc1": ["kid-a-desktop"]},
            "pihole_url": "http://pi.hole", "pihole_password": "pw", "pihole_verify_tls": False}
    worker, rec = start_game_lock(opts, {}, svc)
    assert worker is None and isinstance(rec, PiholeReconciler)
    assert svc.presence == rec.set_presence and svc.listener is not None


def test_lock_changes_reach_worker_and_reconciler():
    svc = PresenceSvc()
    opts = {"game_lock": {"kid-a": [ALLOW]}, "pihole_lock": {"kid-a": [PH]}, "pc_clients": {},
            "pihole_url": "http://pi.hole", "pihole_password": "", "pihole_verify_tls": False}
    worker, rec = start_game_lock(opts, {"SUPERVISOR_TOKEN": "t"}, svc)
    svc.listener("kid-a", True)
    assert rec._locked == {"kid-a": True} and worker._pending


def test_start_game_lock_drops_pihole_entries_without_url():
    svc = PresenceSvc()
    assert start_game_lock({"game_lock": {}, "pihole_lock": {"kid-a": [PH]}, "pihole_url": ""}, {}, svc) == (None, None)
    worker, rec = start_game_lock({"game_lock": {"kid-a": [ALLOW]}, "pihole_lock": {"kid-a": [PH]},
                                   "pihole_url": ""}, {"SUPERVISOR_TOKEN": "t"}, svc)
    assert rec is None and worker._targets == {"kid-a": [ALLOW]} and svc.presence is None


def test_pihole_options_loaded(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({"pihole_url": " http://pi.hole ", "pihole_password": "pw"}))
    o = load_options(str(p))
    assert (o["pihole_url"], o["pihole_password"], o["pihole_verify_tls"]) == ("http://pi.hole", "pw", False)
    assert (o["pihole_lock"], o["pc_clients"]) == ({}, {})


def test_same_failure_is_logged_once(caplog):
    ha = FakeHa(fail=3)
    w = GameLockWorker(ha.connect, {"kid-a": [ALLOW]}, retry_s=0)
    w.set("kid-a", True)
    with caplog.at_level("WARNING", logger="tk_budget.game_lock"):
        for _ in range(3):
            assert w.apply_once() is False
        assert w.apply_once() is True
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1 and "retrying every 0s" in warnings[0].getMessage()


def test_settings_page_has_the_game_lock_mode():
    page = (ROOT / "tk_budget" / "web" / "settings.html").read_text()
    assert "game_lock_mode" in page and "lock_mode_running" in page and page.count("lock_mode_left") >= 3
