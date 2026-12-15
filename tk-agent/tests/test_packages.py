"""Package management: the kid's membership in group tk-pkg (add-on option experimental.package_manager)."""
import grp
import logging
from datetime import datetime, timedelta

import pytest

from tk_agent.agent import Agent
from tk_agent.packages import GROUP, RULE_PATH, PackageAccess
from tk_protocol import topics
from tk_protocol.payloads import Sessions, Settings

from test_agent import HOST, KID, USER, FakeSessions, env, sess  # noqa: F401 (fixture)


class Fake:
    def __init__(self, members=(), group=True, rule=True, rc=0):
        self.members, self.group, self.rule, self.rc = set(members), group, rule, rc
        self.calls: list[list[str]] = []

    def getgrnam(self, name):
        assert name == GROUP
        if not self.group:
            raise KeyError(name)
        return grp.struct_group(("tk-pkg", "x", 990, sorted(self.members)))

    def exists(self, path):
        assert path == RULE_PATH
        return self.rule

    def run(self, argv):
        self.calls.append(argv)
        if self.rc == 0:
            (self.members.add if argv[1] == "-a" else self.members.discard)(argv[2])
        return self.rc

    def access(self):
        return PackageAccess(run=self.run, getgrnam=self.getgrnam, exists=self.exists)


def test_state_missing_without_rule_or_group():
    assert Fake(rule=False).access().state("kid") == "missing"
    assert Fake(group=False).access().state("kid") == "missing"


def test_state_by_membership():
    f = Fake(members=["kid"])
    assert f.access().state("kid") == "on" and f.access().state("other") == "off"


def test_set_runs_gpasswd():
    f = Fake()
    a = f.access()
    assert a.set("kid", True) == "on" and a.set("kid", False) == "off"
    assert f.calls == [["gpasswd", "-a", "kid", GROUP], ["gpasswd", "-d", "kid", GROUP]]


def test_set_failure_keeps_state_and_logs(caplog):
    f = Fake(rc=3)
    with caplog.at_level(logging.WARNING):
        assert f.access().set("kid", True) == "off"
    assert "gpasswd" in caplog.text


def test_set_when_missing_runs_nothing():
    f = Fake(rule=False)
    assert f.access().set("kid", True) == "missing" and f.calls == []


# --- the agent -----------------------------------------------------------------------------------------

@pytest.fixture
def penv(env):
    agent, bus, tk, clock = env
    fake = Fake(members=[USER])            # left over from before the restart
    fs = FakeSessions()
    fs.by_user[USER] = [sess("2")]
    agent = Agent(agent.cfg, bus, tk, agent._meter_factory, clock, fs, packages=fake.access())
    agent.start()
    return agent, bus, clock, fake


def settings(bus, clock, on=True, until=None):
    s = Settings(time_up_action="lock", packages=on, packages_until=0 if until is None else until)
    bus.publish(topics.settings(KID), s.to_json(), retain=True)


def reported(bus):
    return Sessions.from_json(bus.retained[topics.sessions(HOST, KID)]).packages


def test_no_settings_yet_takes_the_kid_out(penv):
    agent, bus, clock, fake = penv
    agent.tick()
    assert USER not in fake.members and reported(bus) == "off"


def test_on_without_end_and_until_in_the_future(penv):
    agent, bus, clock, fake = penv
    settings(bus, clock)
    agent.tick()
    assert USER in fake.members and reported(bus) == "on"
    end = int((clock.now() + timedelta(hours=1)).timestamp())
    settings(bus, clock, until=end)
    agent.tick()
    assert USER in fake.members
    clock.set(clock.now() + timedelta(hours=1, seconds=1))   # the end, also without Home Assistant
    agent.tick()
    assert USER not in fake.members and reported(bus) == "off"


def test_switched_off(penv):
    agent, bus, clock, fake = penv
    settings(bus, clock)
    agent.tick()
    settings(bus, clock, on=False)
    agent.tick()
    assert USER not in fake.members
    n = len(fake.calls)
    agent.tick()
    assert len(fake.calls) == n            # nothing to change: no gpasswd


def test_not_set_up_is_reported(env):
    agent, bus, tk, clock = env
    fake = Fake(rule=False)
    fs = FakeSessions()
    fs.by_user[USER] = [sess("2")]
    agent = Agent(agent.cfg, bus, tk, agent._meter_factory, clock, fs, packages=fake.access())
    agent.start()
    settings(bus, clock)
    agent.tick()
    assert fake.calls == [] and reported(bus) == "missing"
