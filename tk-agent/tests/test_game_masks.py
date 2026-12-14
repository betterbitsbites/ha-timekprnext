"""The default play groups of the add-on match the programs they are meant for, and not their neighbours.

Matched the way timekpr (and tk_agent.playing) does: the mask anchored with ^...$ against the exe path.
"""

from pathlib import Path

import pytest
import yaml

from tk_agent.playing import find_playing, parse_activities

CONFIG = Path(__file__).resolve().parents[2] / "tk-budget/config.yaml"
GROUPS = yaml.safe_load(CONFIG.read_text())["options"]["play_groups"]
ACTIVITIES = parse_activities(";".join(f"{m}[{g['name']}]" for g in GROUPS for m in g["masks"].split(";")))


@pytest.mark.parametrize("exe, playing", [
    ("/usr/lib/jvm/java-21-openjdk/bin/java", ["Minecraft"]),
    ("/home/kid/.local/share/Steam/ubuntu12_32/reaper", ["Steam"]),
    ("/home/kid/.var/app/com.valvesoftware.Steam/.local/share/Steam/ubuntu12_32/reaper", ["Steam"]),
    ("/home/kid/.local/share/Steam/ubuntu12_32/steam", []),           # the client: shop, chat, library
    ("/usr/lib/steam/steam", []),
    ("/usr/bin/wine64-preloader", ["Wine"]),
    ("/usr/bin/wine-preloader", ["Wine"]),
    ("/usr/lib/wine/x86_64-unix/wine", ["Wine"]),
    ("/home/kid/.steam/root/steamapps/common/Proton 9.0/files/bin/wine64", ["Wine"]),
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
