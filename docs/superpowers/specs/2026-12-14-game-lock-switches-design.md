# Game lock: switch HA entities off when time is up (design)

Approved 2026-12-14 (C: "ja, C bauen"; B: "B, und auch beim Ablauf der normalen Zeit soll OFF geschaltet werden").

## Intent

timekpr only knows the PlayTime processes it is told about. Browser games, unlisted games and games on other devices are not counted. Parents already have network-level controls in Home Assistant:
- rules of the pfSense integration;
- group assignments of the Pi-hole integration.

When a kid's time is up, tk-budget switches those entities off, so games are blocked in the network too. When time is available again, it switches them back on. Which entities, per kid, is configurable.

This is the "play-lock actions" of the first design (`2026-11-16-timekpr-ha-design.md`), with the direction reversed: the entities are allow switches, OFF = blocked.

## Goals

- **Option `game_lock`:** a list of `{kid, entity}` entries; several entries per kid are allowed, like `familylink`.
- **Locked:** a kid is locked when its play time is limited and 0, or its total time is limited and 0. This includes the day-unlock gate, where play is 0 until a parent unlocks.
- **Unlocked:** neither is the case.
- **Switching on transitions only (approach B):**
  - On lock, the kid's entities are switched off (`homeassistant.turn_off`); on unlock, they are switched on (`homeassistant.turn_on`).
  - A parent's manual change in between stays until the next transition.
  - After an add-on start, the first computed state is applied once (reconcile).
- **Retries:** HA calls run in a worker thread, never under the service lock. A failed call is retried every 30 s; only the newest state per kid counts.
- **Binary sensor "Game lock"** (`binary_sensor.tk_<kid>_game_lock`) on the parents' device, for dashboards and automations. It is published for every kid, also without configured entities.

## Non-goals

- No pfSense or Pi-hole code; any HA entity that `homeassistant.turn_on`/`turn_off` can switch works.
- No hysteresis. Time left only rises through a parent's action or a new day or week, so the state does not flap.
- The "play mode" (game network blocked by default, opened on demand) and the agent-side DNS filter are a separate project.

## Approaches

- **A. Strict:** keep the entities in line with the state on every tick. Rejected by the parents: manual exceptions would be undone.
- **B. Transitions only, chosen:** see Goals.

## Left to the builder

- Wording of the log lines.
- How the worker is wired into `main.py`, following `TelegramWorker`.

## Addendum 2026-12-14: actions and blocking rules (0.22.10)

Requested after 0.22.9: "es muss auch das können (nicht nur ON/OFF schalter)", with a Pi-hole script whose `enable: true` means blocked ("genau andersherum wie bei den Firewall-Regeln, weise darauf hin bei der Configuration"), and "die action auch variabel machen".

- **Entry fields.** An entry has `kid` and either `entity` (with optional `on_when_locked`) or `action` with optional `data`.
  - `on_when_locked: true` turns the entity on when locked.
  - `action` is any `domain.name` the parent sets; nothing is hard-coded.
  - `data` is a JSON object in one line, because add-on options hold no free-form maps. Values that are exactly `"$locked"` / `"$unlocked"` become the lock state / its opposite.
  - Invalid entries are skipped with a warning.
- **Retries per target.** Each target is retried on its own, and a failing one goes to the back of the queue.
- **`when` and order.** Requested later on: "bei Firewall-Regeln ist auch ein State-Reset nötig".
  - `when: both|locked|unlocked` limits an entry to one direction, e.g. `pfsense.kill_states` on lock only. A pending entry that does not apply to a newer state is dropped.
  - A kid's targets run in their configured order, so the state reset follows the rule.
  - A delay between them is left to a parent's own script.
- **Pi-hole guide.** The configuration text, the README and the guide `docs/game-lock-pihole.md` point out the two directions: allow rules go off, block groups go on.
