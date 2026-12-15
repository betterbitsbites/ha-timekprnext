# Settings page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** An ingress page "Screen time settings": a tab General and a tab per kid. The settings live in the add-on's database and apply within seconds.

**Architecture:**
- A JSON document in the old options format, stored in the table `config`.
- `settings_doc.py` converts between the document and the page's view (general / per kid) and checks it with the existing parsers.
- `settings_web.py` serves the page and the API on the ingress port.
- `main.py` builds its options from the document, migrates once, and re-executes itself after a save.

**Tech Stack:** Python 3 stdlib (`http.server`, `sqlite3`, `urllib`), plain HTML/JS.

**Spec:** `docs/superpowers/specs/2026-12-15-settings-page-design.md`

## Global Constraints

- **No new dependencies.** Ingress port 8097; peers 172.30.32.2 and 127.0.0.1 only.
- **Technical options left on the HA page:** `db_path`, `link_port`, `broker_host`, `broker_port`, `broker_user`, `broker_password`.
- **Document keys** (the old option names): `dashboard_kids`, `dashboard_style`, `dashboard_language`, `dashboard_title`, `kid_dashboard`, `parents`, `telegram_config_entry_id`, `familylink`, `game_lock`, `pihole_url`, `pihole_password`, `pihole_verify_tls`, `play_groups`, `link_base_url`, `experimental`.
- **Version** 0.23.0.

## Review Focus

- **First start after the update with the user's real options:** nothing may be lost, and Pi-hole entries keep their password.
- **Pi-hole password:** never sent to the browser; an empty field keeps the stored one.
- **A save with an invalid game lock entry:** refused with the message, and the stored document is unchanged.
- **Remove kid while a PC still reports them:** they come back cleanly, with no half state.
- **Requests from anywhere but the ingress proxy:** refused with 403.

---

### Task 1: Document, migration, store

**Files:**
- Create: `tk-budget/tk_budget/settings_doc.py`
- Create: `tk-budget/tests/test_settings_doc.py`
- Modify: `tk-budget/tk_budget/store.py` (table `config`, `get_config() -> dict | None`, `set_config(doc)`, `delete_kid(kid)`)
- Modify: `tk-budget/tk_budget/main.py`

**Produces:**
- `DOC_KEYS`
- `migrate(raw_options: dict) -> dict`
- `view(doc, kids, hosts) -> dict`: `{general, kids: {kid: {familylink, game_lock}}}`, without the password
- `apply_general(doc, general) -> doc`: raises `SettingsError(field, msg)`
- `apply_kid(doc, kid, data) -> doc`: raises `SettingsError`
- `remove_kid(doc, kid) -> doc`
- `main.options_from_doc(doc) -> dict` (the parsed keys `load_options` gave before)

**Tests:**
- [ ] `migrate` keeps every key and fills in defaults, including the play groups.
- [ ] The view groups `familylink` and `game_lock` by kid and hides the password.
- [ ] `apply_kid` replaces only that kid's entries.
- [ ] An invalid game lock raises `SettingsError` with the entry index.
- [ ] An empty Pi-hole password keeps the stored one.
- [ ] `remove_kid` drops the kid's entries and drops them from `dashboard_kids`.
- [ ] Store round trip; `delete_kid` empties every table for the kid only.

### Task 2: Service `remove_kid`

**Files:** `tk-budget/tk_budget/service.py`, `tk-budget/tests/test_settings_web.py` (or test_service)

**Produces:** `BudgetService.remove_kid(kid)`, which:
- clears the retained discovery for every entity set of the kid;
- clears the kid's retained remaining, settings and state;
- runs `store.delete_kid`;
- drops the kid from memory.

**Tests:**
- [ ] After `remove_kid`, every retained topic for the kid is empty, and `store.kids()` no longer lists them.

### Task 3: Web server and page

**Files:**
- Create: `tk-budget/tk_budget/settings_web.py`
- Create: `tk-budget/tk_budget/web/settings.html`
- Create: `tk-budget/tests/test_settings_web.py`

**API:**
- `GET /` serves the page.
- `GET /api/config` returns the view and the language.
- `PUT /api/general` and `PUT /api/kid/<kid>` answer 200 `{"ok": true}`, or 400 `{"field", "error"}`.
- `DELETE /api/kid/<kid>`.
- `GET /api/pihole` returns `{clients: [...], groups: [...]}`, or `{error}`.
- `GET /api/sensors` returns the sensor entity ids.

After a successful change it calls `on_change()`.

**Tests (real HTTP on 127.0.0.1):**
- [ ] Each route.
- [ ] A foreign peer gets 403. Testable through an injectable `allowed` set.
- [ ] An invalid save changes nothing.
- [ ] The page contains the tab markup and the API paths.

### Task 4: Wire into main and config

**Files:**
- Modify: `main.py` (migration, trimming the options via Supervisor, start the web server, `restart()` = `bus.stop()` + `os.execv`)
- Modify: `tk-budget/config.yaml` (ingress, `ingress_port` 8097, `panel_icon`, `panel_title`, `hassio_api: true`; options trimmed; old keys optional in the schema)
- Modify: `tk-budget/translations/*.yaml`
- Modify: `tk-budget/tests/test_main.py`

**Tests:**
- [ ] Migration from a full old `options.json` sends the trimmed options to the Supervisor (fake fetch).
- [ ] A second start does not migrate again.
- [ ] `options_from_doc` equals what `load_options` gave for the same input.

### Task 5: Docs and version

- [ ] README: a section "Settings page" replacing the option tables, and the quick install.
- [ ] CHANGELOG 0.23.0.
- [ ] Bump the version everywhere.
- [ ] Run the suites, commit, push.
