# Pi-hole game lock follows the login Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pi-hole entries block the PC a locked kid is logged in at plus the kid's personal devices, decided centrally per (client, group).

**Architecture:** A new module `tk_budget/pihole_lock.py` holds the entry type, a pure `wanted()` function and a `PiholeReconciler` thread. The service reports lock changes (existing listener) and who is at which PC (new listener over its `_at_pc` set). Entity/action entries keep the `GameLockWorker`.

**Tech Stack:** Python 3.12 stdlib, pytest; plain JS page.

**Spec:** `docs/superpowers/specs/2026-12-16-pihole-follows-login-design.md`

## Global Constraints

- Settings keys: `pc_clients` (general, `{host: [client, ...]}`); Pi-hole entry keys `pihole_group`, `pihole_pc` (bool), `pihole_clients` (list); old `pihole_client` (string) = personal device, `pihole_pc` false.
- Logged in = (host, kid) in the service's live `_at_pc` set, host not offline.
- Apply only differences; first computation applies everything; retry 30 s; log text `Pi-hole <client> in/out of group <group> (<reason>)`.
- Placeholders only in tests and docs (`kid-a`, `pc1`, `<kid-pc>`).

## Review Focus

- A host in `pc_clients` that no kid has any more: ignored, no crash.
- The same client in `pc_clients` of a PC and as a personal device: in the group if either reason holds.
- Pi-hole URL empty but Pi-hole entries present: logged once, entity/action entries still work.
- Add-on restart: retained sessions do not count as logged in until a live report (stays as `_at_pc` does).
- Presence changes for a kid without Pi-hole entries: no Pi-hole calls.

---

### Task 1: `pihole_lock.py` (entry, wanted state, reconciler)

**Files:** Create `tk-budget/tk_budget/pihole_lock.py`; modify `tk-budget/tk_budget/game_lock.py` (`target_from_option` returns a `PiholeEntry` for Pi-hole items); test `tk-budget/tests/test_pihole_lock.py`.

**Interfaces (produces):**
- `@dataclass(frozen=True) PiholeEntry(group: str, pc: bool = False, clients: tuple[str, ...] = ())` with `label() -> str`.
- `target_from_option(item) -> tuple[str, Target | PiholeEntry]`.
- `wanted(entries: Mapping[str, Sequence[PiholeEntry]], pc_clients: Mapping[str, Sequence[str]], locked: Mapping[str, bool], at_pc: Collection[tuple[str, str]]) -> dict[tuple[str, str], str | None]`: (client, group) -> reason text when in the group, None when out. Keys: every client/group pair the entries can reach.
- `PiholeReconciler(pihole, entries, pc_clients, retry_s=30)` with `set_locked(kid, locked)`, `set_presence(at_pc)`, `apply_once() -> bool | None`, `start()`.

- [ ] Tests: the spec's "Tests that must exist" (sibling PC, sibling at kid's PC, two kids one PC, personal devices, old `pihole_client`, differences only / retry / newer replaces pending), plus `target_from_option` for the new keys and its errors (`give pihole_pc or a client`).
- [ ] Implement; tests green; commit.

### Task 2: service presence listener

**Files:** modify `tk-budget/tk_budget/service.py`; test `tk-budget/tests/test_pihole_lock.py`.

**Produces:** `BudgetService.set_presence_listener(fn: Callable[[frozenset[tuple[str, str]]], None])`, called with the current set at registration and whenever the set of (host, kid) at a PC (offline hosts excluded) changes.

- [ ] Test: live session report adds (pc1, kid-a), a locked-screen report removes it, an offline status removes it; no call when unchanged.
- [ ] Implement; commit.

### Task 3: options and start

**Files:** modify `tk-budget/tk_budget/main.py`; test `tk-budget/tests/test_main.py`, `tk-budget/tests/test_game_lock.py`.

- [ ] `options_from_doc` gives `game_lock` (entity/action targets only), `pihole_lock` (`{kid: [PiholeEntry]}`) and `pc_clients` (`{host: [client]}`).
- [ ] `start_game_lock` starts the `GameLockWorker` for entity/action entries (needs the token) and a `PiholeReconciler` for Pi-hole entries (needs `pihole_url`); the service's game-lock listener feeds both; the presence listener feeds the reconciler.
- [ ] Tests; commit.

### Task 4: settings document and page

**Files:** modify `tk-budget/tk_budget/settings_doc.py`, `tk-budget/tk_budget/settings_web.py` (view gets all known hosts), `tk-budget/tk_budget/web/settings.html`; tests `tk-budget/tests/test_settings_doc.py`, `tk-budget/tests/test_settings_web.py`.

- [ ] `pc_clients` in `GENERAL_KEYS`, validated as the spec says; `view()` general includes `pc_hosts` (sorted union of all kids' hosts); entry keys `pihole_pc`, `pihole_clients`; old `pihole_client` shown as `pihole_clients: [it]`, `pihole_pc: false`.
- [ ] Page: General section "PCs in Pi-hole"; Pi-hole entry with group, checkbox, client list; hint for kid PCs without clients; no `when`.
- [ ] Tests, browser screenshot check; commit.

### Task 5: docs and version

- [ ] README Game lock section and `docs/game-lock-pihole.md`; CHANGELOG 0.24.0 (with the relock button); version 0.24.0 everywhere; all suites; commit, push.
