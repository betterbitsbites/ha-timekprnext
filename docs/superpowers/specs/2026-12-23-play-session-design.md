# Play time on demand, and a game lock that is open only while play time runs (design)

Agreed with the human partner on 2026-12-23. The placeholder was tried on a real kid PC the same day: timekpr counted it as a PlayTime activity, and `ACTIVITY_COUNT` went back to 0 when it ended.

## Intent

Parents use the game lock (Pi-hole, firewall rules) to keep online games, browser games and the kid's phone off the network. Today the lock opens as soon as the kid has play time left, and stays open while nothing is played. The parents want the network open for games **only while play time runs**: start a game, it opens; stop playing, it closes, even with minutes left.

That leaves a gap: browser games, console or phone games, and online games that need the network before they start have no process timekpr counts. So the kid gets a button on its own card, **Start play time**: play time runs (and counts) without a game, and the network opens. **Stop play time** ends it, and also ends every game of the kid on its PCs. This helps when a game hangs in the background or in the tray and the kid cannot find it.

## Goals

- A per-kid setting for the game lock: **open while play time is left** (as before, the default) or **open only while play time runs**.
- Buttons **Start play time** and **Stop play time** and a select **Play duration** (15, 30, 60 min, until stopped; default 30) on the kid's card and on the parents' cards.
- Start: play time runs on the PC where the kid is active, and the game lock opens at once.
- Stop: ends the placeholder and every game of the kid on every PC; the game lock closes at once.
- Start is refused, with a reason the card shows, while the day waits for the parents' unlock, without play time left, or while the kid is not logged in and active at any PC.
- Play time started this way ends by itself after the duration, when play time is used up, at logout, or after 5 minutes of locked screen.

## Non-goals

- Counting time on the phone or console as play time (the phone's own time is Family Link's or the parked iPhone topic).
- Releasing single games.
- Changing the old lock behaviour for kids that keep "open while play time is left".

## Anti-goals

- A network that stays open after play stopped (the point of the feature).
- A start button that works while the day is not unlocked.
- Killing programs that are not games: Stop ends only processes that match the kid's play masks (and the placeholder).
- Touching timekpr other than through `timekpra`.

## Constraints

- timekpr counts a PlayTime activity by process owner and `/proc/<pid>/exe` only (`server/user/playtime.py`); it does not check the session. A copy of `sleep` under its own path, run as the kid, counts (tested). A symlink would not: `exe` resolves it.
- When play time is used up, timekpr terminates every matching process, the placeholder too.
- `tk-agent`: stdlib + paho-mqtt only, Python 3.10+. Run things as the kid with `setpriv` (as the screenshot code does): no PAM, no extra logind session.
- The kid's card uses no templates (ha-rbac); new entities for the kid go on the kid's device.
- Agents report sessions about every 45 s; HA learns of a game start or end with that delay.
- No real host or kid names in the repo.

## Approaches

- **A. Placeholder process (picked).** The agent runs a copy of `sleep` as the kid; a built-in mask makes timekpr count it. timekpr does the counting and the ending at zero, as for any game. Tested on a kid PC.
- **B. The add-on counts the time itself** while a "manual play" switch is on, and deducts it from the play budget. Rejected: timekpr would not know play runs, so its play limit could not end it, and the time shows in no timekpr counter.
- **C. A timekpr option for "PlayTime on".** None exists in `timekpra`.

## Design

### Placeholder

- The agent installs `/usr/local/lib/tk-agent/tk-playtime` at start (not the state dir `/var/lib/tk-agent`: it is 0700, the kid could not run it) (a copy of `/usr/bin/sleep`, mode 755, directory 755), replacing it if it differs.
- The add-on adds the activity `.*/tk-agent/tk-playtime[<play time label>]` to `play_activities` of every kid while the feature Play time is on (and to `play_known`, so it is removed when the feature goes off). Label: "Play time" / "Spielzeit", shown by the sensor "Playing".
- Start runs `tk-playtime <seconds>` as the kid (setpriv, own process group); the duration ends it by itself. "Until stopped" = until midnight.

### Protocol

- `Action` gets ops `play_start` (with `seconds`) and `play_stop`, on the existing per-kid action topic (every PC receives it, stale ones are dropped as today).
- `play_start`: an agent starts the placeholder only if the kid's primary session on this PC is graphical, active and unlocked, and no placeholder of the kid runs there yet. Several such PCs: each starts one (rare; play time counts once in the shared budget anyway).
- `play_stop`: every agent ends the kid's placeholder and every process of the kid whose exe matches the kid's current play activities (the same matching as the sensor "Playing"): SIGTERM, SIGKILL after 5 s.
- The agent ends its placeholder itself at logout and after 5 minutes of locked screen.

### Add-on

- Entities on the kid's device: buttons `play_start`, `play_stop`, select `play_duration`; sensor `play_session` with a text: "runs until 17:30", "not started", or why the last start was refused ("day not unlocked", "no play time left", "not at a PC"). Only while the feature Play time is on.
- Start checks, in this order: day locked → refuse; play time left ≤ 0 (limited) → refuse; no active graphical session reported → refuse; else send `play_start` and remember the session end time.
- Per-kid setting `game_lock_mode`: `left` (default, today's rule) or `running`. On the settings page, kid's tab, section Game lock: "Network open: while play time is left / only while play time runs".
- Game lock with `running`: locked = time is up (today's rule) **or** no play runs. "Play runs" = the sensor "Playing" is not `none`, **or** a started session has not yet shown up in a report (grace of 2 minutes after the start, so the network opens at once). Stop clears it at once. A report without play closes the lock (no debounce; a game restart may close it for one report).
- Pi-hole follows the login as today: with `running`, a kid that is not playing counts as locked.
- Cards: the buttons and the duration on the kid's card and on the parents' cards (app, built-in, Mushroom), the `play_session` text next to "Play running".

## Calls made after the builder check (author's calls, not the human partner's)

- **Closing delay:** with `running`, the lock closes when no play has been reported for 60 s (a report without play, and the next one too, or 60 s since the last report with play). So a launcher handing over to its game does not blink the network shut; play that really stopped closes it within about 1.5 minutes. Stop closes it at once.
- **Start without effect:** no acknowledgement in the protocol. The placeholder shows in the agent's next sessions report like any game (sensor "Playing" names the label "Play time"). The 2-minute grace ends when a report shows the placeholder, or after 2 minutes; if none shows it by then, the lock closes and `play_session` says "not started at any PC".
- **Duration and midnight:** the add-on computes the seconds (its clock and time zone, as for day boundaries) and sends them; "until stopped" = until the add-on's midnight.
- **Feature or mode changes:** the buttons work in both modes (with `left` they only make play time run; the network is open anyway). When the feature Play time goes off, the add-on sends `play_stop` for kids with a running session, and an agent ends its placeholder when the placeholder's mask is no longer in the kid's activities.
- **Pi-hole and other targets:** they get the same `game_lock` value through the existing listener and reconciler; nothing else changes there.
- **Day locked:** the snapshot's `locked` (day unlock on and today not unlocked). With day unlock off, Start is not gated by it.
- **Stop matches by owner:** only processes owned by the kid's uid, matched against that kid's activities.
- **Cards:** all card styles (app, app kid, built-in, Mushroom, kid) in both languages, in one release.

## Left to the builder

- Exact entity names and texts in both languages; the place of the buttons on each card.
- Where the agent keeps track of its placeholder process (pid, start time) and how it finds it again after an agent restart (a restart may end it with the agent's cgroup: acceptable, play simply stops).
- Logging.

## Calls made after the final review

- After Stop, play in reports that came within 15 s after it does not count (it is the stopped play), and the agent reports right after ending the games: the lock closes at once and stays closed.
- A second Start while a session runs is ignored. After an add-on restart, a running placeholder shows as "running".
- Start is also refused without PC time left, outside a desktop session, and without play groups.
- The closing delay counts from the add-on's last evaluation with play, so play that stopped closes within about 1–2 minutes.
