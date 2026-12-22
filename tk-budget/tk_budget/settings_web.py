"""The page "Screen time settings": HA ingress serves it in the sidebar (administrators only).

One HTML page (web/settings.html) and a small JSON API on the ingress port. Only the Supervisor's
ingress proxy may connect; HA has checked the user before. A good save stores the settings document
and calls `on_change` (main re-executes the add-on's process so every part picks the change up).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import urllib.parse
from collections.abc import Callable, Collection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import discovery
from . import settings_doc as sd
from .play_groups import PlayGroup, group_matching, mask_for, masks_of, parse_play_groups

log = logging.getLogger(__name__)

INGRESS_PEERS = ("172.30.32.2",)  # the Supervisor's ingress proxy
MAX_BODY = 256 * 1024
PAGE = Path(__file__).with_name("web") / "settings.html"
_KID_PATH = re.compile(r"^/api/kid/([^/]+)$")


class SettingsApi:
    def __init__(self, store: Any, service: Any, on_change: Callable[[], None],
                 pihole: Callable[[str, str, bool], Any] | None = None,
                 sensors: Callable[[], list[str]] | None = None) -> None:
        self._store, self._service, self._on_change = store, service, on_change
        self._pihole = pihole
        self._sensors = sensors or (lambda: [])
        self._lock = threading.Lock()

    def _doc(self) -> dict:
        # migrated on every read: a document stored by an older version lacks newer sections
        return sd.migrate(self._store.get_config() or {})

    def config(self) -> dict:
        doc = self._doc()
        kids = self._store.kids()
        hosts = {k: self._store.hosts_of(k) for k in set(kids) | set(sd.kids_in(doc))}
        return {"lang": doc.get("dashboard_language", "en"), "view": sd.view(doc, kids, hosts),
                "experimental_keys": list(sd.EXPERIMENTAL_DEFAULTS), "advanced_keys": list(sd.ADVANCED_FEATURES)}

    def _save(self, doc: dict, what: str) -> None:
        self._store.set_config(doc)
        log.info("settings saved (%s); reloading", what)
        self._on_change()

    def put_general(self, body: dict) -> None:
        with self._lock:
            self._save(sd.apply_general(self._doc(), body), "general")

    def put_kid(self, kid: str, body: dict) -> None:
        with self._lock:
            self._save(sd.apply_kid(self._doc(), kid, body), kid)

    def delete_kid(self, kid: str) -> None:
        if not discovery.valid_kid(kid):
            raise sd.SettingsError("kid", f"{kid!r} is not a valid Linux user name")
        with self._lock:
            self._service.remove_kid(kid)
            self._save(sd.remove_kid(self._doc(), kid), f"removed {kid}")

    def pihole(self) -> dict:
        doc = self._doc()
        if not doc.get("pihole_url"):
            return {"error": "no Pi-hole address on the tab General", "groups": [], "clients": []}
        if self._pihole is None:
            return {"error": "Pi-hole not available", "groups": [], "clients": []}
        try:
            return self._pihole(doc["pihole_url"], doc.get("pihole_password", ""),
                                doc.get("pihole_verify_tls", False)).choices()
        except Exception as e:
            return {"error": str(e), "groups": [], "clients": []}

    # --- played without play time (spec 2026-12-22-unmatched-games-design.md) -------------------

    def _play_groups(self, doc: dict) -> list[PlayGroup]:
        return parse_play_groups(doc.get("play_groups"))

    def unmatched(self) -> dict:
        """Programs played without play time, for every kid, while the feature Play time is on. A row
        whose mask is already in a group is left out."""
        doc = self._doc()
        if not doc.get("advanced", {}).get("play_time"):
            return {"rows": []}
        groups = self._play_groups(doc)
        masked = set(masks_of(groups))
        rows = []
        for kid in self._store.kids():
            for r in self._store.unmatched(kid):
                mask = mask_for(r["exe"])
                if mask is not None and mask in masked:
                    continue
                g = group_matching(r["exe"], groups)
                rows.append({**r, "kid": kid, "mask": mask, "group": g.name if g else None})
        return {"rows": rows}

    @staticmethod
    def _kid_exe(body: dict) -> tuple[str, str]:
        kid, exe = body.get("kid"), body.get("exe")
        if not isinstance(kid, str) or not discovery.valid_kid(kid):
            raise sd.SettingsError("kid", "not a valid Linux user name")
        if not isinstance(exe, str) or not exe.startswith("/"):
            raise sd.SettingsError("exe", "a program path")
        return kid, exe

    def unmatched_add(self, body: dict) -> None:
        kid, exe = self._kid_exe(body)
        mask = mask_for(exe)
        if mask is None:
            raise sd.SettingsError("exe", "this program runs many games; switch on the matching group instead")
        group = str(body.get("group") or "")
        with self._lock:
            doc = sd.add_mask(self._doc(), group, mask)
            # the parent wants this game counted for this kid: its group's switch goes on (read after the reload)
            slug = re.sub(r"[^a-z0-9]+", "_", group.strip().lower()).strip("_")
            self._store.set_setting(kid, discovery.PLAY_GROUP_PREFIX + slug, "ON")
            self._save(doc, f"mask {mask}")

    def unmatched_ignore(self, body: dict) -> None:
        kid, exe = self._kid_exe(body)
        self._store.ignore_unmatched(kid, exe)

    def unmatched_play(self, body: dict) -> None:
        kid = body.get("kid")
        if not isinstance(kid, str) or not discovery.valid_kid(kid):
            raise sd.SettingsError("kid", "not a valid Linux user name")
        g = next((g for g in self._play_groups(self._doc()) if g.name == body.get("group")), None)
        if g is None:
            raise sd.SettingsError("group", "no such play group")
        self._service.switch_play_group(kid, g.slug)

    def sensors(self) -> dict:
        try:
            return {"sensors": sorted(self._sensors())}
        except Exception as e:
            log.warning("could not list the sensors: %s", e)
            return {"sensors": []}


class _Handler(BaseHTTPRequestHandler):
    server: "_Server"
    timeout = 15

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - stdlib signature
        pass

    def _send(self, status: int, body: Any, ctype: str = "application/json") -> None:
        raw = (json.dumps(body) if ctype == "application/json" else body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _allowed(self) -> bool:
        if self.client_address[0] in self.server.allowed:
            return True
        self._send(403, {"error": "only through Home Assistant"})
        return False

    def _body(self) -> dict | None:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            self._send(413, {"error": "too large"})
            return None
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            self._send(400, {"error": "not JSON"})
            return None
        if not isinstance(data, dict):
            self._send(400, {"error": "not an object"})
            return None
        return data

    def _path(self) -> str:
        return self.path.split("?", 1)[0]

    def _run(self, fn: Callable[[], Any]) -> None:
        try:
            result = fn()
        except sd.SettingsError as e:
            self._send(400, {"field": e.field, "error": e.msg})
        except Exception:
            log.exception("settings page: %s %s failed", self.command, self._path())
            self._send(500, {"error": "failed, see the add-on log"})
        else:
            self._send(200, result if result is not None else {"ok": True})

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        if not self._allowed():
            return
        api, path = self.server.api, self._path()
        if path in ("/", "/index.html"):
            self._send(200, PAGE.read_text(encoding="utf-8"), "text/html")
        elif path == "/api/config":
            self._run(api.config)
        elif path == "/api/pihole":
            self._run(api.pihole)
        elif path == "/api/sensors":
            self._run(api.sensors)
        elif path == "/api/unmatched":
            self._run(api.unmatched)
        else:
            self._send(404, {"error": "not found"})

    def do_PUT(self) -> None:  # noqa: N802
        if not self._allowed():
            return
        body = self._body()
        if body is None:
            return
        api, path = self.server.api, self._path()
        m = _KID_PATH.match(path)
        if path == "/api/general":
            self._run(lambda: api.put_general(body))
        elif path == "/api/unmatched/add":
            self._run(lambda: api.unmatched_add(body))
        elif path == "/api/unmatched/ignore":
            self._run(lambda: api.unmatched_ignore(body))
        elif path == "/api/unmatched/play":
            self._run(lambda: api.unmatched_play(body))
        elif m:
            kid = urllib.parse.unquote(m.group(1))
            self._run(lambda: api.put_kid(kid, body))
        else:
            self._send(404, {"error": "not found"})

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._allowed():
            return
        m = _KID_PATH.match(self._path())
        if m:
            kid = urllib.parse.unquote(m.group(1))
            self._run(lambda: self.server.api.delete_kid(kid))
        else:
            self._send(404, {"error": "not found"})


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr: tuple[str, int], api: SettingsApi, allowed: Collection[str]) -> None:
        self.api, self.allowed = api, tuple(allowed)
        super().__init__(addr, _Handler)


class SettingsServer:
    def __init__(self, api: SettingsApi, port: int, allowed: Collection[str] = INGRESS_PEERS) -> None:
        self._api, self._port, self._allowed = api, port, allowed
        self._server: _Server | None = None

    @property
    def port(self) -> int:
        return self._server.server_address[1] if self._server else self._port

    def start(self) -> None:
        self._server = _Server(("0.0.0.0", self._port), self._api, self._allowed)
        threading.Thread(target=self._server.serve_forever, name="tk-settings", daemon=True).start()
        log.info("settings page served on port %s (HA sidebar: Screen time settings)", self.port)

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
