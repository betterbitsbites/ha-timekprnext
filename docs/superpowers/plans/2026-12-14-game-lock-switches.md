# Game lock switches Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When a kid's play or total time is up, tk-budget switches the kid's configured HA entities off; when time is available again, it switches them on.

**Architecture:**
- `BudgetService._publish` computes the per-kid "locked" state from the snapshot, puts it into the state JSON (`game_lock`), and calls a listener on each change. The first computation after a start counts as a change.
- A new `GameLockWorker` in `tk_budget/game_lock.py` receives `(kid, locked)` and calls `homeassistant.turn_off` / `turn_on` for the kid's entities over the HA WebSocket API, in its own thread, with retries.
- `main.py` wires both together from the new option `game_lock`.

**Tech Stack:** Python 3 stdlib, existing `HaWebSocket` (`tk_budget/dashboard.py`), MQTT discovery.

**Spec:** `docs/superpowers/specs/2026-12-14-game-lock-switches-design.md`

## Global Constraints

- Add-on and agent share one version; this release is 0.22.9 everywhere: `tk-budget/config.yaml`, `tk-budget/tk_budget/__init__.py`, the version test in `tk-budget/tests/test_main.py`, `tk-agent/pyproject.toml`, `tk-agent/tk_agent/__init__.py`, `PKGBUILD`. Add a `CHANGELOG.md` entry.
- Locked = (total limited and effective left ≤ 0) or (play limited and play left ≤ 0).
- Switch only on transitions; the first state after a start is applied once.
- HA calls never run under the service lock; a failed call is retried every 30 s, and only the newest state per kid counts.
- No real entity names in the repo: use placeholders like `switch.pfsense_rule_games_kid_a`.

## Review Focus

- **Kid with no entities configured:** the sensor works, and the worker makes no HA call. Pinned by Task 2 `test_kid_without_entities_makes_no_call`.
- **HA down at start:** the state is retried until it lands, and a newer state replaces an older pending one. Pinned by Task 2 `test_failed_call_is_retried_and_newest_wins`.
- **Unlimited kid** (limits off): never locked. Pinned by Task 1 `test_unlimited_kid_is_never_locked`.
- **Day-unlock gate** (play 0 until unlocked): locked until unlock. Covered by the play-0 rule; pinned by Task 1 `test_day_gate_locks_and_unlock_frees`.
- **Invalid option entries** (bad kid name, empty entity): skipped with a warning. Pinned by Task 3 `test_game_lock_option_parsing`.

---

### Task 1: Locked state in the service

**Files:**
- Modify: `tk-budget/tk_budget/service.py` (`__init__`, `_publish`, new `set_game_lock_listener`)
- Modify: `tk-budget/tk_budget/discovery.py` (binary sensor in `entities()`, parents' device)
- Test: `tk-budget/tests/test_service.py`

**Interfaces:**
- Produces:
  - `BudgetService.set_game_lock_listener(fn: Callable[[str, bool], None]) -> None`. `fn(kid, locked)` is called on each change of `locked` per kid, and once for the first state after start.
  - State JSON key `"game_lock": bool`.
  - Entity `binary_sensor.tk_<kid>_game_lock` (obj `game_lock`, name "Game lock", `mdi:controller-off`) on `_parents_device(kid)`.

- [ ] **Step 1:** Write the tests `test_game_lock_follows_play_and_total`, `test_unlimited_kid_is_never_locked` and `test_day_gate_locks_and_unlock_frees`:
  - The listener records the calls.
  - Play limited with 0 left gives `[(kid, True)]` once. Further publishes with an unchanged state add no call.
  - `adjust_play +15` gives `(kid, False)`.
  - Total used up gives `True`.
  - The state JSON has `game_lock`.
  - Discovery has `binary_sensor` `tk_<kid>_game_lock`.
- [ ] **Step 2:** Run `python -m pytest -q --rootdir=tk-budget -c tk-budget/pyproject.toml tk-budget/tests/test_service.py -k game_lock`. Expected: FAIL.
- [ ] **Step 3:** Implement it: in `_publish`, `locked = (s.limited and s.eff <= 0) or (s.play_limited and play_s <= 0)`. Keep `self._game_lock: dict[str, bool]`. Call the listener outside the snapshot math, but it may run under the lock, because the worker only queues.
- [ ] **Step 4:** Run the add-on suite. Expected: all pass.
- [ ] **Step 5:** Commit `feat(budget): game lock state per kid`.

### Task 2: GameLockWorker

**Files:**
- Create: `tk-budget/tk_budget/game_lock.py`
- Test: `tk-budget/tests/test_game_lock.py`

**Interfaces:**
- Consumes: `connect() -> ws`, where `ws(type_, **kw)` and `ws.close()` behave like `HaWebSocket`.
- Produces:
  - `GameLockWorker(connect, entities: dict[str, list[str]], retry_s: float = 30)`.
  - `.set(kid: str, locked: bool) -> None`: queues; the newest state per kid wins.
  - `.apply_once() -> bool | None`: one pending kid; True applied, False failed (stays pending), None nothing pending.
  - `.start() -> threading.Thread`.

- [ ] **Step 1:** Write the tests:
  - `test_lock_turns_entities_off_unlock_on`: `call_service` with `domain="homeassistant"`, `service="turn_off"`, `service_data={"entity_id": [..]}`, then `turn_on`.
  - `test_kid_without_entities_makes_no_call`.
  - `test_failed_call_is_retried_and_newest_wins`: the first connect raises. `set(True)` then `set(False)` before the retry gives a single later `turn_on`.
- [ ] **Step 2:** Run `... tk-budget/tests/test_game_lock.py`. Expected: FAIL (no module).
- [ ] **Step 3:** Implement with `dict` pending plus `threading.Condition`. The loop runs `apply_once` and waits `retry_s` after a failure. Log each switch at INFO.
- [ ] **Step 4:** Run the tests. Expected: pass.
- [ ] **Step 5:** Commit `feat(budget): worker that switches game lock entities`.

### Task 3: Option, wiring, docs, release bump

**Files:**
- Modify: `tk-budget/tk_budget/main.py` (`_load_game_lock`, `load_options`, `main`)
- Modify: `tk-budget/config.yaml` (option `game_lock: []`, schema `- kid: str / entity: str`)
- Modify: `tk-budget/translations/en.yaml`, `de.yaml`
- Modify: `README.md` (section "Game lock"), `CHANGELOG.md`, version files (Global Constraints)
- Test: `tk-budget/tests/test_main.py`

**Interfaces:**
- Consumes: Task 1 listener and Task 2 worker.
- Produces: `opts["game_lock"]: dict[str, list[str]]`.

- [ ] **Step 1:** Write the tests:
  - `test_game_lock_option_parsing`: `[{"kid":"kid-a","entity":"switch.a"},{"kid":"kid-a","entity":"switch.b"},{"kid":"Bad Kid","entity":"switch.c"},{"kid":"kid-b","entity":""}]` gives `{"kid-a": ["switch.a","switch.b"]}`.
  - The config.yaml test checks `game_lock: []` and the schema, and the translations have `game_lock`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement the parsing. In `main()`, when `game_lock` is not empty and `SUPERVISOR_TOKEN` is set, start `GameLockWorker(lambda: HaWebSocket(token), opts["game_lock"])` and call `service.set_game_lock_listener(worker.set)`. Then write the docs and bump the versions.
- [ ] **Step 4:** Run all three suites. Expected: all pass.
- [ ] **Step 5:** Commit `feat(budget): game lock switches (0.22.9)`.
