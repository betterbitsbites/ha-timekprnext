"""The add-on's own dashboard ("Add to dashboard"): one card per listed kid, kept current.

tk-budget owns the storage dashboard at URL_PATH: it creates it if missing and overwrites its
config whenever the generated cards differ (manual edits there are lost; other dashboards are never
touched). Entity ids come from HA's entity registry, so renamed or old ids keep working.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from . import cards

log = logging.getLogger(__name__)

URL_PATH = "screen-time"  # storage dashboards need a "-" in the url path
TITLES = {"en": "Screen time", "de": "Bildschirmzeit"}
WS_URL = "ws://supervisor/core/websocket"

Call = Callable[..., Any]  # call(type, **fields) -> result; raises HaError on an error result


class HaError(Exception):
    pass


@dataclass
class SyncResult:
    added: list[str] = field(default_factory=list)  # kids with a card on the dashboard
    missing: list[str] = field(default_factory=list)  # listed kids HA has no (complete) entities for
    changed: bool = False  # dashboard created or its config saved


def build_config(registry: list[dict], kids: Iterable[str], style: str, lang: str,
                 title: str) -> tuple[dict, SyncResult]:
    res = SyncResult()
    view_cards = []
    for kid in kids:
        ids = cards.ids_from_registry(kid, registry)
        try:
            view_cards.append(cards.card(kid, ids.get, style, lang))
        except KeyError as e:
            log.debug("kid %s: entity %s not in HA", kid, e)
            res.missing.append(kid)
            continue
        res.added.append(kid)
    config = {"title": title, "views": [{"title": title, "path": "kids", "icon": "mdi:monitor-account",
                                         "cards": view_cards}]}
    return config, res


def sync(call: Call, kids: list[str], style: str = "builtin", lang: str = "en",
         title: str | None = None) -> SyncResult:
    if style not in cards.STYLES:
        raise ValueError(f"unknown card style {style!r}")
    if not kids:
        return SyncResult()
    title = title or TITLES.get(lang, TITLES["en"])
    config, res = build_config(call("config/entity_registry/list"), kids, style, lang, title)
    if not any(d.get("url_path") == URL_PATH for d in call("lovelace/dashboards/list")):
        call("lovelace/dashboards/create", url_path=URL_PATH, title=title, icon="mdi:monitor-account",
             show_in_sidebar=True, require_admin=False)
        res.changed = True
    try:
        current = call("lovelace/config", url_path=URL_PATH)
    except HaError:  # new dashboard: no config saved yet
        current = None
    if current != config:
        call("lovelace/config/save", url_path=URL_PATH, config=config)
        res.changed = True
    return res


class HaWebSocket:
    """Minimal HA WebSocket API client (auth + request/response) on `websocket-client`."""

    def __init__(self, token: str, url: str = WS_URL, timeout: float = 30) -> None:
        import websocket  # websocket-client; installed in the add-on image

        self._ws = websocket.create_connection(url, timeout=timeout)
        self._id = 0
        hello = json.loads(self._ws.recv())
        if hello.get("type") != "auth_required":
            raise HaError(f"unexpected greeting {hello.get('type')!r}")
        self._ws.send(json.dumps({"type": "auth", "access_token": token}))
        reply = json.loads(self._ws.recv())
        if reply.get("type") != "auth_ok":
            raise HaError(f"authentication failed: {reply.get('message', reply.get('type'))}")

    def __call__(self, type_: str, **fields: Any) -> Any:
        self._id += 1
        self._ws.send(json.dumps({"id": self._id, "type": type_, **fields}))
        while True:
            msg = json.loads(self._ws.recv())
            if msg.get("id") == self._id and msg.get("type") == "result":
                break
        if not msg.get("success"):
            err = msg.get("error") or {}
            raise HaError(f"{type_}: {err.get('code')} {err.get('message', '')}".strip())
        return msg.get("result")

    def close(self) -> None:
        self._ws.close()


class DashboardKeeper:
    """Runs sync() now and then; logs only when the outcome changes."""

    def __init__(self, kids: list[str], style: str, lang: str, title: str | None,
                 connect: Callable[[], Any]) -> None:
        self._args = (kids, style, lang, title)
        self._connect = connect
        self._last: tuple | None = None

    def run_once(self) -> SyncResult | None:
        kids, style, lang, title = self._args
        if not kids:
            return None
        try:
            ws = self._connect()
            try:
                res = sync(ws, kids, style, lang, title)
            finally:
                ws.close()
        except Exception as e:  # HA down, no permission, network: try again next time
            self._report(("error", str(e)), logging.WARNING, "dashboard update failed: %s", e)
            return None
        key = ("ok", tuple(res.added), tuple(res.missing))
        if res.changed or key != self._last:
            log.info("dashboard /%s: cards for %s%s", URL_PATH, ", ".join(res.added) or "nobody",
                     f"; no entities yet for {', '.join(res.missing)}" if res.missing else "")
        self._last = key
        return res

    def _report(self, key: tuple, level: int, msg: str, *args: Any) -> None:
        if key != self._last:
            log.log(level, msg, *args)
        self._last = key
