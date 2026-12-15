# Package management Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Parents can let a kid install, remove and update packages with the CachyOS Package Installer, for a duration or without an end, from the parents' dashboard.

**Architecture:**
- `setup-kid-pc.sh --packages` installs, once: a polkit rule for group `tk-pkg` and a pacman protection hook.
- The agent switches the kid's membership in `tk-pkg` from `Settings.packages`/`packages_until`.
- The add-on owns the switch, the duration and the status.

**Tech Stack:** Python 3.10+ stdlib (`grp`, `subprocess`), bash, polkit JS rules, pacman hooks, MQTT discovery.

**Spec:** `docs/superpowers/specs/2026-12-15-package-manager-design.md`

## Global Constraints

- **tk-agent:** stdlib + paho-mqtt only, Python 3.10+. Group name `tk-pkg`.
- **Paths:**
  - rule `/etc/polkit-1/rules.d/40-tk-pkg.rules`;
  - hook `/etc/pacman.d/hooks/00-tk-protect.hook`.
- **Allowed actions, exactly:**
  - `org.cachyos.cachyos-pi.install`
  - `org.cachyos.cachyos-pi.remove`
  - `org.cachyos.cachyos-pi.upgrade`
  - `org.cachyos.cachyos-pi.mark-dependencies`
- **Protected packages:** `timekpr-next tk-agent python-paho-mqtt polkit sudo`.
- **Option** `experimental.package_manager`, off by default. Version 0.22.17.

## Review Focus

- **The agent restarts without a broker:** the kid must not keep the right. Want = off until settings arrive.
- **The add-on clock and the PC clock differ in timezone:** `packages_until` is epoch seconds, so both sides compare absolute time.
- **`gpasswd` fails or is missing:** log once and report the real state, no crash.
- **A kid name or group not set up:** the state is `missing`, and no `gpasswd` is run.
- **The duration changes while the switch is on:** it restarts from now. While off: stored only.

---

### Task 1: Protocol fields

**Files:**
- Modify: `protocol/tk_protocol/payloads.py`
- Modify: `protocol/tests/test_payloads.py`
- Then run `sh scripts/sync-protocol.sh`.

**Produces:**
- `Settings.packages: bool = False`
- `Settings.packages_until: int = 0` (non-negative)
- `Sessions.packages: str = ""`

- [ ] Test: round trip; old JSON without the fields gives the defaults; negative `packages_until` raises `ValueError`.
- [ ] Implement, sync, run `PYTHONPATH=protocol python -m pytest -q protocol`. Expected: pass.

### Task 2: Agent `packages.py` and wiring

**Files:**
- Create: `tk-agent/tk_agent/packages.py`
- Create: `tk-agent/tests/test_packages.py`
- Modify: `tk-agent/tk_agent/agent.py`
- Modify: `tk-agent/tests/test_agent.py`

**Produces:**
- `class PackageAccess(run=subprocess-runner, getgrnam=grp.getgrnam, exists=os.path.exists)`
- `.state(user) -> str`: `"missing" | "on" | "off"`
- `.set(user, on: bool) -> str`: runs gpasswd, returns the new state
- Agent: `packages` constructor parameter (default `PackageAccess()`); `_pkg_wanted[user] = (packages, until)`, set from Settings; applied in `_tick_user`; `Sessions.packages` reported.

Tests:
- [ ] `state` is `missing` without the rule or group, and on/off by group membership.
- [ ] `set` runs `["gpasswd", "-a", user, "tk-pkg"]` / `-d`.
- [ ] A failure is logged and returns the old state.
- [ ] Agent: before any settings, a member is taken out. Settings on with until in the future → added. until in the past → removed. Missing → nothing run. `Sessions.packages` reported.

- [ ] Run `PYTHONPATH=tk-agent:protocol python -m pytest -q tk-agent`. Expected: pass.

### Task 3: setup-kid-pc.sh `--packages`

**Files:**
- Create: `tk-agent/packaging/packages/40-tk-pkg.rules`
- Create: `tk-agent/packaging/packages/00-tk-protect.hook`
- Modify: `setup-kid-pc.sh`
- Modify: `tk-agent/tests/test_setup_script.py`

**Behaviour:**
- `--packages` / `--no-packages`; asked interactively (default n); `--yes` means no.
- Arch family: `groupadd -r tk-pkg` if missing, then install both files (mode 644).
- Other distributions: a skip message only.
- Summary checklist line.

Tests:
- [ ] Help lists the options.
- [ ] Arch: files written with the exact action list and the targets, `groupadd` called.
- [ ] Debian: nothing written.
- [ ] Without the flag under `--yes`: nothing written.

### Task 4: Add-on

**Files:**
- Modify: `tk-budget/tk_budget/discovery.py`
- Modify: `tk-budget/tk_budget/service.py`
- Modify: `tk-budget/tk_budget/main.py`
- Modify: `tk-budget/tk_budget/cards.py`
- Modify: `tk-budget/config.yaml`
- Modify: `tk-budget/translations/*.yaml`
- Modify: `scripts/gen-cards.py`
- Create: `tk-budget/tests/test_packages.py`

**Produces:**
- `discovery.package_entities(kid, lang)` and `package_topics(kid)`;
- set keys `packages` (ON/OFF) and `packages_duration` (label);
- state keys `packages` (ON/OFF), `packages_duration` (label), `packages_status`.

Tests:
- [ ] The option is off by default.
- [ ] Entities exist on the parents' device only when on.
- [ ] Switch on with 2 h → `Settings.packages` True and until = now + 7200.
- [ ] Until midnight → the next 00:00. Unlimited → 0.
- [ ] A duration change while on → restarts.
- [ ] A tick after the end → switch off and Settings off.
- [ ] Status texts (en/de), including `· pc2: not set up`.
- [ ] The experimental card shows switch, duration and status.
- [ ] Run the whole tk-budget suite and regenerate the cards.

### Task 5: Docs and release prep

**Files:** `README.md` (experimental table and section "Package management"), `CHANGELOG.md` 0.22.17, version bump everywhere.

- [ ] Run all three suites. Commit and push.
