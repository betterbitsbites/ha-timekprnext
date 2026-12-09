# Experimental features, step 1 (switches and card) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add-on option section `experimental` switches remote-connect links and ending sessions on and off; switched-on features appear in a separate "Experimental" card on the parents' dashboard, on a parents-only HA device; plus the Plasma screenshot probe that opens step 2.

**Architecture:** `load_options` parses `experimental` into a dict of four booleans that `BudgetService`, the dashboard keeper and the card generator receive. Discovery moves the two session buttons to a device "Screen time <kid> · Parents"; the service announces or clears them by switch. Cards lose connect links and session buttons in the main card and gain `experimental_card`.

**Tech Stack:** Python 3.10+, pytest, HA MQTT discovery, Lovelace YAML (builtin, Mushroom).

**Spec:** `docs/superpowers/specs/2026-12-09-experimental-design.md` (step 1 of "Delivery in two steps"; step 2, the screenshot, gets its own plan once the probe in Task 6 has run on a real Plasma PC).

## Global Constraints

- Add-on options: `experimental: {remote_connect: false, end_sessions: false, screenshot: false, screenshot_notify_kid: true}`; a missing key means all off, notify on.
- No entity id, unique id, entity name, device name or MQTT topic contains "experimental". Session buttons keep `unique_id` `tk_<kid>_end_inactive_sessions` / `tk_<kid>_logout` and `default_entity_id` `button.tk_<kid>_…`.
- Parents-only device: name `Screen time <kid> · Parents`, identifiers `[f"tk_budget_{kid}_parents"]`, manufacturer/model as the existing device.
- Card title: en `Experimental · {kid}`, de `Experimentell · {kid}`. The kid card and kid dashboards never show experimental content.
- Add-on version 0.19.0 (`tk-budget/config.yaml`, `tk-budget/tests/test_main.py`), CHANGELOG entry saying links and session buttons are off until switched on. Agent unchanged in step 1.
- Placeholders only (`kid-a`, `pc1`, `<kid-user>`). English code, docs, commits; commit trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Options from before 0.19.0 (no `experimental` key, or `experimental: null`) → add-on starts, all features off, notify on.
2. Garbage values (`"yes"`, `1`) in the switches → treated as off (only `True` counts), no crash.
3. A switch turned off after it was on → the session buttons disappear from HA at start (empty retained discovery payload), not only stop working.
4. `remote_connect` off while an agent still publishes `connect` → link server 404, presence `link` and `connect` empty.
5. All switches off → no experimental card at all (not an empty card); the kid card unchanged in every case.

---

### Task 1: Options

**Files:**
- Modify: `tk-budget/tk_budget/main.py` (`load_options`, new `_load_experimental`)
- Modify: `tk-budget/config.yaml` (options, schema), `tk-budget/translations/en.yaml`, `de.yaml`
- Test: `tk-budget/tests/test_main.py`

**Interfaces:**
- Produces: `EXPERIMENTAL_DEFAULTS: dict[str, bool]` and `_load_experimental(raw: object) -> dict[str, bool]` in `main.py`; `load_options(...)["experimental"]` with exactly the keys `remote_connect, end_sessions, screenshot, screenshot_notify_kid`.

- [ ] **Step 1: Failing tests** in `test_main.py`:
  - `test_experimental_defaults_when_missing`: options without the key → `{"remote_connect": False, "end_sessions": False, "screenshot": False, "screenshot_notify_kid": True}`; same for `"experimental": None`.
  - `test_experimental_only_true_counts`: `{"remote_connect": True, "end_sessions": "yes", "screenshot": 1, "screenshot_notify_kid": False}` → `remote_connect` True, `end_sessions` False, `screenshot` False, notify False.
  - `test_config_yaml_experimental`: `config.yaml` options have the defaults above and the schema `experimental: {remote_connect: bool, end_sessions: bool, screenshot: bool, screenshot_notify_kid: bool}`; both translations have `configuration.experimental.name` and `fields` for all four keys.
- [ ] **Step 2: Run** `cd tk-budget && python -m pytest -q tests/test_main.py` — Expected: the three tests fail (KeyError / assertion).
- [ ] **Step 3: Implement.** Only `is True` counts, except `screenshot_notify_kid`, which is False only for `is False`. Translations: section name en "Experimental" / de "Experimentell", description "Features that reach into the kid's PC. Off = not visible anywhere." / German equivalent; field names en "Remote connect links", "End sessions", "Screenshot on demand", "Tell the kid about a screenshot" (de "Aufschalt-Links", "Sitzungen beenden", "Bildschirmfoto auf Anforderung", "Kind über Bildschirmfoto informieren"), each with a one-line description.
- [ ] **Step 4: Run** the file — Expected: PASS.
- [ ] **Step 5: Commit** `feat(budget): option section experimental`.

### Task 2: Parents-only device and session buttons by switch

**Files:**
- Modify: `tk-budget/tk_budget/discovery.py`, `tk-budget/tk_budget/service.py`, `tk-budget/tk_budget/main.py` (pass the switches)
- Test: `tk-budget/tests/test_service.py` (and the discovery tests there or in a new `tests/test_discovery.py`)

**Interfaces:**
- Consumes: Task 1's `opts["experimental"]`.
- Produces: `discovery.session_entities(kid: str) -> list[tuple[str, dict]]`, `discovery.session_topics(kid: str) -> list[str]`, `discovery.PARENTS_DEVICE_SUFFIX = "_parents"`; `BudgetService(..., features: Mapping[str, bool] = {})` stored as `self._features`.

- [ ] **Step 1: Failing tests:**
  - `test_session_buttons_on_parents_device`: `session_entities("kid-a")` gives two buttons with unique ids `tk_kid-a_end_inactive_sessions`, `tk_kid-a_logout`, device identifiers `["tk_budget_kid-a_parents"]`, device name `Screen time kid-a · Parents`; `entities("kid-a")` no longer contains them.
  - `test_no_experimental_in_discovery`: no topic or JSON payload from `entities`, `session_entities` contains "experimental" (case-insensitive).
  - `test_session_buttons_announced_when_on` / `test_session_buttons_cleared_when_off`: service with `features={"end_sessions": True}` publishes both configs retained; with all off it publishes `""` retained on both `session_topics`.
  - `test_end_session_cmd_ignored_when_off`: `cmd` `end_inactive` and `logout` publish no `action` when off; publish it when on (existing behaviour).
- [ ] **Step 2: Run** `cd tk-budget && python -m pytest -q tests/test_service.py` — Expected: new tests fail.
- [ ] **Step 3: Implement.** `_base` gets an optional `device` override; `session_entities` builds the two buttons (same names, icons, `payload_press` as today) with the parents device. `_announce` publishes `session_entities` when `end_sessions`, else clears `session_topics`. `_on_cmd` logs `"%s: %s ignored, end_sessions is off"` and returns. `main()` passes `features=opts["experimental"]`.
- [ ] **Step 4: Run** the tk-budget suite — Expected: PASS (fix existing tests that expected the buttons in `entities`).
- [ ] **Step 5: Commit** `feat(budget): session buttons on a parents-only device, only with experimental end_sessions`.

### Task 3: Remote connect links by switch

**Files:**
- Modify: `tk-budget/tk_budget/service.py` (`_where`, `connect_url`)
- Test: `tk-budget/tests/test_service.py`

**Interfaces:**
- Consumes: `self._features` (Task 2).

- [ ] **Step 1: Failing tests:**
  - `test_where_without_links_when_remote_off`: sessions with `connect="rdp://pc1"` and features off → each `where` entry has `connect == ""` and `link == ""`.
  - `test_connect_url_none_when_remote_off`: `connect_url("kid-a", "pc1")` is None when off, the URL when `remote_connect` on.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** with one helper `_remote_on(self) -> bool`.
- [ ] **Step 4: Run** the suite — Expected: PASS.
- [ ] **Step 5: Commit** `feat(budget): remote connect links only with experimental remote_connect`.

### Task 4: Cards

**Files:**
- Modify: `tk-budget/tk_budget/cards.py`, `tk-budget/tk_budget/dashboard.py` (`build_config`, `sync`, `DashboardKeeper`), `tk-budget/tk_budget/main.py` (`start_dashboard`), `scripts/gen-cards.py`, regenerate `docs/cards/`
- Test: `tk-budget/tests/test_cards.py`, `tk-budget/tests/test_dashboard.py`

**Interfaces:**
- Consumes: Task 1's switches dict.
- Produces: `cards.experimental_card(kid: str, eid: EidFn, style: str, lang: str, features: Mapping[str, bool]) -> dict | None`; `build_config(..., features: Mapping[str, bool] = {})`, `sync(..., features=...)`, `DashboardKeeper(..., features=...)`.

- [ ] **Step 1: Failing tests:**
  - `test_main_cards_without_links_and_session_buttons`: for builtin and Mushroom, en and de, the YAML of `card(...)` contains neither `end_inactive_sessions`, `logout` nor `p.link`/the connect word.
  - `test_experimental_card_none_when_all_off`.
  - `test_experimental_card_parts`: with only `remote_connect` → connect links from `presence` `where` (`p.link`), no buttons; with only `end_sessions` → both buttons with the existing confirmations; title `Experimental · kid-a` / `Experimentell · kid-a`; for both styles.
  - `test_screenshot_switch_alone_gives_no_card_in_step_1`: `{"screenshot": True}` only → None (the screenshot rows come with step 2).
  - `test_dashboard_appends_experimental_card`: `build_config` with `features={"end_sessions": True}` puts the experimental card right after the kid's card; kid dashboards (`sync(kid_dashboards=True)`) never contain it.
- [ ] **Step 2: Run** `cd tk-budget && python -m pytest -q tests/test_cards.py tests/test_dashboard.py` — Expected: FAIL.
- [ ] **Step 3: Implement.** Builtin: a vertical-stack/entities card in the style of the current sessions section; Mushroom: title card + the existing markdown link row + the two entity cards in a 2-column grid with `fill_container`. Missing session button entities (`KeyError` from ids) → the card omits those rows. `gen-cards.py` additionally writes `docs/cards/experimental-{style}-{lang}.yaml` with all switches on.
- [ ] **Step 4: Run** the suite and `python3 scripts/gen-cards.py` — Expected: PASS; regenerated files differ only by the removed rows and the new files.
- [ ] **Step 5: Commit** `feat(budget): experimental card; links and session buttons leave the main card`.

### Task 5: Docs and version

**Files:**
- Modify: `README.md`, `CHANGELOG.md`, `tk-budget/config.yaml`, `tk-budget/tests/test_main.py`

- [ ] **Step 1:** version test to `0.19.0`; run it — Expected: FAIL; bump `config.yaml` — PASS.
- [ ] **Step 2:** README: new section "Experimental features" under Features in detail (the switches, what off means, the parents-only device; screenshot announced as coming with the next step); option table row `experimental`; "Presence and remote links" and "Sessions" sections say they need the switch; ha-rbac section: do not grant "Screen time <kid> · Parents". CHANGELOG "Add-on 0.19.0" with the upgrade note. Link check: `python3 $CLAUDE_JOB_DIR/tmp/checklinks.py README.md CHANGELOG.md` — Expected: no broken anchors.
- [ ] **Step 3:** run all three suites (`protocol`, `tk-budget`, `tk-agent`) — Expected: PASS.
- [ ] **Step 4: Commit** `docs: experimental features (switches, card, parents-only device); 0.19.0`.

### Task 6: Screenshot probe for step 2

**Files:**
- Create: `spike/probe-screenshot.sh`

- [ ] **Step 1:** Script, run as root on a Plasma PC with the kid logged in: `sudo spike/probe-screenshot.sh <kid-user>`. It finds the kid's graphical session (`loginctl`), copies the environment from the kid's `plasmashell` process (`/proc/<pid>/environ`: `XDG_RUNTIME_DIR`, `DBUS_SESSION_BUS_ADDRESS`, `WAYLAND_DISPLAY`, `DISPLAY`, `XAUTHORITY`, `XDG_CURRENT_DESKTOP`), then tries in order (a) `runuser -u <kid> -- env … spectacle -b -n -f -o <dir>/a.png` and (b) `systemd-run --user --machine=<kid>@ --wait --pipe … spectacle -b -n -f -o <dir>/b.png`, each with timeout 15 s, then `notify-send -a "Screen time" "probe"` the same two ways. It prints per attempt exit code, stderr, file size and image dimensions (`magick identify` or `identify`), prints the versions of spectacle, plasmashell and ImageMagick, and deletes the pictures (asks before keeping one with `--keep`). `bash -n` and `shellcheck` if installed — Expected: clean.
- [ ] **Step 2: Commit** `spike: screenshot probe for Plasma`.
