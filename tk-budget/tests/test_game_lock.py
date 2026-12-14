"""GameLockWorker: switches a kid's HA entities when the game lock changes."""

import json
from pathlib import Path

from tk_budget.game_lock import GameLockWorker
from tk_budget.main import load_options, start_game_lock

ROOT = Path(__file__).resolve().parents[1]

ENTITIES = {"kid-a": ["switch.pfsense_rule_games_kid_a", "switch.pihole_group_kid_a"]}


class FakeHa:
    def __init__(self, fail: int = 0, bad: set[str] = frozenset()):
        self.calls: list[dict] = []
        self.fail = fail  # connects that raise before calls go through
        self.bad = bad  # entities HA refuses
        self.closed = 0

    def connect(self):
        if self.fail:
            self.fail -= 1
            raise ConnectionError("HA not reachable")
        return self

    def __call__(self, type_, **kw):
        if self.bad & set(kw["service_data"]["entity_id"]):
            raise RuntimeError("entity not found")
        self.calls.append({"type": type_, **kw})
        return None

    def close(self):
        self.closed += 1


def call(service):
    return {"type": "call_service", "domain": "homeassistant", "service": service,
            "service_data": {"entity_id": ENTITIES["kid-a"]}}


def test_lock_turns_entities_off_unlock_on():
    ha = FakeHa()
    w = GameLockWorker(ha.connect, ENTITIES)
    w.set("kid-a", True)
    assert w.apply_once() is True
    w.set("kid-a", False)
    assert w.apply_once() is True
    assert ha.calls == [call("turn_off"), call("turn_on")]
    assert ha.closed == 2
    assert w.apply_once() is None


def test_kid_without_entities_makes_no_call():
    ha = FakeHa()
    w = GameLockWorker(ha.connect, ENTITIES)
    w.set("kid-b", True)
    assert w.apply_once() is None
    assert ha.calls == []


def test_failed_call_is_retried_and_newest_wins():
    ha = FakeHa(fail=1)
    w = GameLockWorker(ha.connect, ENTITIES)
    w.set("kid-a", True)
    assert w.apply_once() is False          # HA down: stays pending
    w.set("kid-a", False)                   # newer state replaces the pending one
    assert w.apply_once() is True
    assert ha.calls == [call("turn_on")]
    assert w.apply_once() is None


def test_one_failing_kid_does_not_block_the_others():
    ha = FakeHa(bad={"switch.typo"})
    w = GameLockWorker(ha.connect, {"kid-a": ["switch.typo"], "kid-b": ["switch.b"]})
    w.set("kid-a", True)
    w.set("kid-b", True)
    assert w.apply_once() is False          # kid-a fails and goes to the back
    assert w.apply_once() is True           # kid-b is applied anyway
    assert [c["service_data"]["entity_id"] for c in ha.calls] == [["switch.b"]]
    assert w.apply_once() is False          # kid-a keeps being retried


def test_game_lock_option_parsing(tmp_path):
    p = tmp_path / "options.json"
    p.write_text(json.dumps({"game_lock": [
        {"kid": "kid-a", "entity": "switch.a"}, {"kid": "kid-a", "entity": " switch.b "},
        {"kid": "Bad Kid", "entity": "switch.c"}, {"kid": "kid-b", "entity": ""}, "junk"]}))
    assert load_options(str(p))["game_lock"] == {"kid-a": ["switch.a", "switch.b"]}
    p.write_text(json.dumps({}))
    assert load_options(str(p))["game_lock"] == {}


def test_config_yaml_and_translations_have_game_lock():
    text = (ROOT / "config.yaml").read_text()
    assert "  game_lock: []\n" in text
    assert "  game_lock:\n    - kid: str\n      entity: str\n" in text
    for lang in ("en", "de"):
        assert "  game_lock:\n    name:" in (ROOT / "translations" / f"{lang}.yaml").read_text()


class Svc:
    def __init__(self):
        self.listener = None

    def set_game_lock_listener(self, fn):
        self.listener = fn


def test_start_game_lock_needs_entries_and_token():
    svc = Svc()
    assert start_game_lock({"game_lock": {}}, {"SUPERVISOR_TOKEN": "t"}, svc) is None
    assert start_game_lock({"game_lock": ENTITIES}, {}, svc) is None
    assert svc.listener is None
    worker = start_game_lock({"game_lock": ENTITIES}, {"SUPERVISOR_TOKEN": "t"}, svc)
    assert isinstance(worker, GameLockWorker) and svc.listener == worker.set
