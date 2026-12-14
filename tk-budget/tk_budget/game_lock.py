"""Game lock (spec 2026-12-14-game-lock-switches-design.md): switch a kid's HA entities off when its
time is up and on again when time is available.

BudgetService reports each change of a kid's lock state; the worker calls `homeassistant.turn_off` or
`turn_on` for the kid's configured entities over the HA WebSocket API, in its own thread. A failed
call stays pending and is retried; a newer state of the same kid replaces a pending one.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Mapping, Sequence

log = logging.getLogger(__name__)

RETRY_S = 30


class GameLockWorker:
    def __init__(self, connect: Callable[[], Any], entities: Mapping[str, Sequence[str]],
                 retry_s: float = RETRY_S) -> None:
        self._connect = connect
        self._entities = {kid: list(ids) for kid, ids in entities.items() if ids}
        self._retry_s = retry_s
        self._pending: dict[str, bool] = {}  # kid -> lock state still to apply
        self._cond = threading.Condition()

    def set(self, kid: str, locked: bool) -> None:
        """Queue a kid's new lock state (called under the service lock: never blocks on HA)."""
        if kid not in self._entities:
            return
        with self._cond:
            self._pending[kid] = locked
            self._cond.notify()

    def apply_once(self) -> bool | None:
        """Apply one pending kid: True applied, False failed (stays pending), None nothing pending."""
        with self._cond:
            if not self._pending:
                return None
            kid, locked = next(iter(self._pending.items()))
        service = "turn_off" if locked else "turn_on"
        try:
            ws = self._connect()
            try:
                ws("call_service", domain="homeassistant", service=service,
                   service_data={"entity_id": self._entities[kid]})
            finally:
                ws.close()
        except Exception as e:
            log.warning("game lock %s for %s failed, retrying in %ss: %s", service, kid, self._retry_s, e)
            with self._cond:  # to the back, so one kid's bad entity does not hold up the others
                if self._pending.get(kid) == locked:
                    del self._pending[kid]
                    self._pending[kid] = locked
            return False
        with self._cond:
            if self._pending.get(kid) == locked:  # a newer state that came meanwhile stays pending
                del self._pending[kid]
        log.info("game lock %s: %s %s", "on" if locked else "off", service, ", ".join(self._entities[kid]))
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
        t = threading.Thread(target=self._loop, name="game-lock", daemon=True)
        t.start()
        return t
