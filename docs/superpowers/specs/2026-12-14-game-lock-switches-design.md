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
