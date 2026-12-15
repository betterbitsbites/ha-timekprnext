"""Pi-hole v6 REST API, as far as the game lock needs it: put a client into a group or take it out.

The client is found by Pi-hole's client entry (IP, MAC, host name, subnet), by the host name Pi-hole
resolved for it, or by its comment, case ignored; every matching entry is changed. Only the one group
changes: the entry's other groups and its comment stay. Clients Pi-hole does not know are reported,
never created. Every call logs in and out again (Pi-hole limits the number of sessions)."""

from __future__ import annotations

import difflib
import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

Request = Callable[[str, str, "dict | None", dict], "tuple[int, Any]"]
TIMEOUT_S = 10
SIMILAR_MAX = 5
SIMILAR_CUTOFF = 0.4
_ADDRESS_RE = re.compile(r"[0-9a-fA-F.:/]+")


def _short(name: str) -> str:
    """What to compare: an address as it is, a host name without its domain (else every
    "*.home.lan" looks alike)."""
    name = name.strip().lower()
    return name if _ADDRESS_RE.fullmatch(name) else name.split(".")[0]


def similar(wanted: str, names: list[str]) -> list[str]:
    """Up to SIMILAR_MAX of `names` most like `wanted`, most alike first."""
    w = _short(wanted)
    scored = {n: difflib.SequenceMatcher(None, w, _short(n)).ratio() for n in set(names) if n}
    best = sorted((n for n, r in scored.items() if r >= SIMILAR_CUTOFF), key=lambda n: (-scored[n], n))
    return best[:SIMILAR_MAX]


class PiHoleError(Exception):
    pass


def base_url(url: str) -> str:
    """"http://pi.hole/admin/" -> "http://pi.hole"; no scheme means http."""
    url = url.strip().rstrip("/")
    if "://" not in url:
        url = "http://" + url
    if url.endswith("/admin"):
        url = url[: -len("/admin")]
    return url


def urllib_request(verify_tls: bool) -> Request:
    ctx = None if verify_tls else ssl._create_unverified_context()  # Pi-hole's own certificate is self-signed

    def request(method: str, url: str, body: dict | None, headers: dict) -> tuple[int, Any]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S, context=ctx) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        except (urllib.error.URLError, OSError) as e:
            raise PiHoleError(f"Pi-hole not reachable at {url}: {getattr(e, 'reason', e)}") from None
        try:
            return status, json.loads(raw) if raw else {}
        except ValueError:
            return status, {}
    return request


class PiHole:
    def __init__(self, url: str, password: str, verify_tls: bool = False, request: Request | None = None) -> None:
        self._api = base_url(url) + "/api"
        self._password = password
        self._request = request or urllib_request(verify_tls)

    def _call(self, method: str, path: str, sid: str, body: dict | None = None) -> tuple[int, Any]:
        return self._request(method, self._api + path, body, {"X-FTL-SID": sid} if sid else {})

    def _login(self) -> str:
        if not self._password:
            return ""  # Pi-hole without a password
        status, data = self._call("POST", "/auth", "", {"password": self._password})
        sid = (data.get("session") or {}).get("sid") if isinstance(data, dict) else None
        if status != 200 or not sid:
            raise PiHoleError(f"Pi-hole refused the password (status {status}); use an app password "
                              "from Settings → Web interface / API")
        return sid

    def _get(self, path: str, key: str, sid: str) -> list[dict]:
        status, data = self._call("GET", path, sid)
        if status != 200 or not isinstance(data, dict) or not isinstance(data.get(key), list):
            raise PiHoleError(f"Pi-hole answered {path} with status {status}")
        return [d for d in data[key] if isinstance(d, dict)]

    def set_group(self, client: str, group: str, member: bool) -> list[str]:
        """Put the matching clients into `group` (member) or take them out; returns their entries."""
        sid = self._login()
        try:
            return self._set_group(client, group, member, sid)
        finally:
            if sid:
                try:
                    self._call("DELETE", "/auth", sid)
                except PiHoleError:
                    pass

    def choices(self) -> dict:
        """Groups and clients for the settings page's choices: {"groups": [names], "clients": [{client, label}]}."""
        sid = self._login()
        try:
            groups = [str(g.get("name")) for g in self._get("/groups", "groups", sid) if g.get("name")]
            clients = []
            for c in self._get("/clients", "clients", sid):
                if not c.get("client"):
                    continue
                parts = [str(c[k]).strip() for k in ("client", "name", "comment") if str(c.get(k) or "").strip()]
                clients.append({"client": str(c["client"]), "label": " · ".join(dict.fromkeys(parts))})
            return {"groups": groups, "clients": clients}
        finally:
            if sid:
                try:
                    self._call("DELETE", "/auth", sid)
                except PiHoleError:
                    pass

    def _set_group(self, client: str, group: str, member: bool, sid: str) -> list[str]:
        groups = self._get("/groups", "groups", sid)
        gid = next((g.get("id") for g in groups if str(g.get("name", "")).strip().lower() == group.strip().lower()), None)
        if gid is None:
            known = ", ".join(str(g.get("name")) for g in groups)
            raise PiHoleError(f"group '{group}' not in Pi-hole (known: {known})")
        want = client.strip().lower()
        entries = self._get("/clients", "clients", sid)
        found = [c for c in entries
                 if want in {str(c.get(k) or "").strip().lower() for k in ("client", "name", "comment")}]
        if not found:
            names = [str(c.get(k)) for c in entries for k in ("client", "name", "comment") if c.get(k)]
            near = similar(client, names)
            hint = f"similar: {', '.join(near)}" if near else "no similar name"
            raise PiHoleError(f"client '{client}' not in Pi-hole; {hint} ({len(entries)} clients)")
        for c in found:
            have = [g for g in c.get("groups") or [] if isinstance(g, int)]
            new = sorted(set(have) | {gid}) if member else [g for g in have if g != gid]
            if sorted(new) == sorted(have):
                continue
            ident = urllib.parse.quote(str(c["client"]), safe="")
            status, _ = self._call("PUT", f"/clients/{ident}", sid, {"comment": c.get("comment"), "groups": new})
            if status not in (200, 201):
                raise PiHoleError(f"Pi-hole refused the change of '{c['client']}' (status {status})")
        return [str(c["client"]) for c in found]
