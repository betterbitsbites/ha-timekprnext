"""Game lock (spec 2026-12-14-game-lock-switches-design.md): when a kid's time is up, switch HA entities
or call HA actions, and undo it when time is available again.

BudgetService reports each change of a kid's lock state. The worker applies it to each of the kid's
targets over the HA WebSocket API, in its own thread. A target is either
- an entity, turned off when locked (an allow rule) or, with on_when_locked, on (a block rule); or
- an action ("domain.name") with data, where the values "$locked" and "$unlocked" become true/false; or
- a Pi-hole client and group (add-on options pihole_*): the client is in the group while locked.
A target can be limited to one direction (`when`), e.g. a firewall state reset only on lock.
A kid's targets run in their configured order: a later one waits until the earlier ones are done.
A failed target stays pending and is retried; a newer state replaces a pending one.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from . import discovery

log = logging.getLogger(__name__)

RETRY_S = 30
_ACTION_RE = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
LOCKED, UNLOCKED = "$locked", "$unlocked"
WHEN = ("both", "locked", "unlocked")


@dataclass(frozen=True)
class Target:
    entity: str | None = None
    on_when_locked: bool = False
    action: str | None = None  # "domain.name", e.g. script.pihole_clients_set_group
    data: Mapping[str, Any] = field(default_factory=dict)
    when: str = "both"  # both, or only on lock / only on unlock
    pihole_client: str | None = None  # IP, host name or comment of a Pi-hole client
    pihole_group: str | None = None

    def applies(self, locked: bool) -> bool:
        return self.when in ("both", "locked" if locked else "unlocked")

    def call(self, locked: bool) -> tuple[str, str, dict]:
        """(domain, service, service_data) that applies `locked` to this target."""
        if self.entity:
            on = locked == self.on_when_locked
            return "homeassistant", "turn_on" if on else "turn_off", {"entity_id": self.entity}
        domain, service = self.action.split(".", 1)
        return domain, service, _fill(dict(self.data), locked)

    def label(self) -> str:
        if self.pihole_client:
            text = f"Pi-hole {self.pihole_client}: {self.pihole_group}"
            return text if self.when == "both" else f"{text} (when {self.when})"
        if self.entity:
            return f"{self.entity} ({'on' if self.on_when_locked else 'off'} when locked)"
        return self.action if self.when == "both" else f"{self.action} (when {self.when})"


def _fill(node: Any, locked: bool) -> Any:
    if node == LOCKED:
        return locked
    if node == UNLOCKED:
        return not locked
    if isinstance(node, dict):
        return {k: _fill(v, locked) for k, v in node.items()}
    if isinstance(node, list):
        return [_fill(v, locked) for v in node]
    return node


def _text(item: Mapping, key: str) -> str:
    v = item.get(key)
    return str(v).strip() if v is not None else ""


def target_from_option(item: object) -> tuple[str, Target]:
    """One entry of the option game_lock -> (kid, target); ValueError says what is wrong."""
    if not isinstance(item, dict):
        raise ValueError("not an entry with kid and entity or action")
    kid = _text(item, "kid")
    if not discovery.valid_kid(kid):
        raise ValueError(f"kid {kid!r} is not a valid Linux user name")
    entity, action, data = _text(item, "entity"), _text(item, "action"), _text(item, "data")
    client, group = _text(item, "pihole_client"), _text(item, "pihole_group")
    when = _text(item, "when") or "both"
    if when not in WHEN:
        raise ValueError(f"when {when!r} is not one of {', '.join(WHEN)}")
    if client or group:
        if not (client and group):
            raise ValueError("give both pihole_client and pihole_group")
        if entity or action:
            raise ValueError("give either entity, action or pihole_client")
        return kid, Target(pihole_client=client, pihole_group=group, when=when)
    if bool(entity) == bool(action):
        raise ValueError("give either entity, action or pihole_client")
    if entity:
        return kid, Target(entity=entity, on_when_locked=item.get("on_when_locked") is True, when=when)
    if not _ACTION_RE.fullmatch(action):
        raise ValueError(f"action {action!r} is not like script.name")
    try:
        parsed = json.loads(data) if data else {}
    except json.JSONDecodeError as e:
        raise ValueError(f"data is not JSON: {e}") from None
    if not isinstance(parsed, dict):
        raise ValueError("data must be a JSON object, like {\"enable\": \"$locked\"}")
    return kid, Target(action=action, data=parsed, when=when)


class GameLockWorker:
    def __init__(self, connect: Callable[[], Any], targets: Mapping[str, Sequence[Target]],
                 retry_s: float = RETRY_S, pihole: Any = None) -> None:
        self._connect = connect
        self._pihole = pihole  # tk_budget.pihole.PiHole, for Pi-hole targets
        self._targets = {kid: list(ts) for kid, ts in targets.items() if ts}
        self._retry_s = retry_s
        self._pending: dict[tuple[str, int], bool] = {}  # (kid, target index) -> lock state to apply
        self._failed: dict[tuple[str, int], str] = {}  # last failure per target: logged once, not every retry
        self._cond = threading.Condition()

    def set(self, kid: str, locked: bool) -> None:
        """Queue a kid's new lock state (called under the service lock: never blocks on HA)."""
        if kid not in self._targets:
            return
        with self._cond:
            for i, target in enumerate(self._targets[kid]):
                if target.applies(locked):
                    self._pending[(kid, i)] = locked
                else:  # e.g. a state reset still pending from the lock: not wanted any more
                    self._pending.pop((kid, i), None)
            self._cond.notify()

    def apply_once(self) -> bool | None:
        """Apply one pending target: True applied, False failed (stays pending), None nothing pending."""
        with self._cond:
            if not self._pending:
                return None
            kid = next(iter(self._pending))[0]
            i = min(j for k, j in self._pending if k == kid)  # a kid's targets in their order
            key = (kid, i)
            locked = self._pending[key]
        target = self._targets[kid][i]
        state = "on" if locked else "off"
        try:
            done = self._apply(target, locked)
        except Exception as e:
            text = f"game lock {state} for {kid}: {target.label()} failed, retrying every {self._retry_s:g}s: {e}"
            (log.debug if self._failed.get(key) == text else log.warning)(text)
            self._failed[key] = text
            with self._cond:  # to the back, so one bad target does not hold up the others
                if self._pending.get(key) == locked:
                    del self._pending[key]
                    self._pending[key] = locked
            return False
        with self._cond:
            if self._pending.get(key) == locked:  # a newer state that came meanwhile stays pending
                del self._pending[key]
        self._failed.pop(key, None)
        log.info("game lock %s for %s: %s", state, kid, done)
        return True

    def _apply(self, target: Target, locked: bool) -> str:
        """Apply one target; returns what was done, for the log."""
        if target.pihole_client:
            entries = self._pihole.set_group(target.pihole_client, target.pihole_group, locked)
            return f"Pi-hole {', '.join(entries)} {'in' if locked else 'out of'} group {target.pihole_group}"
        domain, service, data = target.call(locked)
        ws = self._connect()
        try:
            ws("call_service", domain=domain, service=service, service_data=data)
        finally:
            ws.close()
        return f"{domain}.{service} {json.dumps(data, sort_keys=True)}"

    def _loop(self) -> None:
        while True:
            with self._cond:
                while not self._pending:
                    self._cond.wait()
            if self.apply_once() is False:
                with self._cond:
                    self._cond.wait(self._retry_s)

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self._loop, name="game-lock", daemon=True)
        t.start()
        return t
