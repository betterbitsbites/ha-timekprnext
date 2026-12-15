# Settings page with a tab per kid (design)

Approved 2026-12-15:
- "bau die einstellungsseite mit karteikarte pro kind, generelle settings bleiben aber übergeordnet und müssen nicht pro kind gesetzt werden";
- variant B (settings in the add-on's database) "wenn B keine wesentlichen Nachteile hat";
- the layout: "ja, passt so, bau es".

## Intent

The add-on's configuration page in Home Assistant has grown long and confusing for newcomers. Per-kid things (Family Link, game lock) sit in flat lists with a `kid` field. A page of the add-on's own, in HA's sidebar, groups them:
- a tab **General** for everything that applies to all kids;
- one tab per kid.

## Approaches considered

- **A. The page edits the existing add-on options** through the Supervisor API; the add-on restarts on every save. Dropped: every save would mean a Supervisor restart, and the long options would stay the source.
- **B. Settings in the add-on's database (chosen).** The HA configuration page keeps only what the add-on needs to start (broker, database path, link port).
  - The settings are in `/data` like before, so backups are unchanged.
  - Cost: they are only editable on the new page, and the old options are taken over once.

## Decisions

### Kids

Kids still come only from the PCs (timekpr users). A kid's tab has **Remove kid**, after a confirmation:
- deletes all the kid's data in the database;
- removes the kid's entities from HA (empty retained discovery messages) and its per-kid settings.

A PC that reports the kid again brings them back. This is for test users and PCs that are gone.

### Page

- **Where:** HA ingress, sidebar entry **"Screen time settings"** (`panel_admin`: administrators only).
- **Ingress port:** 8097, because 8099 is the link server.
- **Who may connect:** only the Supervisor's ingress proxy (172.30.32.2), plus 127.0.0.1 for tests.
- **Language:** the dashboard language (en/de).
- **Tech:** stdlib `http.server`, one HTML file with plain JavaScript, a small JSON API. No new dependencies.

### Tab General

| Section | Fields | From the old option |
|---|---|---|
| Dashboard | style, language, title, kid dashboards | `dashboard_style`, `dashboard_language`, `dashboard_title`, `kid_dashboard` |
| Telegram | parents (name, Telegram id), bot config entry | `parents`, `telegram_config_entry_id` |
| Pi-hole | URL, app password (write-only: kept when left empty), verify TLS | `pihole_url`, `pihole_password`, `pihole_verify_tls` |
| Play groups | name, masks, default | `play_groups` |
| Links | base URL | `link_base_url` |
| Experimental | every switch | `experimental` |

### Tab per kid

| Section | Fields | From the old option |
|---|---|---|
| Overview | the PCs the kid was seen on | — |
| Family Link | sensor entity (list of HA sensors to pick from) | `familylink` |
| Game lock | entries in order: type (entity / action / Pi-hole), its fields, when, "on when locked"; Pi-hole clients and groups as a choice read from the configured Pi-hole | `game_lock` |
| Remove kid | button with confirmation | — |

`dashboard_kids` ("start on dashboard") is taken over but not shown. The switch "On dashboard" in HA stays the way to put a kid on the dashboard.

### Saving

- The page saves one tab at a time ("Save").
- **Checks:** the same as for the options (game lock entries, parents, play groups). An error is shown next to the field, and nothing is saved.
- **After a good save** the add-on reloads itself: it re-executes its process (`os.execv`) after closing MQTT. HA's add-on stays running, the change applies within a few seconds, and the page reloads its data.
- **Cost:** what only lives in memory starts afresh, e.g. the last screenshot status and the message status.

### Storage and migration

- **Database table `config`:** one JSON document in the format of the old options, including the `kid` fields, so the existing parsers stay.
- **First start of the new version:** the document comes from the old options in `/data/options.json`, or the defaults for a new install.
- **Then the add-on asks the Supervisor to trim its options** to the technical ones (`POST /addons/self/options`; open to every add-on, no `hassio_api` needed). They then disappear from the configuration page.
- **If trimming fails,** the document still wins; the add-on logs it and tries again on the next start.
- **Old keys stay in the schema as optional,** so the Supervisor still hands them over for the migration; a later release removes them.

### HA configuration page afterwards

- **Kept:** `db_path`, `link_port`, `broker_*`.
- **The description** points to the page "Screen time settings".

## Non-goals

- Editing limits on the page: they stay entities on the dashboard.
- Adding kids by hand.
- An undo for "Remove kid".
- A settings history.

## Left to the builder

- The exact look (plain, HA-like colours, readable on a phone).
- The order within sections.
- Error texts.

## Notes from building it

- The Supervisor drops options that are no longer in `config.yaml`'s schema when it writes `/data/options.json`, so on the first start of 0.23.0 the old settings are read from `GET /addons/self/info` (the stored options, unchecked; open to every add-on). If the Supervisor cannot be reached then, nothing is stored and the next start tries again; the add-on runs with the defaults meanwhile. The old keys are therefore not kept in the schema.
- A save restarts the add-on's process in place (`os.execv`, the container keeps running) about a second after the answer, so every part reads the new settings; the page reloads its data after a few seconds.
