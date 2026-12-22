"""The default play groups of the add-on match the programs they are meant for, and not their neighbours.

Matched the way timekpr (and tk_agent.playing) does: the mask anchored with ^...$ against the exe path.
"""

from pathlib import Path

import importlib.util
import sys

import pytest

from tk_agent.playing import find_playing, parse_activities

_spec = importlib.util.spec_from_file_location(
    "budget_play_groups", Path(__file__).resolve().parents[2] / "tk-budget/tk_budget/play_groups.py")
_mod = sys.modules["budget_play_groups"] = importlib.util.module_from_spec(_spec)  # for @dataclass
_spec.loader.exec_module(_mod)
ACTIVITIES = parse_activities(";".join(a for g in _mod.DEFAULT_PLAY_GROUPS for a in g.activities()))


@pytest.mark.parametrize("exe, playing", [
    ("/usr/lib/jvm/java-21-openjdk/bin/java", ["Minecraft"]),
    ("/home/kid/.local/share/Steam/ubuntu12_32/reaper", ["Steam"]),
    ("/home/kid/.var/app/com.valvesoftware.Steam/.local/share/Steam/ubuntu12_32/reaper", ["Steam"]),
    # the 64-bit client (2026) starts games without reaper: the game's own path counts
    ("/home/kid/.local/share/Steam/steamapps/common/Counter-Strike Global Offensive/game/bin/linuxsteamrt64/cs2",
     ["Steam"]),
    ("/mnt/games/SteamLibrary/steamapps/common/Hollow Knight/hollow_knight.x86_64", ["Steam"]),
    ("/home/kid/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Celeste/Celeste", ["Steam"]),
    ("/home/kid/.local/share/Steam/steamrt64/steamwebhelper", []),
    ("/home/kid/.local/share/Steam/steamrt64/steam", []),
    ("/home/kid/.local/share/Steam/ubuntu12_32/steam", []),           # the client: shop, chat, library
    ("/usr/lib/steam/steam", []),
    ("/usr/bin/wine64-preloader", ["Wine"]),
    ("/usr/bin/wine-preloader", ["Wine"]),
    ("/usr/lib/wine/x86_64-unix/wine", ["Wine"]),
    ("/home/kid/.steam/root/steamapps/common/Proton 9.0/files/bin/wine64", ["Steam", "Wine"]),
    ("/usr/bin/wineserver", []),                                      # lingers after the program
    ("/usr/bin/winetricks", []),
    ("/usr/bin/retroarch", ["Emulators"]),
    ("/usr/bin/PPSSPPSDL", ["Emulators"]),
    ("/app/bin/Ryujinx", ["Emulators"]),
    ("/usr/bin/dolphin-emu", ["Emulators"]),
    ("/usr/bin/dolphin", []),                                         # KDE's file manager
    ("/app/bin/sober", ["Roblox"]),
    ("/usr/bin/gamescope", ["gamescope"]),
    ("/usr/bin/firefox", []),
])
def test_default_play_groups(exe, playing):
    assert find_playing(ACTIVITIES, [(exe, "")]) == playing
