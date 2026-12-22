# Played without play time: found programs and new play groups (design)

Approved 2026-12-22 ("ok go") after a reviewed plan. Approach B: masks keep matching program paths only.

## Intent

A kid plays, but play time does not run, because no play group matches the game. Two cases prompted this: a native Steam game (CS2) that a kid said ran through Steam, and an Epic game that a kid starts through the Heroic launcher (Flatpak). Parents cannot see which program to add, or under which path it runs. The add-on should show them, and let them add it to a play group with a checkmark.

## Goals

- The agent detects game-like programs of a kid that run while **no** PlayTime activity runs, and reports them.
- The settings page lists them ("Played without play time") with PC, kid, last run and minutes. Parents add one to a play group (an existing group or a new one) with a checkmark, or ignore it.
- A mask added this way can be removed from its group again.
- A binary sensor tells parents while it happens.
- New default play groups that cover typical Linux gaming (Steam, Windows games through Heroic/Lutris/Bottles/umu, Minecraft, Roblox, emulators), based on real process data.

## Non-goals

- Releasing a single game without releasing its group. This needs timekpr's enhanced activity monitor, which stays off (later: approach A below).
- Counting browser games (no process of their own).
- Any detection while play time runs: then the agent reports nothing.

## Anti-goals

- A list full of noise (browsers, desktop, compilers): parents stop looking at it.
- Root reading files the kid controls beyond `/proc` (as with the existing scanner).
- Masks that make non-games count as play without the parents choosing so.

## Constraints

- timekpr only through `timekpra`; masks match `/proc/<pid>/exe` as `^mask$`, `[/\\]mask$` and `[/\\]mask ` (timekpr `playtime.py`). Masks must not contain `[`, `]` or `;`.
- Shared runners have the same path for every game: Steam's `.../ubuntu12_32/reaper`, Wine/Proton's `wine64-preloader`, `wine`, `java`. The game name is only in the command line.
- `tk-agent`: stdlib + paho-mqtt only, Python 3.10+.
- No real host or kid names in the repo.

## Approaches

- **A. Enhanced activity monitor on, exclusions in masks.** Enables releasing single games (Steam by `AppId=`, Windows games by `.exe` path, Java by jar). Needs a third direct edit of `/etc/timekpr/timekpr.conf` by `setup-kid-pc.sh`, and tighter masks since they also match command lines. **Deferred** with the single-game release.
- **B. Program paths only (picked).** Found programs are added as path masks; shared runners map to their group. No change to timekpr's configuration.
- **C. The agent subtracts released games itself.** Rejected: when play time runs out, timekpr ends the game before the agent can give time back.

## Design

### Step 0: real data (needs the human partner)

Before step 3, the human partner runs a process listing on two kid PCs: one while a game runs through Heroic (Flatpak), one while a Steam game runs. The results (program paths, parent chains, Flatpak or not) go into `spike/RESULTS.md` with placeholders.

### Step 1: the agent reports games that run without play time

- **When:** for each kid with a live, active, unlocked graphical session while timekpr counts **no** PlayTime activity for the kid (`self._activities[user]` false, the same signal that drives "Playing"). Otherwise the agent keeps no candidates and reports an empty list once.
- **What counts as game-like** (per process of the kid, from `/proc`, per tick of `interval_s`):
  - GPU: the process holds a DRM render client whose engine time (`drm-engine-gfx` / `drm-engine-render` in `/proc/<pid>/fdinfo/*`) grew since the last tick; or
  - CPU: its CPU time (`utime + stime` in `/proc/<pid>/stat`) grew by at least 20 % of one core since the last tick.

  A sign is needed on consecutive ticks for at least 3 minutes before the process becomes a candidate (short spikes do not count).
- **Left out:** a code list of known non-games: browsers (firefox, chrome/chromium, brave, vivaldi, opera, librewolf), desktop parts (plasmashell, kwin_*, Xwayland, gnome-shell, steamwebhelper, the Steam client itself), shells, compilers and build tools. Threads of a process count as the process.
- **Grouping:** candidates are keyed by exe path. For a shared runner the readable name comes from the command line: the first `*.exe` (basename) for Wine/Proton, `AppId=<n>` for reaper, the main class or jar for java; else the exe basename.
- **Report:** a new non-retained message on `timekpr/<host>/<kid>/unmatched`, payload `Unmatched` with a list of `{exe, name}`. Sent every tick while the list is non-empty (the add-on counts minutes from these reports), and once as an empty list when candidates disappear or play time starts.
- The agent reports regardless of the add-on's features; the add-on ignores the reports while the feature Play time is off for the kid.
- Flatpak processes: `readlink /proc/<pid>/exe` may show the path inside the sandbox (e.g. `/app/...`); it is reported as read. The mask uses the basename only, which timekpr matches the same way.
- Read failures of one process are skipped; a failing scan logs one warning per kid (like "Playing").

### Step 2: the add-on

- **Storage:** SQLite table `unmatched(kid, host, exe, name, first_seen, last_seen, minutes, ignored)`, key `(kid, host, exe)`. `minutes` grows by the time since the previous report of the same row, at most 2 × 60 s per report (a gap counts as a new run). Rows are deleted 14 days after `last_seen`. Ignore holds for the kid and exe on every PC; ignored rows stay hidden (their `last_seen` still updates).
- **Binary sensor** "Playing without play time" on the parents' device of each kid: on while any PC reported a non-empty list in the last 2 report intervals; attribute `programs` (names and PCs). Exists only while the feature **Play time** is on.
- **Settings page** → tab **General** → **Play groups** → list **Played without play time** (only while Play time is on): name, exe path (small), PC, kid, last run, minutes. Per row:
  - a checkbox and a group choice (existing groups, or "New group …" with a name field);
  - **Ignore**.
  On save the add-on adds the mask for the program and removes the row from the list. The mask is the exe basename, regex-escaped, as `.*/<basename>`; for a path below a game folder that would be too broad, the basename alone is still used (timekpr anchors at a `/`).
- **Shared runners:** when the exe is a shared runner, the row offers no mask. It says which group catches it (Windows games for Wine/Proton, Steam for reaper, Minecraft for java) and offers a button "Switch on Play: <group> for <kid>".
- **Removing masks:** each mask in the group editor gets an ×. Removing a mask is saved like any other group change and reaches the PCs the usual way (`play_known` makes the agents drop it).

### Step 3: new default play groups

Built from step 0 and step 1 data. Proposed set:

| Group | Default | Covers |
|---|---|---|
| Steam | on | every Steam game incl. Proton (reaper) |
| Windows games | on | Wine/Proton/umu started by Heroic, Lutris, Bottles, also as Flatpak; masks by runner paths of those launchers |
| All Windows programs | off | every Wine program (the old "Wine") |
| Minecraft | on | Minecraft and launchers; masks tightened where the data allows |
| Roblox | on | Sober |
| Emulators | on | as before |

gamescope is folded into another group or dropped if the data shows that Steam or Windows games already catch what runs in it.

**Migration:** a stored group whose name and masks equal the old default is replaced by its successor; each kid's switch moves with it (`Wine` → `All Windows programs`). Groups the parents changed or added stay untouched.

### Versions and docs

One version for add-on and agent (next minor). README: "Which games count as play" (new groups), "Played without play time". CHANGELOG with upgrade notes: agents before this version report nothing, the list stays empty.

## Calls I made (change if wrong)

- Detection thresholds: 3 minutes, 20 % of one core; GPU engine time growth. Launcher ancestry is used only for the readable name, not as a sign.
- Only while the feature Play time is on; not an experimental feature, since it reads nothing beyond what "Playing" already reads.
- 14 days retention; ignore is per kid and exe, permanent until the row expires unseen.
- The mask is always `.*/<basename>`.

## Left to the builder

Exact payload encoding of the list, the known non-game list, parsing of `fdinfo` per driver (amdgpu, i915/xe, nouveau; the NVIDIA driver may not expose engine time, then CPU and launcher signs carry it), entity ids, page layout within the existing style.
