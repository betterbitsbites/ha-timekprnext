"""The game masks of setup-kid-pc.sh match the programs they are meant for, and not their neighbours.

Matched the way timekpr (and tk_agent.playing) does: the mask anchored with ^...$ against the exe path.
"""

import pytest

from tk_agent.playing import find_playing, parse_activities

from test_setup_script import EMULATORS, GAMESCOPE, ROBLOX, STEAM, WINE

ACTIVITIES = parse_activities(";".join(
    [f"{m}[Steam]" for m in STEAM] + [f"{m}[Wine]" for m in WINE] + [f"{m}[Emulator]" for m in EMULATORS]
    + [f"{m}[Roblox]" for m in ROBLOX] + [f"{m}[gamescope]" for m in GAMESCOPE]))


@pytest.mark.parametrize("exe, playing", [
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
    ("/usr/bin/retroarch", ["Emulator"]),
    ("/usr/bin/PPSSPPSDL", ["Emulator"]),
    ("/app/bin/Ryujinx", ["Emulator"]),
    ("/usr/bin/dolphin-emu", ["Emulator"]),
    ("/usr/bin/dolphin", []),                                         # KDE's file manager
    ("/app/bin/sober", ["Roblox"]),
    ("/usr/bin/gamescope", ["gamescope"]),
    ("/usr/bin/firefox", []),
])
def test_game_masks(exe, playing):
    assert find_playing(ACTIVITIES, [(exe, "")]) == playing
