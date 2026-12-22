# Played Without Play Time Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Agents report game-like programs that run while no PlayTime activity runs; the add-on lists them on the settings page, raises a binary sensor, and lets parents add them to a play group or ignore them.

**Architecture:** A new agent module samples the kid's processes from `/proc` (CPU time, DRM engine time) and publishes a non-retained `Unmatched` report per host and kid. tk-budget stores the reports in SQLite, adds state fields for a parents' binary sensor, and the settings page gets a list with add/ignore actions plus mask chips with ×. This plan covers spec steps 1 and 2; step 3 (new default groups) gets its own plan after step 0's data.

**Tech Stack:** Python 3.10+ stdlib (agent), paho-mqtt, SQLite, plain JS settings page (`tk-budget/tk_budget/web/settings.html`), pytest.

**Spec:** `docs/superpowers/specs/2026-12-22-unmatched-games-design.md`

## Global Constraints

- `tk-agent`: stdlib + paho-mqtt only, Python 3.10+. timekpr only through `timekpra` (this plan does not touch timekpr).
- No real hostnames, usernames or kid names in code, tests or docs; use `kid-a`, `pc1`, `<kid-user>`.
- Masks must not contain `[`, `]` or `;`; timekpr matches `^mask$`, `[/\\]mask$`, `[/\\]mask `.
- Thresholds: a sign on consecutive ticks for at least 180 s; CPU sign = CPU time growth ≥ 20 % of one core since the last tick; GPU sign = DRM engine time growth since the last tick.
- Retention 14 days after `last_seen`; minutes grow by the gap to the previous report, at most 120 s per report.
- Binary sensor on while a non-empty report from any PC is at most 120 s old.
- The feature only exists while the advanced feature **Play time** is on.
- One version everywhere: 0.26.0 (`tk-budget/config.yaml`, `tk-budget/tk_budget/__init__.py`, `tk-budget/tests/test_main.py`, `tk-agent/pyproject.toml`, `tk-agent/tk_agent/__init__.py`, `tk-agent/packaging/PKGBUILD`).
- After any change in `protocol/tk_protocol`, run `scripts/sync-protocol.sh` (`test_vendored_protocol.py` checks the copy).
- Commit messages: no `Claude-Session` lines; end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- A process that dies and gets a new pid with the same exe (game restart): the 180 s must start again, not carry over from the old pid (Task 2 test `test_restart_starts_over`).
- An exe basename containing `[`, `]` or `;`: no mask may be produced; the row offers no add (Task 4 test `test_mask_for_refuses_brackets`).
- A report from an agent while the kid's Play time feature is off: nothing stored, no sensor (Task 5 test `test_ignored_while_play_time_off`).
- Agent restart in the middle of a game: the empty report must not be required for the sensor to fall; it falls after 120 s without reports (Task 5 test `test_sensor_falls_without_reports`).
- Malformed or oversized `programs` field (kid-controlled names): parsing caps entries and length, never raises outside `ValueError` (Task 1 test `test_decode_programs_caps`).

---

### Task 1: Protocol topic and payload

**Files:**
- Modify: `protocol/tk_protocol/topics.py`, `protocol/tk_protocol/payloads.py`
- Test: `protocol/tests/test_topics.py`, `protocol/tests/test_payloads.py`
- Then: `scripts/sync-protocol.sh`

**Interfaces:**
- Produces: `topics.unmatched(host: str, kid: str) -> str` = `timekpr/<host>/<kid>/unmatched`; `topics.parse_unmatched_topic(topic: str) -> tuple[str, str] | None`; `@dataclass(frozen=True) class Unmatched(_Payload): programs: str = ""`; `encode_programs(items: list[tuple[str, str]]) -> str`; `decode_programs(s: str) -> list[tuple[str, str]]`.
- Encoding: one entry per line `exe\tname`; tabs, newlines and control characters are dropped from exe and name; at most 20 entries, exe ≤ 512 chars, name ≤ 120 chars. `decode_programs` skips lines without a tab and applies the same caps.

- [ ] **Step 1: Write the failing tests**

```python
def test_unmatched_topic_roundtrip():
    assert topics.unmatched("pc1", "kid-a") == "timekpr/pc1/kid-a/unmatched"
    assert topics.parse_unmatched_topic("timekpr/pc1/kid-a/unmatched") == ("pc1", "kid-a")
    assert topics.parse_unmatched_topic("timekpr/pc1/kid-a/sessions") is None

def test_programs_roundtrip():
    items = [("/opt/game/bin/game", "game"), ("/usr/bin/wine64-preloader", "Hollow Knight.exe")]
    assert decode_programs(encode_programs(items)) == items
    assert Unmatched.from_json(Unmatched(encode_programs(items)).to_json()).programs == encode_programs(items)
    assert Unmatched.from_json("{}").programs == ""

def test_encode_programs_strips_control_chars():
    assert decode_programs(encode_programs([("/a\tb", "x\ny\x1b")])) == [("/ab", "xy")]

def test_decode_programs_caps():
    s = "\n".join(f"/e{i}\t{'n' * 500}" for i in range(50)) + "\nno-tab-line"
    out = decode_programs(s)
    assert len(out) == 20 and all(len(n) == 120 for _, n in out)
```

- [ ] **Step 2: Run** `cd protocol && python -m pytest -q tests/test_topics.py tests/test_payloads.py` — Expected: FAIL (names not defined).
- [ ] **Step 3: Implement** the topic functions (same style as `applied`/`parse_applied_topic`) and the payload plus both helpers in `payloads.py`.
- [ ] **Step 4: Run** the protocol tests, then `scripts/sync-protocol.sh` and `cd tk-budget && python -m pytest -q tests/test_vendored_protocol.py` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(protocol): unmatched programs report`.

---

### Task 2: Agent detector of game-like processes

**Files:**
- Create: `tk-agent/tk_agent/gamelike.py`
- Test: `tk-agent/tests/test_gamelike.py`

**Interfaces:**
- Produces: `class GameDetector(proc_root: str = "/proc", uid_of: Callable[[str], int] = ..., clk_tck: int = os.sysconf("SC_CLK_TCK"))` with `observe(user: str, now: float) -> list[tuple[str, str]]` (sorted `(exe, name)` of candidates, one per exe) and `reset(user: str) -> None` (forget all state of the user).
- Module constants: `SUSTAIN_S = 180`, `CPU_SHARE = 0.2`, `NOT_GAMES: frozenset[str]` of exe basenames: `firefox`, `firefox-bin`, `librewolf`, `chrome`, `chromium`, `brave`, `vivaldi-bin`, `opera`, `plasmashell`, `kwin_wayland`, `kwin_x11`, `Xwayland`, `gnome-shell`, `steam`, `steamwebhelper`, `bash`, `zsh`, `fish`, `sh`, `cc1`, `cc1plus`, `rustc`, `cargo`, `make`, `ninja`, `ld`, `code`, `electron`, `discord`, `baloo_file`, `kded6`, `krunner`.
- Per process: key `(pid, starttime)` (field 22 of `/proc/<pid>/stat`, so a reused pid is a new process); CPU = fields 14+15 after the last `)`; GPU = sum of `drm-engine-gfx` and `drm-engine-render` (ns) over `/proc/<pid>/fdinfo/*`, counted once per `drm-client-id`. Ownership as in `ProcScanner`: `lstat(/proc/<pid>/exe).st_uid`.
- A process with a sign on this tick keeps its `since`; without a sign its `since` resets. Candidate when `now - since >= SUSTAIN_S`. The first observation of a process has no delta and is no sign.
- Name: for exe basenames `wine`, `wine64`, `wine-preloader`, `wine64-preloader`: the basename of the first cmdline token ending in `.exe` (split on `/` and `\`); for `java`: basename of the token after `-jar`, else `java`; for `reaper`: `Steam app <n>` from `AppId=<n>`; else the exe basename.

- [ ] **Step 1: Write the failing tests** with a fake `/proc` tree in `tmp_path` (helper `fake_proc(tmp_path, pid, exe, cmdline, utime, stime, start, fdinfo={})`, owner = current uid, `uid_of=lambda u: os.getuid()`, `clk_tck=100`):

```python
def test_cpu_sign_needs_180_s():          # 30 % of a core every 45 s
    # observe at t=0,45,...,135 -> []; at t=180 -> [("/opt/g/game", "game")]
def test_gpu_sign_counts_without_cpu():   # drm-engine-gfx grows, CPU flat -> candidate at 180 s
def test_gpu_client_counted_once():       # two fds with the same drm-client-id do not double
def test_gap_resets():                    # sign at 0..90, none at 135, sign again -> not before 315
def test_restart_starts_over():           # same exe, new pid+starttime at t=135 -> not a candidate at 180
def test_not_games_left_out():            # firefox with 90 % CPU for 300 s -> []
def test_other_users_left_out():          # exe owned by another uid -> []
def test_names():                         # wine64-preloader + 'Z:\\Games\\HK\\Hollow Knight.exe' -> 'Hollow Knight.exe'
                                          # java -jar /x/launcher.jar -> 'launcher.jar'; reaper AppId=730 -> 'Steam app 730'
def test_vanished_process_is_skipped():   # stat removed between ticks: no exception, no candidate
```

Each test asserts `observe(...)` return values at the stated times.

- [ ] **Step 2: Run** `cd tk-agent && python -m pytest -q tests/test_gamelike.py` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `gamelike.py` as specified.
- [ ] **Step 4: Run** the test file — Expected: PASS.
- [ ] **Step 5: Commit** `feat(agent): detect game-like processes`.

---

### Task 3: Agent reports unmatched programs

**Files:**
- Modify: `tk-agent/tk_agent/agent.py` (constructor gains `detector: GameDetector | None = None`; `main.py` passes `GameDetector()`), `tk-agent/tk_agent/main.py`
- Test: `tk-agent/tests/test_agent.py`

**Interfaces:**
- Consumes: Task 1 `topics.unmatched`, `Unmatched`, `encode_programs`; Task 2 `GameDetector.observe/reset`.
- Behaviour, in `_report_sessions(user)` after the primary session `p` is known: if `p` is graphical, active, unlocked **and** `not self._activities.get(user)`: `items = detector.observe(user, time.monotonic())`; else `detector.reset(user)` and `items = []`. Publish `Unmatched(encode_programs(items))` non-retained on `topics.unmatched(host, user)` when `items` is non-empty, and once when it becomes empty after a non-empty report. Exceptions from the detector: one warning per user (like `_playing_warned`), treated as `[]`.

- [ ] **Step 1: Write the failing tests** with a fake detector returning a scripted list:

```python
def test_unmatched_published_while_no_activity():   # activities 0, active session -> payload on timekpr/pc1/kid-a/unmatched, retain False
def test_unmatched_repeated_every_tick():           # two ticks with the same list -> two publishes
def test_unmatched_empty_once():                    # list -> [] -> [] : exactly one empty publish
def test_unmatched_not_while_playing():             # activities 1 -> detector.reset called, nothing published
def test_unmatched_not_when_locked():               # locked session -> reset, nothing published
def test_detector_error_logged_once():              # detector raises twice -> one warning, no publish
```

- [ ] **Step 2: Run** `cd tk-agent && python -m pytest -q tests/test_agent.py -k unmatched` — Expected: FAIL.
- [ ] **Step 3: Implement** in `agent.py` and wire `GameDetector()` in `main.py`.
- [ ] **Step 4: Run** `cd tk-agent && python -m pytest -q` — Expected: all PASS.
- [ ] **Step 5: Commit** `feat(agent): report programs played without play time`.

---

### Task 4: Store and mask helpers in the add-on

**Files:**
- Modify: `tk-budget/tk_budget/store.py`, `tk-budget/tk_budget/play_groups.py`
- Test: `tk-budget/tests/test_store.py`, `tk-budget/tests/test_play_groups.py`

**Interfaces:**
- Produces in `Store`: table `unmatched(kid TEXT, host TEXT, exe TEXT, name TEXT, first_seen TEXT, last_seen TEXT, minutes REAL, PRIMARY KEY (kid, host, exe))` and table `unmatched_ignored(kid TEXT, exe TEXT, PRIMARY KEY (kid, exe))`;
  `record_unmatched(kid: str, host: str, items: list[tuple[str, str]], now: datetime) -> None` (insert or update name/last_seen; minutes += min(now - last_seen, 120 s) in minutes when the row existed);
  `unmatched(kid: str) -> list[dict]` (keys `host, exe, name, first_seen, last_seen, minutes`; ignored exes left out; newest `last_seen` first);
  `ignore_unmatched(kid: str, exe: str) -> None`; `expire_unmatched(now: datetime) -> None` (deletes rows with `last_seen` older than 14 days); `delete_kid` also removes the kid's rows.
- Produces in `play_groups.py`: `SHARED_RUNNERS = frozenset({"wine", "wine64", "wine-preloader", "wine64-preloader", "wineserver", "reaper", "java", "umu-run", "proton"})`; `mask_for(exe: str) -> str | None` = `".*/" + re.escape(basename)`, `None` for a shared runner or when the result fails `_valid_mask`; `group_matching(exe: str, groups: Iterable[PlayGroup]) -> PlayGroup | None` (first group with a mask that matches `exe` under timekpr's three forms).

- [ ] **Step 1: Write the failing tests**

```python
def test_record_and_minutes(store):        # reports at t, t+60, t+300 -> minutes == 1.0 + 2.0 (gap capped at 120 s)
def test_ignore_hides_on_every_host(store):# rows on pc1 and pc2, ignore exe -> unmatched() == []
def test_expire_after_14_days(store):
def test_delete_kid_drops_rows(store):
def test_mask_for():                       # "/home/k/Games/x/Game Bin.x86_64" -> ".*/Game\\ Bin\\.x86_64"; matches its own path
def test_mask_for_shared_runner():         # "/usr/bin/wine64-preloader" -> None
def test_mask_for_refuses_brackets():      # "/opt/g/[game]" -> None
def test_group_matching():                 # "/home/k/.local/share/Steam/ubuntu12_32/reaper" -> the Steam group; "/opt/x" -> None
```

- [ ] **Step 2: Run** `cd tk-budget && python -m pytest -q tests/test_store.py tests/test_play_groups.py` — Expected: FAIL.
- [ ] **Step 3: Implement** as specified.
- [ ] **Step 4: Run** the two files — Expected: PASS.
- [ ] **Step 5: Commit** `feat(budget): store programs played without play time`.

---

### Task 5: Service, state fields and binary sensor

**Files:**
- Modify: `tk-budget/tk_budget/service.py`, `tk-budget/tk_budget/discovery.py`
- Test: `tk-budget/tests/test_service.py` (or a new `tests/test_unmatched_service.py` in the same style)

**Interfaces:**
- Consumes: Task 1 topic/payload, Task 4 store methods.
- Service subscribes `timekpr/+/+/unmatched` (non-retained). For a known kid with feature `play_time` on: `record_unmatched` for non-empty lists; keep `self._unmatched_live[(host, kid)] = (now, names)`; an empty list removes the entry. `tick()` drops entries older than 120 s, calls `expire_unmatched`, and publishes when the sensor state changed.
- State JSON gains `"playing_unmatched": bool` and `"unmatched_programs": "<name> (<host>), ..."`.
- Discovery: binary sensor object `playing_unmatched`, name "Playing without play time", on `_parents_device(kid)`, `value_template="{{ 'ON' if value_json.playing_unmatched else 'OFF' }}"`, attributes template with `programs`; added to `_FEATURE_OBJECTS["play_time"]`.
- Produces for Task 6: `Service.switch_play_group(kid: str, slug: str) -> None` (sets the switch ON exactly as a HA command on `set_topic(kid, PLAY_GROUP_PREFIX + slug)` would).

- [ ] **Step 1: Write the failing tests**

```python
def test_report_recorded_and_sensor_on():     # report -> store row, state playing_unmatched True, programs "game (pc1)"
def test_empty_report_turns_sensor_off():
def test_sensor_falls_without_reports():      # clock +121 s, tick -> False
def test_ignored_while_play_time_off():       # advanced play_time off -> no row, field False
def test_unknown_kid_ignored():
def test_malformed_payload_logged():          # warning, no exception
def test_entity_only_with_play_time():        # discovery.kept("playing_unmatched", {"play_time": False}) is False
def test_switch_play_group():                 # switch_play_group("kid-a", "windows_games") -> state play_groups["windows_games"] True
```

- [ ] **Step 2: Run** the new tests — Expected: FAIL.
- [ ] **Step 3: Implement** in `service.py` and `discovery.py`.
- [ ] **Step 4: Run** `cd tk-budget && python -m pytest -q` — Expected: all PASS.
- [ ] **Step 5: Commit** `feat(budget): binary sensor for playing without play time`.

---

### Task 6: Settings API

**Files:**
- Modify: `tk-budget/tk_budget/settings_web.py`, `tk-budget/tk_budget/settings_doc.py`
- Test: `tk-budget/tests/test_settings_web.py`, `tk-budget/tests/test_settings_doc.py`

**Interfaces:**
- Consumes: Task 4 (`unmatched`, `ignore_unmatched`, `mask_for`, `group_matching`), Task 5 (`switch_play_group`).
- `GET /api/unmatched` → `{"rows": [{kid, host, exe, name, last_seen, minutes, mask, group}]}` for every kid with Play time on: `mask` = `mask_for(exe)` or `null`; `group` = name of `group_matching(exe, groups)` or `null`. Rows whose `mask` is already in some group are left out.
- `PUT /api/unmatched/ignore` body `{kid, exe}` → `ignore_unmatched`.
- `PUT /api/unmatched/add` body `{kid, exe, group}` (an existing group name, or a new valid name, which creates the group with `default: false`) → `sd.add_mask(doc, group, mask) -> dict` appends `mask_for(exe)` to the group's masks (no duplicate) and saves like `put_general`. Error 400 when `mask_for` gives `None` or the name is invalid.
- `PUT /api/unmatched/play` body `{kid, group}` → `switch_play_group(kid, slug of group)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_get_unmatched_rows():           # one row with mask ".*/game" and group None; one wine row with mask None, group "Wine"
def test_rows_hidden_once_masked():
def test_add_to_existing_group():        # mask appended once, also on a second call
def test_add_creates_group():            # new group "Heroic", default False
def test_add_rejects_runner():           # wine64-preloader -> 400
def test_ignore():
def test_play_switches_group():
```

- [ ] **Step 2: Run** the tests — Expected: FAIL.
- [ ] **Step 3: Implement** routes in `settings_web.py` and `add_mask` in `settings_doc.py`.
- [ ] **Step 4: Run** `cd tk-budget && python -m pytest -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(budget): settings API for programs played without play time`.

---

### Task 7: Settings page

**Files:**
- Modify: `tk-budget/tk_budget/web/settings.html`
- Test: `tk-budget/tests/test_settings_web.py` (static checks that the page carries the new texts and calls the routes)

**Interfaces:**
- Consumes: Task 6 routes.
- Tab General → Play groups, only while Play time is on: list "Played without play time" / "Gespielt ohne Spielzeit". Columns: name (exe path small below), PC, kid, last run (local time), minutes. Per row:
  - `group` set → text "Counted by <group> when switched on" and button "Switch on Play: <group> for <kid>" → `PUT /api/unmatched/play`;
  - else `mask` set → checkbox + group select (existing groups, "New group …" with a name field); a button "Add selected" sends one `PUT /api/unmatched/add` per checked row;
  - else → text "Runs through a shared runner; switch on the matching group".
  - Always: "Ignore" → `PUT /api/unmatched/ignore`.
  After each action the list and the groups reload.
- Masks in the group editor become chips with ×; a text field adds a mask. The stored format stays `;`-separated.
- All texts in en and de in the existing `t` tables.

- [ ] **Step 1: Write the failing static test** asserting the page contains `api/unmatched`, `"Played without play time"`, `"Gespielt ohne Spielzeit"` and the chip remove control.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** in `settings.html`.
- [ ] **Step 4: Run** `cd tk-budget && python -m pytest -q`, then check the page by hand in the add-on's dev run (`scripts/readme-screenshots.py` setup if available) — Expected: PASS, list renders with a fake row.
- [ ] **Step 5: Commit** `feat(budget): list of programs played without play time on the settings page`.

---

### Task 8: Docs and version 0.26.0

**Files:**
- Modify: `README.md` (section "Played without play time" after "Which games count as play"; masks × in the group editor), `CHANGELOG.md` (0.26.0, both parts: agents before 0.26.0 report nothing), the six version files, regenerated cards if `scripts/gen-cards.py` output changes (`tests/test_cards.py` tells).

- [ ] **Step 1:** Bump the version in all six files; run `cd tk-budget && python -m pytest -q tests/test_main.py` and `cd tk-agent && python -m pytest -q` — Expected: PASS.
- [ ] **Step 2:** Write README and CHANGELOG sections.
- [ ] **Step 3:** Run all three test suites — Expected: PASS.
- [ ] **Step 4: Commit** `docs: played without play time; 0.26.0`.
