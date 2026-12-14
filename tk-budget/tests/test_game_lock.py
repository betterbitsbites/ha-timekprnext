"""GameLockWorker: switches a kid's HA entities when the game lock changes."""

from tk_budget.game_lock import GameLockWorker

ENTITIES = {"kid-a": ["switch.pfsense_rule_games_kid_a", "switch.pihole_group_kid_a"]}


class FakeHa:
    def __init__(self, fail: int = 0):
        self.calls: list[dict] = []
        self.fail = fail  # connects that raise before calls go through
        self.closed = 0

    def connect(self):
        if self.fail:
            self.fail -= 1
            raise ConnectionError("HA not reachable")
        return self

    def __call__(self, type_, **kw):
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
