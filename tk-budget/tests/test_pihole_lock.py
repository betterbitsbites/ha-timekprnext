"""Pi-hole game lock follows the login (spec 2026-12-16-pihole-follows-login-design.md)."""

import pytest

from tk_budget.game_lock import Target, target_from_option
from tk_budget.pihole_lock import PiholeEntry, PiholeReconciler, wanted

PCS = {"pc1": ["kid-a-desktop"], "pc2": ["kid-b-desktop", "192.0.2.12"]}
GAMES = PiholeEntry("block-games", pc=True, clients=("kid-a-phone",))
ENTRIES = {"kid-a": [GAMES], "kid-b": [PiholeEntry("block-games", pc=True)]}


def ins(w):
    """The (client, group) pairs that are wanted in their group."""
    return {k for k, reason in w.items() if reason}


def test_nobody_locked_everything_out():
    w = wanted(ENTRIES, PCS, {}, {("pc1", "kid-a")})
    assert ins(w) == set()
    assert set(w) == {("kid-a-desktop", "block-games"), ("kid-b-desktop", "block-games"),
                      ("192.0.2.12", "block-games"), ("kid-a-phone", "block-games")}


def test_locked_kid_at_a_siblings_pc_blocks_that_pc_not_its_own():
    w = wanted(ENTRIES, PCS, {"kid-a": True}, {("pc2", "kid-a")})
    assert ins(w) == {("kid-b-desktop", "block-games"), ("192.0.2.12", "block-games"),
                      ("kid-a-phone", "block-games")}
    assert w[("kid-b-desktop", "block-games")] == "kid-a locked at pc2"
    assert w[("kid-a-phone", "block-games")] == "kid-a's device"


def test_sibling_at_the_locked_kids_pc_is_not_blocked():
    w = wanted(ENTRIES, PCS, {"kid-a": True}, {("pc1", "kid-b")})
    assert ("kid-a-desktop", "block-games") not in ins(w)


def test_two_kids_at_one_pc_one_locked_blocks():
    w = wanted(ENTRIES, PCS, {"kid-a": False, "kid-b": True}, {("pc1", "kid-a"), ("pc1", "kid-b")})
    assert ("kid-a-desktop", "block-games") in ins(w)


def test_personal_devices_follow_the_kid_without_login():
    w = wanted(ENTRIES, PCS, {"kid-a": True}, set())
    assert ins(w) == {("kid-a-phone", "block-games")}


def test_pc_without_clients_and_unknown_hosts_are_ignored():
    w = wanted(ENTRIES, {"pc9": []}, {"kid-a": True}, {("pc1", "kid-a"), ("pc9", "kid-a")})
    assert ins(w) == {("kid-a-phone", "block-games")}


def test_clients_compare_without_case():
    w = wanted({"kid-a": [PiholeEntry("block-games", clients=("Kid-A-Phone",))]},
               {"pc1": ["kid-a-phone"]}, {"kid-a": True}, set())
    assert ins(w) == {("kid-a-phone", "block-games")}


# --- entries from the settings ---------------------------------------------------------------------

def test_entry_from_settings():
    kid, e = target_from_option({"kid": "kid-a", "pihole_group": "block-games", "pihole_pc": True,
                                 "pihole_clients": [" kid-a-phone ", "", "kid-a-tablet"]})
    assert (kid, e) == ("kid-a", PiholeEntry("block-games", pc=True, clients=("kid-a-phone", "kid-a-tablet")))


def test_old_entry_is_a_personal_device():
    kid, e = target_from_option({"kid": "kid-a", "pihole_client": "kid-a-desktop", "pihole_group": "block-games",
                                 "when": "both"})
    assert e == PiholeEntry("block-games", pc=False, clients=("kid-a-desktop",))


@pytest.mark.parametrize("item, error", [
    ({"kid": "kid-a", "pihole_group": "block-games"}, "pihole_pc or a client"),
    ({"kid": "kid-a", "pihole_pc": True}, "pihole_group"),
    ({"kid": "kid-a", "pihole_group": "g", "pihole_pc": True, "entity": "switch.x"}, "either"),
    ({"kid": "kid-a", "pihole_group": "g", "pihole_clients": "kid-a-phone"}, "list"),
])
def test_entry_errors(item, error):
    with pytest.raises(ValueError, match=error):
        target_from_option(item)


def test_entity_entries_unchanged():
    assert target_from_option({"kid": "kid-a", "entity": "switch.x"}) == ("kid-a", Target(entity="switch.x"))


# --- reconciler ------------------------------------------------------------------------------------

class FakePiHole:
    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    def set_group(self, client, group, member):
        self.calls.append((client, group, member))
        if client in self.fail:
            raise OSError("not reachable")
        return [client]


def drain(r):
    while r.apply_once() is not None and r._pending:
        pass


def test_first_computation_applies_everything_then_only_differences():
    ph = FakePiHole()
    r = PiholeReconciler(ph, ENTRIES, PCS, retry_s=0)
    r.set_presence({("pc1", "kid-a")})
    drain(r)
    assert sorted(ph.calls) == sorted([(c, "block-games", False) for c in
                                       ("kid-a-desktop", "kid-b-desktop", "192.0.2.12", "kid-a-phone")])
    ph.calls.clear()
    r.set_locked("kid-a", True)
    drain(r)
    assert sorted(ph.calls) == [("kid-a-desktop", "block-games", True), ("kid-a-phone", "block-games", True)]
    ph.calls.clear()
    r.set_presence({("pc1", "kid-a")})                 # unchanged: nothing to do
    assert r.apply_once() is None and ph.calls == []


def test_kid_moves_to_another_pc():
    ph = FakePiHole()
    r = PiholeReconciler(ph, ENTRIES, PCS, retry_s=0)
    r.set_locked("kid-a", True)
    r.set_presence({("pc1", "kid-a")})
    drain(r)
    ph.calls.clear()
    r.set_presence({("pc2", "kid-a")})
    drain(r)
    assert sorted(ph.calls) == [("192.0.2.12", "block-games", True), ("kid-a-desktop", "block-games", False),
                                ("kid-b-desktop", "block-games", True)]


def test_failure_retries_and_newer_state_replaces_pending():
    ph = FakePiHole(fail={"kid-a-phone"})
    r = PiholeReconciler(ph, {"kid-a": [PiholeEntry("block-games", clients=("kid-a-phone",))]}, {}, retry_s=0)
    r.set_locked("kid-a", True)
    assert r.apply_once() is False
    assert r._pending == {("kid-a-phone", "block-games"): (True, "kid-a's device")}
    r.set_locked("kid-a", False)
    assert r._pending == {("kid-a-phone", "block-games"): (False, "nobody locked there")}
    ph.fail.clear()
    assert r.apply_once() is True and r.apply_once() is None
    assert ph.calls[-1] == ("kid-a-phone", "block-games", False)


def test_presence_of_kids_without_entries_makes_no_calls():
    ph = FakePiHole()
    r = PiholeReconciler(ph, ENTRIES, PCS, retry_s=0)
    r.set_presence(set())
    drain(r)
    ph.calls.clear()
    r.set_presence({("pc1", "kid-c")})
    assert r.apply_once() is None and ph.calls == []


def test_state_flipping_back_during_a_running_call_is_not_lost():
    r = None

    class Flip(FakePiHole):
        def set_group(self, client, group, member):
            if member:                                   # while Pi-hole is being set, time is back
                r.set_locked("kid-a", False)
            return super().set_group(client, group, member)

    ph = Flip()
    r = PiholeReconciler(ph, {"kid-a": [PiholeEntry("block-games", clients=("kid-a-phone",))]}, {}, retry_s=0)
    r.set_locked("kid-a", False)
    drain(r)
    r.set_locked("kid-a", True)
    drain(r)
    assert ph.calls[-1] == ("kid-a-phone", "block-games", False)


# --- the service reports who is at which PC --------------------------------------------------------

from tk_protocol import topics  # noqa: E402

from test_service import KID, env, presence  # noqa: E402,F401


def test_service_presence_listener(env):
    bus, store, clock, svc = env
    seen = []
    svc.set_presence_listener(seen.append)
    assert seen == [frozenset()]
    presence(bus, "pc1")
    assert seen[-1] == frozenset({("pc1", KID)})
    presence(bus, "pc1")                               # unchanged: no call
    assert len(seen) == 2
    presence(bus, "pc1", count=1, locked=1)            # screen locked: not at the PC
    assert seen[-1] == frozenset()
    presence(bus, "pc1")
    bus.publish(topics.status("pc1"), "offline", retain=True)
    assert seen[-1] == frozenset()
