# ha-timekprnext

Home Assistant control of Timekpr-nExT parental controls on Linux clients (Ubuntu, Debian, Fedora, Arch and derivatives), with one shared time budget per kid across all PCs. Two parts: `tk-agent` (per client) and `tk-budget` (HA add-on), sharing `tk_protocol`.

## Where things are

- User documentation: `README.md` (quick install, setup in detail, features in detail); upgrade notes: `CHANGELOG.md`.
- Designs and plans, all implemented: `docs/superpowers/specs/` and `docs/superpowers/plans/` (first design: `2026-11-16-timekpr-ha-design.md`). timekpr findings: `spike/RESULTS.md`.
- Background notes (private repo): `betterbitsbites/ha-timekprnext--notes` (`TIMEKPR-NOTES.md`, `CURRENT-SETUP.md`).
- Generated files, never edit by hand: `docs/cards/` (`scripts/gen-cards.py`), `docs/images/*.svg` (`scripts/gen-readme-images.py`), `docs/images/screenshots/` (`scripts/readme-screenshots.py`), `tk-budget/vendor/tk_protocol` (`scripts/sync-protocol.sh`).
- Agent packaging: `tk-agent/packaging/install.sh` (any distribution) and `PKGBUILD` (Arch).
- Not built yet, described in the first design: play-lock actions (pfSense/Pi-hole) and statistics views.
- Ideas for later, not designed yet: `docs/ideas.md`.

## How to work here

- The human partner writes German; answer in German. Code, comments, docs and commit messages are English.
- Use the superpowers skills for new features (brainstorming → spec → plan → execution). TDD, small commits. Run tests per package (`protocol`, `tk-budget`, `tk-agent`).
- Add-on and agent share one version, which is also the release tag (since 0.22.6). Every release bumps it everywhere: `tk-budget/config.yaml`, `tk-budget/tk_budget/__init__.py`, the version test in `tk-budget/tests/test_main.py`, `tk-agent/pyproject.toml`, `tk-agent/tk_agent/__init__.py` and `PKGBUILD`; tests check they agree. Each release gets a `CHANGELOG.md` entry.
- "merge" from the human partner means: fast-forward `main` to the work branch (`git push origin HEAD:main` after checking `origin/main` is an ancestor). Never force-push. Releases are tagged with the add-on version (`v0.18.1`, ...).

## Rules

- Commit messages must not contain `Claude-Session` lines or links to Claude sessions.
- Touch timekpr only through the `timekpra` CLI. Two exceptions, both in `setup-kid-pc.sh` because no `timekpra` option exists for them: it sets `TIMEKPR_PLAYTIME_ENABLED = True` and `TIMEKPR_FINAL_NOTIFICATION_TIME = 600` in `/etc/timekpr/timekpr.conf`. `tk-agent` uses stdlib + paho-mqtt (the distribution's package, 1.5+ or 2.x) only, Python 3.10+.
- Never put real hostnames, usernames, MQTT credentials or kid names in the repo; use placeholders (`<kid-user>`, `<client-host>`, `kid-a`, `pc1`).
- When giving Home Assistant card YAML, always give the whole card element, never partial snippets.
