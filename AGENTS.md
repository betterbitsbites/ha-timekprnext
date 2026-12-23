# ha-timekprnext

Home Assistant control of Timekpr-nExT parental controls on Linux clients (Ubuntu, Debian, Fedora, Arch and derivatives), with one shared time budget per kid across all PCs. Two parts: `tk-agent` (per client) and `tk-budget` (HA add-on), sharing `tk_protocol`.

## Where things are

- User documentation: `README.md` (quick install, setup in detail, features in detail); upgrade notes: `CHANGELOG.md`.
- Designs and plans, all implemented: `docs/superpowers/specs/` and `docs/superpowers/plans/` (first design: `2026-11-16-timekpr-ha-design.md`). timekpr findings: `spike/RESULTS.md`.
- Background notes (private repo): `betterbitsbites/ha-timekprnext--notes` (`TIMEKPR-NOTES.md`, `CURRENT-SETUP.md`).
- Generated files, never edit by hand: `docs/cards/` (`scripts/gen-cards.py`), `docs/images/*.svg` (`scripts/gen-readme-images.py`), `docs/images/screenshots/` (`scripts/readme-screenshots.py`), `tk-budget/vendor/tk_protocol` (`scripts/sync-protocol.sh`).
- Agent packaging: `tk-agent/packaging/install.sh` (any distribution) and `PKGBUILD` (Arch).
- Not built yet, described in the first design: statistics views.
- Ideas for later, not designed yet: `docs/ideas.md`.
- Quality gate and generator for tool-specific agent files: `harness/` (`gate.py` with the checks in `gate.json`, `sync.py`).

## How to work here

- The human partner writes German; answer in German, because that is the language they think and decide in. Code, comments, docs and commit messages are English, because the repository is public.
- New features go through four steps: brainstorming → spec (`docs/superpowers/specs/`) → plan (`docs/superpowers/plans/`) → execution, because a wrong idea is cheaper to correct in a document than in code. If your tool has the superpowers skills, use them for this.
- TDD, small commits, because each step then stays verifiable and easy to revert. Run tests per package (`protocol`, `tk-budget`, `tk-agent`), because each package has its own test configuration.
- Run `python3 harness/gate.py` before you report work as done, because a change only counts as finished when the checks pass. It runs the checks listed in `harness/gate.json`. If `harness/FAILED` exists, stop and report it, because three attempts in a row have failed and a human has to look.
- Edit rules in `AGENTS.md` and skills in `.agents/skills/`, then run `python3 harness/sync.py`, because `CLAUDE.md`, `.claude/skills/` and the Stop hooks in `.claude/settings.json` and `.codex/hooks.json` are generated and manual edits there get lost.
- Add-on and agent share one version, which is also the release tag (since 0.22.6), because both talk the same protocol and a mismatch must be visible. Every release bumps it everywhere: `tk-budget/config.yaml`, `tk-budget/tk_budget/__init__.py`, the version test in `tk-budget/tests/test_main.py`, `tk-agent/pyproject.toml`, `tk-agent/tk_agent/__init__.py` and `PKGBUILD`; tests check they agree. Each release gets a `CHANGELOG.md` entry, because users read there what an upgrade changes.
- "merge" from the human partner means: fast-forward `main` to the work branch (`git push origin HEAD:main` after checking `origin/main` is an ancestor), because the history stays linear that way. Never force-push, because it can destroy commits that others already have. Releases are tagged with the add-on version (`v0.18.1`, ...).

## Rules

- Commit messages must not contain links to AI sessions (e.g. `Claude-Session` lines), because they point to private conversations and help no reader.
- Touch timekpr only through the `timekpra` CLI, because its files and internals can change with any timekpr version. Two exceptions, both in `setup-kid-pc.sh` because no `timekpra` option exists for them: it sets `TIMEKPR_PLAYTIME_ENABLED = True` and `TIMEKPR_FINAL_NOTIFICATION_TIME = 600` in `/etc/timekpr/timekpr.conf`.
- `tk-agent` uses stdlib + paho-mqtt (the distribution's package, 1.5+ or 2.x) only, Python 3.10+, because it must install on every supported distribution without pip.
- Never put real hostnames, usernames, MQTT credentials or kid names in the repo; use placeholders (`<kid-user>`, `<client-host>`, `kid-a`, `pc1`), because the repository is public and the data is about children.
- When giving Home Assistant card YAML, always give the whole card element, never partial snippets, because the user replaces the card as a whole and merging snippets by hand causes errors.
