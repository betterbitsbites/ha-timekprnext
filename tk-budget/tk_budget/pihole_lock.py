"""Pi-hole game lock that follows the login (spec 2026-12-16-pihole-follows-login-design.md).

A kid's Pi-hole entry names a block group, whether "the PC the kid is logged in at" counts (`pc`), and
the kid's personal devices (`clients`, e.g. a smartphone). Each PC is mapped once to its Pi-hole clients
(`pc_clients`, settings page: General). One central decision per (client, group):

    in the group <=> some locked kid has an entry for the group that names the client as a personal
                     device, or has `pc` on and is logged in at a PC whose clients include it.

The reconciler applies only differences to Pi-hole, in its own thread, and retries failures.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any, Collection, Mapping, Sequence

log = logging.getLogger(__name__)

RETRY_S = 30
NOBODY = "nobody locked there"


@dataclass(frozen=True)
class PiholeEntry:
    group: str
    pc: bool = False  # the PC the kid is logged in at
    clients: tuple[str, ...] = ()  # the kid's own devices: IP address, host name or comment

    def label(self) -> str:
        parts = (["the PC it is logged in at"] if self.pc else []) + list(self.clients)
        return f"Pi-hole {self.group}: {', '.join(parts)}"


def _key(client: str) -> str:
    return client.strip().lower()


def wanted(entries: Mapping[str, Sequence[PiholeEntry]], pc_clients: Mapping[str, Sequence[str]],
           locked: Mapping[str, bool], at_pc: Collection[tuple[str, str]]) -> dict[tuple[str, str], str | None]:
    """(client, group) -> why it is in the group, or None: out. Covers every pair the entries reach."""
    pcs = {host: [_key(c) for c in cs if c.strip()] for host, cs in pc_clients.items()}
    out: dict[tuple[str, str], str | None] = {}
    for kid, kid_entries in entries.items():
        for e in kid_entries:
            for c in e.clients:
                out.setdefault((_key(c), e.group), None)
            if e.pc:
                for cs in pcs.values():
                    for c in cs:
                        out.setdefault((c, e.group), None)
    for kid in sorted(entries):
        if not locked.get(kid):
            continue
        for e in entries[kid]:
            for c in e.clients:
                out[(_key(c), e.group)] = out.get((_key(c), e.group)) or f"{kid}'s device"
            if e.pc:
                for host, k in sorted(at_pc):
                    if k != kid:
                        continue
                    for c in pcs.get(host, []):
                        out[(c, e.group)] = out.get((c, e.group)) or f"{kid} locked at {host}"
    return out


class PiholeReconciler:
    def __init__(self, pihole: Any, entries: Mapping[str, Sequence[PiholeEntry]],
                 pc_clients: Mapping[str, Sequence[str]], retry_s: float = RETRY_S) -> None:
        self._pihole = pihole  # tk_budget.pihole.PiHole
        self._entries = {k: list(v) for k, v in entries.items() if v}
        self._pc_clients = {h: list(v) for h, v in pc_clients.items()}
        self._retry_s = retry_s
        self._locked: dict[str, bool] = {}
        self._at_pc: frozenset[tuple[str, str]] = frozenset()
        self._applied: dict[tuple[str, str], bool] = {}  # what Pi-hole was last set to
        self._pending: dict[tuple[str, str], tuple[bool, str]] = {}  # (client, group) -> (member, reason)
        self._failed: dict[tuple[str, str], str] = {}
        self._inflight: tuple[tuple[str, str], bool] | None = None  # the change being applied right now
        self._cond = threading.Condition()

    def set_locked(self, kid: str, locked: bool) -> None:
        """A kid's lock state (called under the service lock: never blocks on Pi-hole)."""
        with self._cond:
            self._locked[kid] = locked
            self._recompute()

    def set_presence(self, at_pc: Collection[tuple[str, str]]) -> None:
        """Who is logged in (and at the PC) where: (host, kid) pairs."""
        with self._cond:
            self._at_pc = frozenset(at_pc)
            self._recompute()

    def _recompute(self) -> None:
        for key, reason in wanted(self._entries, self._pc_clients, self._locked, self._at_pc).items():
            member = reason is not None
            current = self._applied.get(key)
            if self._inflight and self._inflight[0] == key:
                current = self._inflight[1]  # what Pi-hole will be once the running call is done
            if current == member:
                self._pending.pop(key, None)
            else:
                self._pending[key] = (member, reason or NOBODY)
        self._cond.notify()

    def apply_once(self) -> bool | None:
        """Apply one pending change: True applied, False failed (stays pending), None nothing pending."""
        with self._cond:
            if not self._pending:
                return None
            key, (member, reason) = next(iter(self._pending.items()))
            self._inflight = (key, member)
        client, group = key
        try:
            self._pihole.set_group(client, group, member)
        except Exception as e:
            text = f"Pi-hole {client} {'into' if member else 'out of'} group {group} failed, " \
                   f"retrying every {self._retry_s:g}s: {e}"
            (log.debug if self._failed.get(key) == text else log.warning)(text)
            self._failed[key] = text
            with self._cond:  # to the back, so one bad client does not hold up the others
                self._inflight = None
                if self._pending.get(key, (None,))[0] == member:
                    self._pending[key] = self._pending.pop(key)
            return False
        with self._cond:
            self._inflight = None
            self._applied[key] = member
            if self._pending.get(key, (None,))[0] == member:  # a newer state that came meanwhile stays
                del self._pending[key]
        self._failed.pop(key, None)
        log.info("Pi-hole %s %s group %s (%s)", client, "in" if member else "out of", group, reason)
        return True

    def _loop(self) -> None:
        while True:
            with self._cond:
                while not self._pending:
                    self._cond.wait()
            if self.apply_once() is False:
                with self._cond:
                    self._cond.wait(self._retry_s)

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self._loop, name="pihole-lock", daemon=True)
        t.start()
        return t
