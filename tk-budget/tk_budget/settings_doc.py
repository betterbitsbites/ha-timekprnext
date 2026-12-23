"""The settings document behind the page "Screen time settings" (spec 2026-12-15-settings-page-design.md).

The document keeps the format of the add-on options it replaces (flat lists with a `kid` field), so the
parsers in main.py stay as they are. The page sees it differently: a tab General and a tab per kid.
`view` builds that, `apply_general` / `apply_kid` / `remove_kid` write it back after checking it as
strictly as the options were (an invalid value raises SettingsError and nothing is stored).
"""

from __future__ import annotations

import copy
import re

from . import cards, discovery
from .game_lock import target_from_option
from .play_groups import DEFAULT_PLAY_GROUPS, OFFERED_UP_TO_0_27_3, _NAME_RE, _valid_mask
from .play_groups import upgrade as upgrade_play_groups

DEFAULT_LINK_BASE_URL = "http://homeassistant.local:8199"
EXPERIMENTAL_DEFAULTS = {"remote_connect": False, "end_sessions": False, "screenshot": False,
                         "screenshot_notify_kid": True, "remote_update": False,
                         "window_title": False, "messages": False, "package_manager": False}

# the old option names; everything else (broker, db_path, link_port) stays an add-on option
DOC_KEYS = ("dashboard_kids", "dashboard_style", "dashboard_language", "dashboard_title", "kid_dashboard",
            "parents", "telegram_config_entry_id", "familylink", "game_lock", "pihole_url", "pihole_password",
            "pihole_verify_tls", "play_groups", "link_base_url", "experimental", "pc_clients", "advanced",
            "game_lock_mode", "play_groups_offered")
GAME_LOCK_MODES = ("left", "running")  # open while play time is left (default) / only while play runs
GENERAL_KEYS = ("dashboard_style", "dashboard_language", "dashboard_title", "kid_dashboard", "parents",
                "telegram_config_entry_id", "pihole_url", "pihole_password", "pihole_verify_tls", "play_groups",
                "link_base_url", "experimental", "pc_clients", "advanced")
_ENTRY_KEYS = ("entity", "on_when_locked", "action", "data", "pihole_group", "pihole_pc", "pihole_clients", "when")
_PIHOLE_KEYS = ("pihole_group", "pihole_pc", "pihole_clients")
_SENSOR_RE = re.compile(r"sensor\.[a-z0-9_]+")
_URL_RE = re.compile(r"https?://[^\s/]+(/\S*)?")


class SettingsError(ValueError):
    def __init__(self, field: str, msg: str) -> None:
        super().__init__(f"{field}: {msg}")
        self.field, self.msg = field, msg


# Advanced features (2026-12-17): off on a new install, which has day and week time only; on for an
# install from before, so nothing it uses goes away.
ADVANCED_FEATURES = ("play_time", "day_unlock", "bonus", "phone_time", "game_lock")


def _default_play_groups() -> list[dict]:
    return [{"name": g.name, "masks": ";".join(g.masks), "default": g.default} for g in DEFAULT_PLAY_GROUPS]


def migrate(raw: dict) -> dict:
    """The document from the old add-on options (or a new install's defaults)."""
    doc: dict = {k: copy.deepcopy(raw[k]) for k in DOC_KEYS if k in raw and raw[k] is not None}
    existing = bool(doc) and "advanced" not in doc     # settings from before the advanced features
    doc.setdefault("dashboard_kids", [])
    doc.setdefault("dashboard_style", cards.PARENT_STYLES[0])
    doc.setdefault("dashboard_language", cards.LANGS[0])
    doc.setdefault("kid_dashboard", False)
    for k in ("parents", "familylink", "game_lock"):
        doc.setdefault(k, [])
    doc.setdefault("pihole_url", "")
    doc.setdefault("pihole_password", "")
    doc.setdefault("pihole_verify_tls", False)
    doc.setdefault("pc_clients", {})
    modes = doc.get("game_lock_mode")
    doc["game_lock_mode"] = ({k: m for k, m in modes.items() if m in GAME_LOCK_MODES and m != "left"}
                             if isinstance(modes, dict) else {})
    doc.setdefault("play_groups", _default_play_groups())
    if isinstance(doc["play_groups"], list):  # old default masks, shown and saved new
        doc["play_groups"] = upgrade_play_groups(doc["play_groups"])
        # default groups added in a later version, each offered once (the parents may remove it)
        offered = doc.get("play_groups_offered")
        offered = set(offered) if isinstance(offered, list) else set(OFFERED_UP_TO_0_27_3)
        have = {pg.get("name") for pg in doc["play_groups"] if isinstance(pg, dict)}
        doc["play_groups"] += [d for d in _default_play_groups() if d["name"] not in offered | have]
        doc["play_groups_offered"] = sorted(offered | {g.name for g in DEFAULT_PLAY_GROUPS})
    doc.setdefault("link_base_url", DEFAULT_LINK_BASE_URL)
    exp = doc.get("experimental") if isinstance(doc.get("experimental"), dict) else {}
    doc["experimental"] = {k: (exp[k] if isinstance(exp.get(k), bool) else d) for k, d in EXPERIMENTAL_DEFAULTS.items()}
    adv = doc.get("advanced") if isinstance(doc.get("advanced"), dict) else {}
    doc["advanced"] = {k: (adv[k] if isinstance(adv.get(k), bool) else existing) for k in ADVANCED_FEATURES}
    return doc


def kids_in(doc: dict) -> list[str]:
    out = {e.get("kid") for k in ("familylink", "game_lock") for e in doc.get(k, []) if isinstance(e, dict)}
    return sorted(k for k in out if isinstance(k, str) and discovery.valid_kid(k))


def view(doc: dict, kids, hosts) -> dict:
    """What the page shows: general settings (the Pi-hole password only as "is set") and one entry per
    kid (from the PCs and from the document) with its Family Link sensor, game lock entries and PCs."""
    general = {k: copy.deepcopy(doc.get(k)) for k in GENERAL_KEYS if k != "pihole_password"}
    general["pihole_has_password"] = bool(doc.get("pihole_password"))
    general["pc_clients"] = general.get("pc_clients") or {}
    general["pc_hosts"] = sorted({h for hs in hosts.values() for h in hs})
    out = {}
    for kid in sorted(set(kids) | set(kids_in(doc))):
        fl = next((e.get("entity", "") for e in doc.get("familylink", []) if e.get("kid") == kid), "")
        lock = [_entry_view(e) for e in doc.get("game_lock", []) if e.get("kid") == kid]
        out[kid] = {"familylink": fl, "game_lock": lock, "hosts": list(hosts.get(kid, [])),
                    "game_lock_mode": doc.get("game_lock_mode", {}).get(kid, "left")}
    return {"general": general, "kids": out}


def _entry_view(e: dict) -> dict:
    """A game lock entry as the page edits it; a Pi-hole entry from before 0.24.0 (one pihole_client)
    shows as a personal device of the kid."""
    if not any(k in e for k in ("pihole_group", "pihole_client", "pihole_pc", "pihole_clients")):
        return {k: e[k] for k in _ENTRY_KEYS if k in e}
    clients = list(e.get("pihole_clients") or [])
    if e.get("pihole_client"):
        clients.insert(0, e["pihole_client"])
    return {"pihole_group": e.get("pihole_group", ""), "pihole_pc": e.get("pihole_pc") is True,
            "pihole_clients": clients}


def _text(v: object) -> str:
    return "" if v is None else str(v).strip()


def _url(field: str, v: object) -> str:
    s = _text(v).rstrip("/")
    if s and not _URL_RE.fullmatch(s):
        raise SettingsError(field, "must start with http:// or https://")
    return s


def apply_general(doc: dict, g: dict) -> dict:
    """The document with the tab General's values; the kids' entries stay. An empty Pi-hole password
    keeps the stored one."""
    new = copy.deepcopy(doc)
    style, lang = _text(g.get("dashboard_style")), _text(g.get("dashboard_language"))
    if style not in cards.DASHBOARD_STYLES:
        raise SettingsError("dashboard_style", f"one of {', '.join(cards.DASHBOARD_STYLES)}")
    if lang not in cards.LANGS:
        raise SettingsError("dashboard_language", f"one of {', '.join(cards.LANGS)}")
    new.update(dashboard_style=style, dashboard_language=lang, kid_dashboard=g.get("kid_dashboard") is True)
    title = _text(g.get("dashboard_title"))
    if title:
        new["dashboard_title"] = title
    else:
        new.pop("dashboard_title", None)
    parents, ids = [], set()
    for i, p in enumerate(g.get("parents") or []):
        name = _text(p.get("name") if isinstance(p, dict) else None)
        try:
            tid = int(_text(p.get("telegram_id")))
        except (ValueError, AttributeError):
            raise SettingsError(f"parents.{i}", "the Telegram id is a number") from None
        if not name:
            raise SettingsError(f"parents.{i}", "a name is needed")
        if tid in ids:
            raise SettingsError(f"parents.{i}", "this Telegram id is there twice")
        ids.add(tid)
        parents.append({"name": name, "telegram_id": tid})
    new["parents"] = parents
    entry = _text(g.get("telegram_config_entry_id"))
    if entry:
        new["telegram_config_entry_id"] = entry
    else:
        new.pop("telegram_config_entry_id", None)
    new["pihole_url"] = _url("pihole_url", g.get("pihole_url"))
    if _text(g.get("pihole_password")):
        new["pihole_password"] = _text(g.get("pihole_password"))
    new["pihole_verify_tls"] = g.get("pihole_verify_tls") is True
    pcs = {}
    for host, clients in (g.get("pc_clients") or {}).items():
        if not isinstance(clients, list) or any(not isinstance(c, str) or "\n" in c for c in clients):
            raise SettingsError(f"pc_clients.{host}", "a list of Pi-hole clients (IP address, name or comment)")
        cleaned = list(dict.fromkeys(c.strip() for c in clients if c.strip()))
        if cleaned and _text(host):
            pcs[_text(host)] = cleaned
    new["pc_clients"] = pcs
    groups, slugs = [], set()
    for i, pg in enumerate(g.get("play_groups") or []):
        name = _text(pg.get("name") if isinstance(pg, dict) else None)
        if not _NAME_RE.fullmatch(name):
            raise SettingsError(f"play_groups.{i}", "the name may hold letters, digits, space, _ and -")
        slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
        if slug in slugs:
            raise SettingsError(f"play_groups.{i}", "another group has the same name")
        slugs.add(slug)
        masks = [m.strip() for m in _text(pg.get("masks")).split(";") if m.strip()]
        bad = [m for m in masks if not _valid_mask(m)]
        if bad:
            raise SettingsError(f"play_groups.{i}", f"not a valid mask: {bad[0]}")
        groups.append({"name": name, "masks": ";".join(masks), "default": pg.get("default") is True})
    new["play_groups"] = groups
    new["link_base_url"] = _url("link_base_url", g.get("link_base_url"))
    exp = g.get("experimental") if isinstance(g.get("experimental"), dict) else {}
    new["experimental"] = {k: (exp[k] if isinstance(exp.get(k), bool) else new["experimental"].get(k, d))
                           for k, d in EXPERIMENTAL_DEFAULTS.items()}
    adv = g.get("advanced") if isinstance(g.get("advanced"), dict) else {}
    new["advanced"] = {k: (adv[k] if isinstance(adv.get(k), bool) else new["advanced"].get(k, False))
                       for k in ADVANCED_FEATURES}
    return new


def apply_kid(doc: dict, kid: str, data: dict) -> dict:
    """The document with one kid's Family Link sensor and game lock entries replaced; the kid's first
    entry keeps its place among the others."""
    if not discovery.valid_kid(kid):
        raise SettingsError("kid", f"{kid!r} is not a valid Linux user name")
    entity = _text(data.get("familylink"))
    if entity and not _SENSOR_RE.fullmatch(entity):
        raise SettingsError("familylink", "a sensor entity like sensor.<child>_daily_screen_time")
    mode = data.get("game_lock_mode", "left")
    if mode not in GAME_LOCK_MODES:
        raise SettingsError("game_lock_mode", "left or running")
    entries = []
    for i, e in enumerate(data.get("game_lock") or []):
        if not isinstance(e, dict):
            raise SettingsError(f"game_lock.{i}", "not an entry")
        if any(k in e for k in _PIHOLE_KEYS):  # Pi-hole: group, PC, devices; no direction
            clients = e.get("pihole_clients") or []
            if not isinstance(clients, list) or any(not isinstance(c, str) or "\n" in c for c in clients):
                raise SettingsError(f"game_lock.{i}", "pihole_clients must be a list of clients")
            e = {"pihole_group": _text(e.get("pihole_group")), "pihole_pc": e.get("pihole_pc") is True,
                 "pihole_clients": list(dict.fromkeys(c.strip() for c in clients if c.strip()))}
        clean = {k: e[k] for k in _ENTRY_KEYS if k in e and e[k] not in (None, "", False, [])}
        try:
            target_from_option({**clean, "kid": kid})
        except ValueError as err:
            raise SettingsError(f"game_lock.{i}", str(err)) from None
        entries.append({"kid": kid, **clean})
    new = copy.deepcopy(doc)
    new["game_lock_mode"] = {k: m for k, m in (new.get("game_lock_mode") or {}).items() if k != kid}
    if mode != "left":
        new["game_lock_mode"][kid] = mode
    new["familylink"] = [e for e in new.get("familylink", []) if e.get("kid") != kid]
    if entity:
        new["familylink"].append({"kid": kid, "entity": entity})
    old = new.get("game_lock", [])
    first = next((i for i, e in enumerate(old) if e.get("kid") == kid), len(old))
    rest = [e for e in old if e.get("kid") != kid]
    before = sum(1 for e in old[:first] if e.get("kid") != kid)
    new["game_lock"] = rest[:before] + entries + rest[before:]
    return new


def remove_kid(doc: dict, kid: str) -> dict:
    new = copy.deepcopy(doc)
    for k in ("familylink", "game_lock"):
        new[k] = [e for e in new.get(k, []) if e.get("kid") != kid]
    new["dashboard_kids"] = [k for k in new.get("dashboard_kids", []) if k != kid]
    return new


def add_mask(doc: dict, group: str, mask: str) -> dict:
    """The document with `mask` in the play group named `group` (created, off for new kids, if missing)."""
    name = _text(group)
    if not _NAME_RE.fullmatch(name):
        raise SettingsError("group", "the name may hold letters, digits, space, _ and -")
    if not _valid_mask(mask):
        raise SettingsError("exe", f"not a valid mask: {mask}")
    new = copy.deepcopy(doc)
    groups = new.setdefault("play_groups", [])
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    for g in groups:
        if g.get("name") == name:
            masks = [m for m in str(g.get("masks") or "").split(";") if m]
            if mask not in masks:
                g["masks"] = ";".join([*masks, mask])
            return new
        if re.sub(r"[^a-z0-9]+", "_", str(g.get("name") or "").lower()).strip("_") == slug:
            raise SettingsError("group", "another group has the same name")
    groups.append({"name": name, "masks": mask, "default": False})
    return new
