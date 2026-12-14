# Game masks: count common games as PlayTime (design)

Approved 2026-12-14 ("go on" after the proposal with Wine off by default).

## Intent

timekpr counts PlayTime only for processes that match a kid's activity masks. Until now, `setup-kid-pc.sh` offered Minecraft only, so Steam games, Windows games and emulators ran as normal PC time. This adds masks for whole launchers and runtimes, not single games.

## Decisions

- **Exe path only.** timekpr matches a mask against `/proc/<pid>/exe` only, anchored as `^mask$` and also as `/mask` at the end of the path. The command line is matched only with `TIMEKPR_PLAYTIME_ENHANCED_ACTIVITY_MONITOR_ENABLED`. That stays off: it is a global change, and masks like `.*java.*` would then match file names in any command line. So every mask is written for an exe path.
- **Groups and defaults:**

  | Group | Default | Mask |
  |---|---|---|
  | minecraft | y | unchanged, 15 masks |
  | steam | y | `.*/ubuntu12_32/reaper`. Steam starts every game, also Proton, under its reaper, which ends with the game; the client does not match. |
  | wine | n | `.*/wine(64)?(-preloader)?`. Every Windows program; wineserver is left out because it lingers. |
  | emulators | y | one alternation of common emulator binaries |
  | roblox | y | `.*/sober` |
  | gamescope | y | `.*/gamescope` |

- **Asking.**
  - Each group is asked once for all kids, with `ask_yn`.
  - `--yes` adds only groups given by option.
  - `--games LIST` means these and no others; `--no-games` means none; `--minecraft`/`--no-minecraft` keep working.
- **Merging.** Masks a kid already has are kept, and only missing ones are added. The group name is the description, shown by the sensor "Playing".
- **Tests.** `tk-agent/tests/test_game_masks.py` checks the masks against real exe paths, including ones that must not match: the Steam client, wineserver, KDE's dolphin.

## Non-goals

- Native Linux games outside Steam, and browser games: these are covered by the game lock and later by window titles.
- Turning on timekpr's enhanced activity monitor.
