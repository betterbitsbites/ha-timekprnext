"""Play groups: masks per kind of game, switched per kid in HA (spec 2026-12-14-game-masks-design.md)."""

import json
from pathlib import Path

import pytest

import yaml

from tk_budget import discovery
from tk_budget.play_groups import DEFAULT_PLAY_GROUPS, PlayGroup, parse_play_groups
from tk_budget.service import BudgetService
from tk_budget.store import Store
from tk_protocol import topics
from tk_protocol.bus import InMemoryBus
from tk_protocol.clock import FixedClock
from tk_protocol.payloads import Settings

from test_service import KID, MONDAY

ROOT = Path(__file__).resolve().parents[1]
STEAM = PlayGroup("Steam", (".*/(ubuntu12_32/reaper|steamapps/common/.*)",), True)
WINE = PlayGroup("Wine", (".*/wine(64)?(-preloader)?",), False)


def test_parse_play_groups():
    raw = [
        {"name": "Steam", "masks": " .*/ubuntu12_32/reaper ", "default": True},
        {"name": "Wine", "masks": ".*/wine(64)?(-preloader)?"},                  # default: off
        {"name": "Mixed", "masks": "good.*; bad[x] ;(unclosed; ;ok", "default": True},
        {"name": "Bad/Name", "masks": "x"},
        {"name": "steam", "masks": "y"},                                         # same slug as Steam
        {"name": "Empty", "masks": "[x]"},                                       # no valid mask left
        "junk",
    ]
    assert parse_play_groups(raw) == [STEAM, WINE, PlayGroup("Mixed", ("good.*", "ok"), True)]
    assert parse_play_groups(None) == DEFAULT_PLAY_GROUPS
    assert parse_play_groups([]) == []


def test_slugs():
    assert [g.slug for g in DEFAULT_PLAY_GROUPS] == ["minecraft", "steam", "windows_games", "wine", "emulators", "roblox", "gamescope", "launchers"]
    assert PlayGroup("My Game-2", ("x",), False).slug == "my_game_2"


def test_defaults_are_the_settings_defaults():
    from tk_budget.settings_doc import migrate
    assert parse_play_groups(migrate({})["play_groups"]) == DEFAULT_PLAY_GROUPS
    assert [g.default for g in DEFAULT_PLAY_GROUPS] == [True, True, True, False, True, True, True, False]


def test_load_options_reads_play_groups(tmp_path):
    from tk_budget.main import load_options
    p = tmp_path / "options.json"
    p.write_text(json.dumps({}))
    assert load_options(str(p))["play_groups"] == DEFAULT_PLAY_GROUPS
    p.write_text(json.dumps({"play_groups": [{"name": "Steam", "masks": ".*/ubuntu12_32/reaper", "default": True}]}))
    assert load_options(str(p))["play_groups"] == [STEAM]


def make(tmp_path, groups):
    bus = InMemoryBus()
    store = Store(str(tmp_path / "db.sqlite"))
    store.add_kid(KID)
    svc = BudgetService(bus, store, FixedClock(MONDAY), play_groups=groups)
    svc.start()
    return bus, store, svc


def settings(bus):
    return Settings.from_json(bus.retained[topics.settings(KID)])


def state(bus):
    return json.loads(bus.retained[discovery.state_topic(KID)])


def test_switches_announced_and_defaults_sent(tmp_path):
    bus, store, svc = make(tmp_path, [STEAM, WINE])
    cfg = json.loads(bus.retained[f"homeassistant/switch/tk_{KID}/play_group_steam/config"])
    assert cfg["name"] == "Play: Steam" and cfg["unique_id"] == f"tk_{KID}_play_group_steam"
    assert cfg["command_topic"] == discovery.set_topic(KID, "play_group_steam")
    assert cfg["value_template"] == "{{ 'ON' if value_json.play_groups['steam'] else 'OFF' }}"
    s = settings(bus)
    assert s.play_activities == ".*/(ubuntu12_32/reaper|steamapps/common/.*)[Steam];.*/tk-agent/tk-playtime[Play time]"
    assert s.play_known == ".*/(ubuntu12_32/reaper|steamapps/common/.*);.*/wine(64)?(-preloader)?;.*/tk-agent/tk-playtime"
    assert state(bus)["play_groups"] == {"steam": True, "wine": False}


def test_switch_changes_activities_and_bumps_rev(tmp_path):
    bus, store, svc = make(tmp_path, [STEAM, WINE])
    rev = settings(bus).rev
    bus.publish(discovery.set_topic(KID, "play_group_wine"), "ON")
    bus.publish(discovery.set_topic(KID, "play_group_steam"), "OFF")
    s = settings(bus)
    assert s.play_activities == ".*/wine(64)?(-preloader)?[Wine];.*/tk-agent/tk-playtime[Play time]" and s.rev == rev + 2
    assert state(bus)["play_groups"] == {"steam": False, "wine": True}
    bus.publish(discovery.set_topic(KID, "play_group_wine"), "maybe")
    bus.publish(discovery.set_topic(KID, "play_group_gone"), "ON")
    assert settings(bus).rev == rev + 2


def test_removed_group_stays_known_and_its_switch_goes(tmp_path):
    bus, store, svc = make(tmp_path, [STEAM, WINE])
    bus2 = InMemoryBus()
    BudgetService(bus2, store, FixedClock(MONDAY), play_groups=[STEAM]).start()
    s = Settings.from_json(bus2.retained[topics.settings(KID)])
    assert s.play_activities == ".*/(ubuntu12_32/reaper|steamapps/common/.*)[Steam];.*/tk-agent/tk-playtime[Play time]"
    assert ".*/wine(64)?(-preloader)?" in s.play_known.split(";")      # its masks are removed on the PCs
    assert bus2.retained.get(f"homeassistant/switch/tk_{KID}/play_group_wine/config", "") == ""
    assert any(t == f"homeassistant/switch/tk_{KID}/play_group_wine/config" and p == ""
               for t, p, _ in bus2.published)


def test_no_groups_ever_means_unmanaged(tmp_path):
    bus, store, svc = make(tmp_path, [])
    assert settings(bus).play_known == "" and state(bus)["play_groups"] == {}


# --- masks for found programs --------------------------------------------------------------------

def _matches_like_timekpr(mask, path):
    import re
    return any(re.search(p, path) for p in (f"^{mask}$", rf"[/\\]{mask}$", rf"[/\\]{mask} "))


def test_mask_for():
    from tk_budget.play_groups import mask_for
    exe = "/home/k/Games/x/Game Bin.x86_64"
    m = mask_for(exe)
    assert m == ".*/Game\\ Bin\\.x86_64"
    assert _matches_like_timekpr(m, exe) and not _matches_like_timekpr(m, "/opt/Game Bin.x86_64.old")


def test_mask_for_shared_runner():
    from tk_budget.play_groups import mask_for
    assert mask_for("/usr/bin/wine64-preloader") is None
    assert mask_for("/usr/lib/jvm/bin/java") is None


def test_mask_for_refuses_brackets():
    from tk_budget.play_groups import mask_for
    assert mask_for("/opt/g/[game]") is None
    assert mask_for("/opt/g/a;b") is None


def test_group_matching():
    from tk_budget.play_groups import group_matching
    steam = group_matching("/home/k/.local/share/Steam/ubuntu12_32/reaper", DEFAULT_PLAY_GROUPS)
    assert steam is not None and steam.name == "Steam"
    assert group_matching("/usr/bin/wine64-preloader", DEFAULT_PLAY_GROUPS).name == "Wine"
    assert group_matching("/opt/x", DEFAULT_PLAY_GROUPS) is None


def test_mask_for_deleted_exe():
    from tk_budget.play_groups import group_matching, mask_for
    assert mask_for("/opt/g/game (deleted)") == ".*/game"
    assert mask_for("/usr/bin/wine64-preloader (deleted)") is None
    assert group_matching("/usr/bin/wine64-preloader (deleted)", DEFAULT_PLAY_GROUPS).name == "Wine"


def test_old_steam_mask_is_upgraded():
    from tk_budget.play_groups import parse_play_groups
    g = parse_play_groups([{"name": "Steam", "masks": ".*/ubuntu12_32/reaper; .*/x", "default": True}])
    assert g[0].masks == (".*/(ubuntu12_32/reaper|steamapps/common/.*)", ".*/x")


def test_steam_mask_of_0_26_0_is_upgraded():
    from tk_budget.play_groups import STEAM_MASK, parse_play_groups
    g = parse_play_groups([{"name": "Steam", "masks": ".*/(ubuntu12_32|steamrt64)/reaper", "default": True}])
    assert g[0].masks == (STEAM_MASK,) == (".*/(ubuntu12_32/reaper|steamapps/common/.*)",)


def test_placeholder_activity_for_play_time_on_demand(tmp_path):
    from tk_budget.play_groups import PLACEHOLDER_MASK
    bus, store, svc = make(tmp_path, [STEAM])
    s = settings(bus)
    assert PLACEHOLDER_MASK == ".*/tk-agent/tk-playtime"
    assert s.play_activities.split(";")[-1] == ".*/tk-agent/tk-playtime[Play time]"
    assert PLACEHOLDER_MASK in s.play_known.split(";")
    bus.publish(discovery.set_topic(KID, "play_group_steam"), "OFF")
    assert settings(bus).play_activities == ".*/tk-agent/tk-playtime[Play time]"  # no group on: still there


LUNAR_JAVA = "/home/k/.lunarclient/jre/0123abcd/zulu21.54.201-ca-jre21.0.13.1-linux_x64/bin/java"


@pytest.mark.parametrize("exe", ["/home/k/Applications/Lunar Client-3.8.10-ow.AppImage",
                                 "/tmp/.mount_Lunar pOkCek/lunarclient",
                                 "/tmp/.mount_Lunar pOkCek/chrome_crashpad_handler"])
def test_lunar_client_open_in_the_tray_is_no_play(exe):
    from tk_budget.play_groups import group_matching
    g = group_matching(exe, DEFAULT_PLAY_GROUPS)
    assert g is None or g.name == "Launchers"
    # counted only where the parents switch Launchers on (its main process: lunarclient)
    assert group_matching("/tmp/.mount_Lunar pOkCek/lunarclient", DEFAULT_PLAY_GROUPS).default is False


def test_minecraft_started_by_lunar_client_is_play():
    import re
    from tk_budget.play_groups import LUNAR_MASK, group_matching
    assert group_matching(LUNAR_JAVA, DEFAULT_PLAY_GROUPS).name == "Minecraft"
    assert re.fullmatch(LUNAR_MASK, LUNAR_JAVA)  # also when the parents drop .*java.*
    assert "\\" not in LUNAR_MASK  # timekpr gets the mask as is


def test_lunar_mask_of_0_27_is_upgraded():
    from tk_budget.play_groups import LUNAR_MASK, parse_play_groups
    g = parse_play_groups([{"name": "Minecraft", "masks": ".*java.*; .*(L|l)unar.*", "default": True}])
    assert g[0].masks == (".*java.*", LUNAR_MASK)


OLD_MINECRAFT = (".*java.*;.*minecraft.*;.*Minecraft.*;.*(L|l)unar.*;.*(B|b)adlion.*;.*(N|n)o(R|r)isk.*;"
                 ".*(P|p)rism(L|l)auncher.*;.*multimc.*;.*MultiMC.*;.*(P|p)oly(M|m)(C|c).*;.*(F|f)eather.*;"
                 ".*(M|m)odrinth.*;.*(G|g)(D|d)(L|l)auncher.*;.*mcpelauncher.*;.*(C|c)urse(F|f)orge.*")


@pytest.mark.parametrize("exe", ["/usr/lib/epic-games-launcher/bin/EpicGamesLauncher", "/app/bin/heroic/heroic",
                                 "/opt/Heroic/heroic", "/usr/bin/prismlauncher", "/opt/modrinth-app/ModrinthApp"])
def test_launchers_are_their_own_group(exe):
    from tk_budget.play_groups import group_matching
    assert group_matching(exe, DEFAULT_PLAY_GROUPS).name == "Launchers"


def test_minecraft_of_0_27_is_split_into_games_and_launchers():
    from tk_budget.play_groups import LAUNCHER_MASKS, MINECRAFT_MASKS, parse_play_groups
    g = parse_play_groups([{"name": "Minecraft", "masks": OLD_MINECRAFT, "default": True},
                           {"name": "Steam", "masks": ".*/x", "default": True}])
    assert [(x.name, x.masks, x.default) for x in g] == [
        ("Minecraft", MINECRAFT_MASKS, True), ("Steam", (".*/x",), True), ("Launchers", LAUNCHER_MASKS, False)]


def test_a_changed_minecraft_group_is_not_split():
    from tk_budget.play_groups import LUNAR_MASK, parse_play_groups
    g = parse_play_groups([{"name": "Minecraft", "masks": OLD_MINECRAFT + ";.*/mine", "default": True}])
    assert [x.name for x in g] == ["Minecraft"] and LUNAR_MASK in g[0].masks and ".*/mine" in g[0].masks


def test_split_keeps_a_launchers_group_of_the_parents():
    from tk_budget.play_groups import MINECRAFT_MASKS, parse_play_groups
    g = parse_play_groups([{"name": "Minecraft", "masks": OLD_MINECRAFT, "default": True},
                           {"name": "Launchers", "masks": ".*/mine", "default": True}])
    assert [(x.name, x.masks) for x in g] == [("Minecraft", MINECRAFT_MASKS), ("Launchers", (".*/mine",))]


@pytest.mark.parametrize("exe", [
    # measured: a game of the Epic Games Launcher (native, 2026)
    "/home/k/.local/share/com.epicgames.eglv2/compat/runtime/GE-Proton11-14/files/lib/wine/x86_64-unix/wine-preloader",
    "/home/k/.local/share/com.epicgames.eglv2/compat/runtime/GE-Proton11-14/files/lib/wine/i386-unix/wine64-preloader",
    # the launchers' usual folders, not measured
    "/home/k/.config/heroic/tools/proton/GE-Proton9-20/files/bin/wine64-preloader",
    "/home/k/.var/app/com.heroicgameslauncher.hgl/config/heroic/tools/wine/Wine-GE-8-26/bin/wine",
    "/home/k/.local/share/lutris/runners/wine/wine-ge-8-26-x86_64/bin/wine64-preloader",
    "/home/k/.var/app/net.lutris.Lutris/data/lutris/runners/wine/lutris-7.2/bin/wine64",
    "/home/k/.var/app/com.usebottles.bottles/data/bottles/runners/soda-9.0/bin/wine-preloader",
    "/home/k/.local/share/Steam/compatibilitytools.d/UMU-Proton-9.0/files/bin/wine64-preloader",
])
def test_windows_games_of_launchers_count(exe):
    from tk_budget.play_groups import group_matching
    g = group_matching(exe, DEFAULT_PLAY_GROUPS)
    assert g.name == "Windows games" and g.default is True


def test_system_wine_is_no_windows_game():
    import re
    from tk_budget.play_groups import WINDOWS_GAMES_MASK, group_matching
    assert not re.fullmatch(WINDOWS_GAMES_MASK, "/usr/lib/wine/x86_64-unix/wine-preloader")
    assert group_matching("/usr/lib/wine/x86_64-unix/wine-preloader", DEFAULT_PLAY_GROUPS).name == "Wine"
    assert "\\" not in WINDOWS_GAMES_MASK
