# Day Unlock Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Per kid, an optional daily gate: until a parent unlocks the day (Telegram ✅ or HA button), the kid gets at most a few free PC minutes (default 5) and 0 play; the unlock request is sent automatically at the day's first login.

**Architecture:** The gate lives only in tk-budget: `_snapshot` caps the remaining total and play time it already publishes, so tk-agent is unchanged. Login detection uses the sessions reports; asking and answering reuse the request/Telegram flow with a new request kind `unlock`. Ready-made texts (`tk_budget.status`) learn the locked state so the template-free kid card shows it.

**Tech Stack:** Python 3 stdlib, pytest; HA MQTT discovery; existing `tk_protocol`.

**Spec:** `docs/superpowers/specs/2026-12-06-day-unlock-design.md`

## Global Constraints

- tk-agent is not changed; timekpr is touched only through the agent.
- Kid card stays template-free with `state` conditions only; `discovery.KID_CONTROLS` stays unchanged (the request select only gains an option).
- Usage statistics (`daily`, `usage`, `play_*` tables, `today_s`, `play_today_s`) and the parents' limit settings are never changed by the gate.
- Free minutes: number 0–120, step 5, default **5**. Gate switch default off.
- Texts in `dashboard_language` (`en`, `de`); `docs/cards/` regenerated with `python scripts/gen-cards.py`.
- Run tests with `cd tk-budget && python -m pytest -q`. Commit messages: no `Claude-Session` lines; end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- No real host, user or kid names in code or docs (`<kid-user>`, `<client-host>`, `kid-a`, `pc1`).

## Review Focus

1. **Past days are never gated.** `_settle` snapshots past days (redeem return, Sunday rollover); a gate there would return all redeemed reserve. Gate only when `today == clock.now().date()` (test in Task 2).
2. **Kid still logged in at midnight.** No new sessions report arrives; the new day must still lock and ask once. `tick()` asks for kids with live sessions (test in Task 3).
3. **Add-on restart with retained sessions.** Replayed reports must not send a second automatic request the same day (`unlock_asked_day`, test in Task 3).
4. **Switching the gate on while the kid is at the PC** must not lock today (test in Task 2).
5. **Answer after midnight** to yesterday's unlock request must not unlock the new day: the request expired at midnight, the existing expiry check answers "expired" (test in Task 3).

---

### Task 1: Locked-state texts

**Files:**
- Modify: `tk-budget/tk_budget/cards.py` (dict `T`, both languages)
- Modify: `tk-budget/tk_budget/status.py`
- Test: `tk-budget/tests/test_status.py`

**Interfaces:**
- Produces: `status.limited_by(limits, lang, locked: bool = False) -> str`; `status.status(limits, play_limited, play_s, lang, locked: bool = False) -> dict[str, str]`.
- Produces: new `T` keys: `"day_unlock"`: "Day unlock" / "Tagesfreigabe"; `"waiting_unlock"`: "waiting for day unlock" / "wartet auf Tagesfreigabe"; `"unlock_day"`: "Unlock day" / "Tag freischalten"; `"day_unlock_needed"`: "Day unlock needed" / "Tagesfreigabe nötig"; `"free_min"`: "Free minutes" / "Freie Minuten".

- [ ] **Step 1: Write the failing tests**

```python
def test_locked_texts():
    assert status.limited_by(lims(week=3000), "de", locked=True) == "Tagesfreigabe"
    s = status.status(lims(week=3000), play_limited=True, play_s=0, lang="de", locked=True)
    assert s == {"status": "wartet auf Tagesfreigabe", "status_bound": "begrenzt durch Tagesfreigabe",
                 "status_detail": "begrenzt durch Tagesfreigabe · Playtime 0 min"}
    assert status.status(lims(), True, 0, "en", locked=True)["status"] == "waiting for day unlock"
```

- [ ] **Step 2: Run** `cd tk-budget && python -m pytest -q tests/test_status.py` — Expected: FAIL (unexpected keyword `locked`).
- [ ] **Step 3: Implement** the `locked` parameter and the `T` keys. Locked: head `waiting_unlock`, bound `"{bound_by} {day_unlock}"`, play part `"{play} 0 min"`; `limited_by` returns `day_unlock`.
- [ ] **Step 4: Run** `python -m pytest -q` — Expected: all pass.
- [ ] **Step 5: Commit** `feat(budget): locked-day status texts`

---

### Task 2: Gate in the snapshot, settings and entities

**Files:**
- Modify: `tk-budget/tk_budget/discovery.py`, `tk-budget/tk_budget/service.py`
- Create: `tk-budget/tests/test_day_unlock.py`
- Modify: `tk-budget/tests/test_service.py` (entity count `36 + 12` → `39 + 12`)

**Interfaces:**
- Consumes: Task 1 `status.*(…, locked=)`.
- Produces (discovery): `DAY_UNLOCK_KEY = "day_unlock"` (switch, ON/OFF, state `value_json.day_unlock`), `FREE_MIN_KEY = "day_unlock_free_min"` (number 0–120 step 5, state `value_json.day_unlock_free_min`), `DEFAULT_FREE_MIN = 5`, binary_sensor `day_locked` (state `value_json.day_locked`).
- Produces (service settings): `UNLOCKED_DAY_KEY = "unlocked_day"` (ISO date the day was unlocked).
- Produces (service): `Snapshot.locked: bool`; `BudgetService._unlock_day(kid: str) -> None` sets `unlocked_day` to today, bumps rev, publishes (used by Task 3).
- Produces (state JSON): `"day_unlock": bool`, `"day_unlock_free_min": int`, `"day_locked": bool`; `limited_by` / `status*` passed `locked=s.locked`.

- [ ] **Step 1: Write the failing tests** in `tests/test_day_unlock.py` (reuse `env`, `report`, `remaining`, `state`, `set_play` from `test_service`; helper `gate(bus, on="ON", free=None)` publishing to `discovery.set_topic(KID, ...)`):

```python
def locked_env(env):  # gate switched on yesterday, so today is locked
    bus, store, clock, svc = env
    store.set_setting(KID, "day_unlock", "ON")
    svc.republish(KID)
    return env

def test_locked_day_gives_free_minutes_and_no_play(env):
    bus, store, clock, svc = locked_env(env)          # weekly 600, no play limit on
    report(bus, "pc1", 3 * 60)
    r = remaining(bus)
    assert (r.limited, r.total_s, r.play_limited, r.play_s) == (True, 2 * 60, True, 0)
    assert state(bus)["day_locked"] is True and state(bus)["limited_by"] == "Day unlock"

def test_free_minutes_shared_and_never_negative(env):
    bus, store, clock, svc = locked_env(env)
    report(bus, "pc1", 4 * 60); report(bus, "pc2", 4 * 60)
    assert remaining(bus).total_s == 0
    assert state(bus)["today_s"] == 8 * 60            # statistics unchanged

def test_unlocked_day_runs_as_before(env):
    bus, store, clock, svc = locked_env(env)
    svc._unlock_day(KID)
    assert remaining(bus).total_s == 600 * 60 and remaining(bus).play_limited is False

def test_free_minutes_setting(env):
    bus, store, clock, svc = locked_env(env)
    bus.publish(discovery.set_topic(KID, "day_unlock_free_min"), "15")
    assert remaining(bus).total_s == 15 * 60
    bus.publish(discovery.set_topic(KID, "day_unlock_free_min"), "500")
    assert state(bus)["day_unlock_free_min"] == 120

def test_switching_on_mid_day_does_not_lock_today(env):
    bus, store, clock, svc = env
    bus.publish(discovery.set_topic(KID, "day_unlock"), "ON")
    assert state(bus)["day_locked"] is False
    clock.set(MONDAY + timedelta(days=1)); svc.tick()
    assert state(bus)["day_locked"] is True

def test_past_days_are_not_gated(env):
    bus, store, clock, svc = locked_env(env)
    assert svc._snapshot(KID, MONDAY.date() - timedelta(days=1)).locked is False

def test_grants_wait_for_unlock(env):
    bus, store, clock, svc = locked_env(env)
    svc.grant_learning(KID, 30)
    assert remaining(bus).total_s == 5 * 60
```

- [ ] **Step 2: Run** `python -m pytest -q tests/test_day_unlock.py` — Expected: FAIL.
- [ ] **Step 3: Implement.** Discovery: the switch, number and binary_sensor in `entities()` next to the daily limit. Service `_on_set`: `day_unlock` ON/OFF (on ON also set `unlocked_day` = today), `day_unlock_free_min` clamped to 0–120. `_snapshot`: after `effective([...])` and after the play cap, if `today == self._clock.now().date()` and gate ON and `unlocked_day != day`: `limited, eff = True, min(eff, free) if limited else free` with `free = max(0, free_min * 60 - today_s)`; `play_limited, play_rem = True, 0`; set `Snapshot.locked`. State JSON gets the three keys and `locked=` for the texts.
- [ ] **Step 4: Run** `python -m pytest -q` — Expected: all pass (entity count updated).
- [ ] **Step 5: Commit** `feat(budget): day unlock gate caps total and play until the day is unlocked`

---

### Task 3: Unlock request — automatic at login, kid, Telegram, parents' button

**Files:**
- Modify: `tk-budget/tk_budget/discovery.py`, `tk-budget/tk_budget/bonus.py` (`TEXTS`), `tk-budget/tk_budget/service.py`, `tk-budget/tk_budget/store.py`
- Test: `tk-budget/tests/test_day_unlock.py`

**Interfaces:**
- Consumes: Task 2 `_unlock_day`, `Snapshot.locked`, `DAY_UNLOCK_KEY`.
- Produces: request kind `"unlock"`: `REQUEST_KIND_LABELS` "Unlock the day" / "Tag freischalten"; `request_kind("unlock") == "unlock"`.
- Produces: `Store.open_request(kid, kind: str | None = None) -> dict | None`.
- Produces: button `unlock_day` ("Unlock day", command topic `set_topic(kid, "unlock_day")`, payload_press `"PRESS"`); setting `unlock_asked_day` (ISO date).
- Produces `bonus.TEXTS` keys (en / de):
  `ask_unlock_login`: "{kid} logged in on {host} – unlock the day?" / "{kid} hat sich an {host} angemeldet – Tag freischalten?";
  `ask_unlock`: "{kid} would like to unlock the day" / "{kid} möchte den Tag freischalten";
  `msg_unlocked`: "✅ day unlocked by {by}" / "✅ Tag freigeschaltet von {by}";
  `unlocked`: "day unlocked by {by}" / "Tag freigeschaltet von {by}";
  `pending_unlock`: "waiting: unlock the day" / "wartet: Tag freischalten";
  `refused_locked`: "refused: unlock the day first" / "nicht gesendet: erst den Tag freischalten";
  `refused_unlocked`: "refused: the day is already unlocked" / "nicht gesendet: der Tag ist schon freigeschaltet";
  `ans_unlocked`: "✅ unlocked" / "✅ freigeschaltet".
- Decisions: the automatic request stores the host in `reason`; `_ask_text` for kind `unlock` uses `ask_unlock_login` (reason = host) or `ask_unlock` (reason empty). Unlock requests have `minutes` 0 and expire at the next midnight. Telegram buttons for `unlock`: `[("✅", callback_data(id, 0)), ("❌", callback_data(id, None))]`; for kind `unlock` only minutes `0` is valid. Parents' button settles an open unlock request as approved by `"Home Assistant"`.

- [ ] **Step 1: Write the failing tests** (`presence(bus, host)` from `test_service`; fixture `penv_parents` in `test_day_unlock.py`: like `env` but `BudgetService(..., parents=[{"name": "Parent A", "telegram_id": 1}])`, setting `day_unlock` ON stored before `start()` so today is locked; helper `drain(svc)` empties `svc.outbox` into a list):

```python
def test_first_login_asks_once(penv_parents):
    bus, store, clock, svc = penv_parents             # gate on, today locked
    presence(bus, "pc1"); presence(bus, "pc2"); presence(bus, "pc1", count=0); presence(bus, "pc1")
    sends = [i for i in drain(svc) if i["op"] == "send"]
    assert len(sends) == 1 and "pc1" in sends[0]["text"]
    assert [b[0] for b in sends[0]["buttons"]] == ["✅", "❌"]

def test_restart_does_not_ask_again(penv_parents, tmp_path): ...
    # new BudgetService on the same store; replayed presence -> no "send"

def test_still_logged_in_at_midnight_asks_on_tick(penv_parents):
    # presence pc1, approve; next day clock.set(...); svc.tick() -> one new "send", day_locked True

def test_approve_unlocks_and_reject_keeps_locked(penv_parents):
    # on_callback(1, "/tkb <id> 0") -> day_locked False, request sensor "day unlocked by Parent A";
    # on a new day: on_callback(1, "/tkb <id> no") -> still locked; "/tkb <id> 15" -> "invalid"

def test_answer_after_midnight_does_not_unlock_new_day(penv_parents):
    # ask today, clock to next day 00:00:30, on_callback(..., 0) -> "expired", day_locked True

def test_kid_can_ask_again_after_reject(penv_parents):
    # set request_kind "Tag freischalten"/"Unlock the day", press request_send -> one "send" with ask_unlock text

def test_other_kinds_refused_while_locked(penv_parents):
    # request_kind learn + send -> request sensor "refused: unlock the day first", no "send"

def test_unlock_request_alongside_open_top_up(penv_parents):
    # open credit request, then login -> unlock request sent; withdraw withdraws the unlock one

def test_parents_button_unlocks_and_settles(penv_parents):
    # login (request open), publish set_topic(KID, "unlock_day") "PRESS" -> day_locked False,
    # outbox has an "edit" with "Home Assistant"; no "send" after a later login

def test_kid_send_refused_when_already_unlocked(penv_parents): ...
```

Fill the elided bodies with the steps named in their comments; assertions on `state(bus)["day_locked"]`, `state(bus)["request"]` and outbox items.

- [ ] **Step 2: Run** `python -m pytest -q tests/test_day_unlock.py` — Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
  - `_on_sessions` (after storing the report) and `tick()` (for each kid with a live session on an online host): `_ask_unlock(kid: str, host: str) -> None` — only if `Snapshot.locked`, parents configured, `unlock_asked_day != today`; set `unlock_asked_day`; if no open unlock request: add request kind `unlock`, minutes 0, reason host, expires midnight, `_queue_send`.
  - `_send_request`: kind `unlock` → refuse `refused_unlocked` if not locked; return if an open unlock request exists; skip minutes/reason checks. Other kinds while locked → `refused_locked`. Other kinds keep the existing "any open request" check.
  - `_queue_send` / `_ask_text` / `_request_text` / `on_callback` for kind `unlock` as decided above; on ✅: `_unlock_day`, state `approved`, `granted_min` 0, edit with `msg_unlocked`, answer `ans_unlocked`.
  - withdraw: `open_request(kid, "unlock") or open_request(kid)`.
  - `_on_set` key `unlock_day`: `_unlock_day`; settle an open unlock request as approved by "Home Assistant".
- [ ] **Step 4: Run** `python -m pytest -q` — Expected: all pass.
- [ ] **Step 5: Commit** `feat(budget): unlock request at first login, kid asks again, Telegram and parents' button`

---

### Task 4: Cards, docs, version

**Files:**
- Modify: `tk-budget/tk_budget/cards.py` (`_builtin` settings, `_mushroom` grid), `README.md`, `tk-budget/config.yaml` (version `0.16.0`), `tk-budget/tests/test_main.py`, `tk-budget/tests/test_cards.py`
- Regenerate: `docs/cards/*.yaml`

**Interfaces:**
- Consumes: entities `switch.day_unlock`, `number.day_unlock_free_min`, `button.unlock_day`, `binary_sensor.day_locked` (ids via `e(...)`), `T` keys from Task 1.

- [ ] **Step 1: Write the failing test**

```python
@pytest.mark.parametrize("style", cards.PARENT_STYLES)
def test_parent_cards_have_day_unlock_controls(style):
    ids, c = build(style, "de", True)
    text = json.dumps(c)
    for obj in ("day_unlock", "day_unlock_free_min", "unlock_day"):
        assert ids[obj] in text
```

- [ ] **Step 2: Run** `python -m pytest -q tests/test_cards.py` — Expected: FAIL.
- [ ] **Step 3: Implement.** Built-in settings: row switch `day_unlock` (`day_unlock_needed`), conditional row number (`free_min`) while on, button row `unlock_day` (`unlock_day`, icon `mdi:lock-open-variant`) while `day_locked` is on. Mushroom grid: `_switch`, `_number`, entity card button with the same visibility. Kid card unchanged (its status tile already shows the texts). Then `python scripts/gen-cards.py`.
- [ ] **Step 4: Docs and version.** README: new subsection "Day unlock" under "Playtime reserve, computer time and requests" (behaviour list from the spec, 5 free minutes default) and "Upgrade to add-on 0.16.0"; `config.yaml` and `test_main.py` to `0.16.0`.
- [ ] **Step 5: Run** `python -m pytest -q` — Expected: all pass.
- [ ] **Step 6: Commit** `feat(budget): day unlock on the parents' cards, docs; 0.16.0`
