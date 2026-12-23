"""Play groups (spec 2026-12-14-game-masks-design.md): timekpr PlayTime masks per kind of game,
switched per kid in HA and set on the PCs by the agents.

timekpr matches a mask against the program's path (/proc/<pid>/exe), anchored as ^mask$ and also as
"/mask" at the end of the path. Masks must not contain [ ] (timekpr's description brackets) or ;.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Iterable

log = logging.getLogger(__name__)

_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _-]*")


@dataclass(frozen=True)
class PlayGroup:
    name: str  # also the timekpr description, shown by the sensor "Playing"
    masks: tuple[str, ...]
    default: bool  # the switch state for a kid that has none stored yet

    @property
    def slug(self) -> str:
        return re.sub(r"[^a-z0-9]+", "_", self.name.lower()).strip("_")

    def activities(self) -> list[str]:
        return [f"{m}[{self.name}]" for m in self.masks]


# Minecraft counts the game only: the launchers (Lunar Client often stays open in the tray) are a group of
# their own, off by default; Lunar's game is its own Java
LUNAR_MASK = ".*/.lunarclient/jre/.*/bin/java"
MINECRAFT_MASKS = (".*java.*", ".*minecraft.*", ".*Minecraft.*", LUNAR_MASK, ".*mcpelauncher.*")
LAUNCHER_MASKS = (
    ".*/lunarclient", ".*/EpicGamesLauncher", ".*/heroic", ".*(B|b)adlion.*", ".*(N|n)o(R|r)isk.*",
    ".*(P|p)rism(L|l)auncher.*", ".*multimc.*", ".*MultiMC.*", ".*(P|p)oly(M|m)(C|c).*", ".*(F|f)eather.*",
    ".*(M|m)odrinth.*", ".*(G|g)(D|d)(L|l)auncher.*", ".*(C|c)urse(F|f)orge.*",
)
# the Minecraft group up to 0.27.2, split into MINECRAFT_MASKS and LAUNCHER_MASKS where it still stands
_MINECRAFT_0_27 = frozenset((
    ".*java.*", ".*minecraft.*", ".*Minecraft.*", ".*(L|l)unar.*", ".*(B|b)adlion.*", ".*(N|n)o(R|r)isk.*",
    ".*(P|p)rism(L|l)auncher.*", ".*multimc.*", ".*MultiMC.*", ".*(P|p)oly(M|m)(C|c).*", ".*(F|f)eather.*",
    ".*(M|m)odrinth.*", ".*(G|g)(D|d)(L|l)auncher.*", ".*mcpelauncher.*", ".*(C|c)urse(F|f)orge.*",
))
EMULATORS_MASK = (".*/(retroarch|dolphin-emu|pcsx2-qt|PPSSPP(SDL|Qt)?|ppsspp|(R|r)yujinx|duckstation-qt|mgba-qt"
                  "|melonDS|(C|c)emu|rpcs3|xemu)")
# Steam games: the 32-bit client starts them through ubuntu12_32/reaper; the 64-bit client (2026) has no
# reaper, so the games themselves count, by Steam's library folder (also Proton; not the client)
STEAM_MASK = ".*/(ubuntu12_32/reaper|steamapps/common/.*)"
# Windows games: Wine/Proton from a game launcher's own folder (Epic Games Launcher measured 2026; Heroic,
# Lutris, Bottles and custom Protons in compatibilitytools.d by their usual folders), not the system's Wine
WINDOWS_GAMES_MASK = (".*/(com.epicgames.eglv2/compat|heroic/tools|lutris/runners|bottles/runners"
                      "|compatibilitytools.d)/.*/wine(64)?(-preloader)?")
# default groups up to 0.27.3: settings of then hold no record of the groups they were offered
OFFERED_UP_TO_0_27_3 = ("Minecraft", "Steam", "Wine", "Emulators", "Roblox", "gamescope", "Launchers")
# default masks of earlier versions, replaced where they still stand in the options
_UPGRADED_MASKS = {".*/ubuntu12_32/reaper": STEAM_MASK, ".*/(ubuntu12_32|steamrt64)/reaper": STEAM_MASK,
                   ".*(L|l)unar.*": LUNAR_MASK}
DEFAULT_PLAY_GROUPS = [
    PlayGroup("Minecraft", MINECRAFT_MASKS, True),
    PlayGroup("Steam", (STEAM_MASK,), True),
    PlayGroup("Windows games", (WINDOWS_GAMES_MASK,), True),
    PlayGroup("Wine", (".*/wine(64)?(-preloader)?",), False),
    PlayGroup("Emulators", (EMULATORS_MASK,), True),
    PlayGroup("Roblox", (".*/sober",), True),
    PlayGroup("gamescope", (".*/gamescope",), True),
    PlayGroup("Launchers", LAUNCHER_MASKS, False),
]


# play time on demand (spec 2026-12-23-play-session-design.md): the agents' placeholder program, counted
# like a game for every kid while the feature Play time is on; its label is the add-on's language
PLACEHOLDER_MASK = ".*/tk-agent/tk-playtime"
PLACEHOLDER_LABEL = {"en": "Play time", "de": "Spielzeit"}


def _valid_mask(mask: str) -> bool:
    if any(c in mask for c in "[];"):
        return False
    try:
        re.compile(f"^{mask}$")
    except re.error:
        return False
    return True


def upgrade(raw: list) -> list:
    """Stored groups with default masks of earlier versions brought up to date: single masks replaced, and
    the Minecraft group of 0.27.2 split into Minecraft and Launchers (unless the parents changed it)."""
    out, split = [], False
    names = {str(i.get("name") or "").strip() for i in raw if isinstance(i, dict)}
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("masks"), str):
            out.append(item)
            continue
        masks = [m.strip() for m in item["masks"].split(";") if m.strip()]
        item = dict(item)
        if str(item.get("name") or "").strip() == "Minecraft" and set(masks) == _MINECRAFT_0_27:
            item["masks"] = ";".join(MINECRAFT_MASKS)
            split = "Launchers" not in names
        elif any(m in _UPGRADED_MASKS for m in masks):
            item["masks"] = ";".join(_UPGRADED_MASKS.get(m, m) for m in masks)
        out.append(item)
    if split:  # last, as in the defaults
        out.append({"name": "Launchers", "masks": ";".join(LAUNCHER_MASKS), "default": False})
    return out


def parse_play_groups(raw: object) -> list[PlayGroup]:
    """The option play_groups; missing (older options) = the defaults. Invalid parts are skipped
    with a warning."""
    if raw is None:
        return list(DEFAULT_PLAY_GROUPS)
    out: list[PlayGroup] = []
    slugs: set[str] = set()
    for item in upgrade(raw) if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            log.warning("ignoring play_groups entry %r", item)
            continue
        name = str(item.get("name") or "").strip()
        if not _NAME_RE.fullmatch(name):
            log.warning("ignoring play group %r: the name may hold letters, digits, space, _ and -", name)
            continue
        group = PlayGroup(name, (), item.get("default") is True)
        if group.slug in slugs:
            log.warning("ignoring play group %r: another group has the same name", name)
            continue
        masks = []
        for mask in (m.strip() for m in str(item.get("masks") or "").split(";")):
            if not mask:
                continue
            if _valid_mask(mask):
                masks.append(mask)
            else:
                log.warning("play group %r: ignoring mask %r (no valid pattern, or holds [ or ])", name, mask)
        if not masks:
            log.warning("ignoring play group %r: no valid mask", name)
            continue
        slugs.add(group.slug)
        out.append(PlayGroup(name, tuple(masks), group.default))
    return out


def masks_of(groups: Iterable[PlayGroup]) -> list[str]:
    return [m for g in groups for m in g.masks]


# --- masks for programs played without play time (spec 2026-12-22-unmatched-games-design.md) --------

# programs that run every game of their kind under the same path: a mask for them would count them all
SHARED_RUNNERS = frozenset({"wine", "wine64", "wine-preloader", "wine64-preloader", "wineserver", "reaper",
                            "java", "umu-run", "proton"})


def _live(exe: str) -> str:
    """The path without " (deleted)" (a program updated since it started; agents before 0.26.0 sent it)."""
    return exe[: -len(" (deleted)")] if exe.endswith(" (deleted)") else exe


def mask_for(exe: str) -> str | None:
    """The mask for one program, `.*/<basename>`; None for a shared runner or a name no mask can hold."""
    base = _live(exe).rstrip("/").rsplit("/", 1)[-1]
    if not base or base in SHARED_RUNNERS:
        return None
    mask = ".*/" + re.escape(base)
    return mask if _valid_mask(mask) else None


def _timekpr_match(mask: str, path: str) -> bool:
    """timekpr's three forms of a mask (server/user/playtime.py)."""
    try:
        return any(re.search(p, path) for p in (f"^{mask}$", rf"[/\\]{mask}$", rf"[/\\]{mask} "))
    except re.error:
        return False


def group_matching(exe: str, groups: Iterable[PlayGroup]) -> PlayGroup | None:
    """The first group with a mask that timekpr would match against this program path."""
    path = _live(exe)
    return next((g for g in groups if any(_timekpr_match(m, path) for m in g.masks)), None)
