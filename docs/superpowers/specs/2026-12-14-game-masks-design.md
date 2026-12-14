# Game masks: count common games as PlayTime, set from Home Assistant (design)

Approved 2026-12-14: approach A ("A, bau es"), plus "Gut wäre es, wenn man die Muster unter configuration anpassen/erweitern könnte". This replaces an unreleased first version in which `setup-kid-pc.sh` asked about game groups.

## Intent

timekpr counts PlayTime only for processes that match a kid's activity masks. Until now, `setup-kid-pc.sh` offered Minecraft only, so Steam games, Windows games and emulators ran as normal PC time. Parents want to choose per kid in Home Assistant which kinds of games count, and to adjust or extend the masks themselves.

## Decisions

- **Add-on option `play_groups`.** A list of `{name, masks, default}`: masks separated by `;`, and `default` = the switch state for a kid that has none stored yet. Pre-filled with six groups:

  | Group | Default | Masks |
  |---|---|---|
  | Minecraft | on | the 15 tested masks |
  | Steam | on | `.*/ubuntu12_32/reaper` (every Steam game, also Proton; not the client) |
  | Wine | off | `.*/wine(64)?(-preloader)?` (every Windows program; not wineserver) |
  | Emulators | on | one alternation of common emulator binaries |
  | Roblox | on | `.*/sober` |
  | gamescope | on | `.*/gamescope` |

  Parents edit, remove or add groups there.
  - A group name is letters, digits, space, `_` and `-`; it becomes the timekpr description, shown by the sensor "Playing".
  - Masks that contain `[`, `]` or `;`, or are no valid regex, are skipped with a warning.
- **Exe path only.** timekpr matches a mask against `/proc/<pid>/exe`, anchored `^mask$` (and `/mask` at the end of the path). It matches the command line only with its enhanced activity monitor, which stays off, so the masks are written for exe paths.
- **Switches.** One switch "Play: <group>" per kid and group on the kid's device. It is stored per kid, and toggling it applies at once, with apply feedback like the other settings.
- **Transport.** `Settings` gains `play_activities` (the wanted entries, timekpr format `mask[name];…`) and `play_known` (every mask the add-on has ever sent for this kid, `;`-separated).
  - An empty `play_known` means HA does not manage masks; old add-ons and agents ignore the fields.
- **Agent merge.** Each tick the agent compares the kid's activities with the merge of:
  - the current entries whose mask is neither known nor wanted (the parents' own timekpr masks), kept in order;
  - then the wanted entries.

  If the merge differs, it writes it with `timekpra --setplaytimeactivities`. Masks added by older setup scripts (e.g. `.*java.*[Minecraft]`) are in `play_known` once the add-on sends them, so switching Minecraft off removes them.
- **Setup script.** It no longer asks about games. `--minecraft`, `--no-minecraft`, `--games` and `--no-games` are accepted and ignored, with a note.

## Non-goals

- Turning on timekpr's enhanced activity monitor.
- Dashboard cards for the switches; they are on the kid's device.
- Native Linux games outside Steam, and browser games: these are covered by the game lock and later by window titles.
