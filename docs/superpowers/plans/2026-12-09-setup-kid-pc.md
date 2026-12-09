# setup-kid-pc.sh Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One bash script, run as root on a kid's PC, that installs and configures Timekpr-nExT and tk-agent, tests the connection and prints the add-on checklist.

**Architecture:** `setup-kid-pc.sh` in the repo root: functions plus `main "$@"` behind a `BASH_SOURCE` guard so tests can `source` it and call single functions. File paths go through `$TK_ROOT` (empty in real runs) and the distribution file through `$TK_OS_RELEASE`, as in `install.sh`; external commands are stubbed by a `PATH` with a stub directory whose scripts log their argv. The agent itself is installed only by `tk-agent/packaging/install.sh`.

**Tech Stack:** bash 4+, coreutils, systemd, the distribution's package manager, Python 3 + paho-mqtt (installed by `install.sh`) for the MQTT test; pytest for tests.

**Spec:** `docs/superpowers/specs/2026-12-09-setup-kid-pc-design.md`

## Global Constraints

- Root only (`EUID` 0); with `TK_ROOT` set (tests) the root and systemd checks are skipped.
- Kid names `^[a-z_][a-z0-9_-]*$`; admin = member of `wheel`, `sudo` or `admin`, or uid < 1000; never picked without an interactive "yes" or `--allow-admin-kid` (`--yes` does not count).
- Secrets only from `TK_MQTT_PASSWORD` / `TK_KID_PASSWORD` or hidden prompts; never in argv, never echoed.
- Defaults: broker `homeassistant.local`, port `1883`, user `tk-agent`, password `tkagent`.
- `timekpra` always with `LANGUAGE=C LC_ALL=C.UTF-8 LANG=C.UTF-8`.
- The exact `timekpra` calls per kid (spec step 4) and the exact Minecraft masks (spec) — copied verbatim.
- `/etc/timekpr/timekpr.conf`: only the line `TIMEKPR_PLAYTIME_ENABLED = True`, backup `timekpr.conf.bak` before changing.
- `/etc/tk-agent.conf` mode 600; other sections kept.
- Exit 0 only if timekpr, tk-agent install (or SKIP for the pacman package), config, MQTT login and agent start succeeded.
- Placeholders only; English code and docs; commit trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Re-run on a set-up PC → no duplicate masks, no second `.bak` overwrite of the original, config password kept, exit 0.
2. `--yes --kid <admin user>` without `--allow-admin-kid` → refused with a clear message, nothing changed for that user.
3. A kid name with uppercase or spaces (`Kid A`) → rejected before any change.
4. `timekpr.conf` without the `TIMEKPR_PLAYTIME_ENABLED` line, or with `= False` → line set to `True`, rest of the file byte-identical.
5. Run with `sudo` from an account on Arch without an AUR helper → `makepkg` runs as `$SUDO_USER`, never as root; run as plain root (no `SUDO_USER`) on Arch → `[FAIL]` with "run with sudo from your normal account".

---

### Task 1: Skeleton, options, checks, source

**Files:** Create `setup-kid-pc.sh`; Test `tk-agent/tests/test_setup_script.py` (helpers: `run(tmp_path, *args, env=…, stdin=…)`, `call(tmp_path, "fn args")` sourcing the script; `stubs(tmp_path, names…)` writes logging stubs into `tmp_path/bin`, log at `tmp_path/calls.log`).

**Interfaces — produces:** globals `KIDS` (array), `CREATE_KID`, `ALLOW_ADMIN`, `YES`, `MINECRAFT` (`ask`|`yes`|`no`), `BROKER`, `PORT`, `MQTT_USER`, `REF`, `NO_TEST`; `parse_args "$@"`; `ok msg`, `skip msg`, `fail msg` (append to `FAILED` array; `fail` with `essential` as 2nd arg also sets `ESSENTIAL_FAILED=1`); `ask_yn question default -> 0/1` (honours `YES`); `family -> arch|debian|fedora|unknown`; `resolve_source -> sets SRC` (checkout next to the script if `tk-agent/packaging/install.sh` exists, else download as in the spec into `mktemp -d`, cleaned by an `EXIT` trap).

- [ ] Step 1: failing tests — `test_help_lists_options` (`--help` exit 0, mentions every option of the spec and both env variables); `test_yes_without_kid_fails` (exit ≠ 0, stderr contains `--kid`); `test_password_options_do_not_exist` (`--password x` → exit ≠ 0, "unknown option"); `test_refuses_without_root` (no `TK_ROOT`, run as non-root → exit ≠ 0, "root"); `test_family` for the `install.sh` os-release samples (reuse `OS_RELEASE`/`FAMILY` from `test_install.py`); `test_source_is_checkout` (`call … resolve_source; echo $SRC` → repo root).
- [ ] Step 2: run `cd tk-agent && PYTHONPATH=. python -m pytest -q tests/test_setup_script.py` — Expected: FAIL (no script).
- [ ] Step 3: implement. Version line `SETUP_VERSION=1`.
- [ ] Step 4: run — PASS; `bash -n setup-kid-pc.sh`.
- [ ] Step 5: commit `feat(setup): setup-kid-pc.sh skeleton (options, checks, source)`.

### Task 2: Timekpr-nExT install

**Interfaces — produces:** `install_timekpr` (uses `family`; sets ok/skip/fail essential), `timekpra_c args… ` (runs `timekpra` with the English environment).

- [ ] Step 1: failing tests with stubs (`timekpra` absent unless a test adds it): `test_timekpr_present_is_skipped`; `test_timekpr_debian` (log has `apt-get update`, `apt-get install -y timekpr-next`); `test_timekpr_fedora_asks_for_copr` (`--yes`: log has `dnf copr enable -y johanh/timekpr-next` then `dnf install -y timekpr-next`); `test_timekpr_arch_with_helper_runs_as_sudo_user` (`SUDO_USER=parent`, stub `yay` → log shows `runuser -u parent -- yay -S --needed --noconfirm timekpr-next`); `test_timekpr_arch_makepkg_as_sudo_user` (no helper: `pacman -S --needed --noconfirm base-devel git`, `runuser -u parent -- git clone https://aur.archlinux.org/timekpr-next.git …`, `runuser -u parent -- makepkg -si --noconfirm`); `test_timekpr_arch_without_sudo_user_fails` (message "run with sudo from your normal account"); all end with `systemctl enable --now timekpr`.
- [ ] Step 2: run — FAIL. Step 3: implement (pamac: `runuser -u $SUDO_USER -- pamac build --no-confirm timekpr-next`). Step 4: run — PASS.
- [ ] Step 5: commit `feat(setup): install and enable Timekpr-nExT per distribution`.

### Task 3: Kids

**Interfaces — produces:** `valid_kid name -> 0/1`, `is_admin name -> 0/1`, `choose_kids` (fills `KIDS`; interactive: list candidates from `getent passwd` uid 1000–59999 with a login shell, marking `[admin]` and `[timekpr]`; reads names), `ensure_kid name` (creates with `useradd -m -s /bin/bash` after asking or with `CREATE_KID`; password from `TK_KID_PASSWORD` via `chpasswd`, else interactive `passwd`, else says "no password set").

- [ ] Step 1: failing tests: `test_valid_kid` (`kid-a`, `kid_b` ok; `Kid`, `kid a`, `-x`, `` rejected); `test_admin_refused_with_yes` (stub `id -nG` → `parent wheel`; `--yes --kid parent` → fail message "admin", no `timekpra` call for it); `test_admin_allowed_with_flag`; `test_missing_kid_created_with_create_kid` (stub `getent` empty → log has `useradd -m -s /bin/bash kid-a` and `chpasswd` when `TK_KID_PASSWORD` set; password not in the log's argv); `test_missing_kid_without_create_kid_fails_in_yes_mode`.
- [ ] Step 2–4: FAIL → implement → PASS. Step 5: commit `feat(setup): pick or create the kid accounts`.

### Task 4: timekpr settings, global PlayTime, Minecraft

**Interfaces — produces:** `MINECRAFT_MASKS` (array, the spec's 15 masks), `open_limits kid`, `enable_playtime_globally` (file `$TK_ROOT/etc/timekpr/timekpr.conf`), `add_minecraft kid`.

- [ ] Step 1: failing tests: `test_open_limits_exact_calls` (log equals the seven spec calls in order, with the English environment: stub prints `$LANGUAGE`); `test_global_playtime_set_and_backup` (file with `TIMEKPR_PLAYTIME_ENABLED = False` → `True`, `.bak` equals the original, other lines identical); `test_global_playtime_added_when_missing`; `test_global_playtime_true_is_skipped` (no `.bak` written, no restart); `test_restart_after_change` (log has `systemctl restart timekpr`); `test_minecraft_merges` (stub `timekpra --getuserinfo` prints `PLAYTIME_ACTIVITIES: .*steam.*[Steam]`; result `--setplaytimeactivities kid-a '.*steam.*[Steam];.*java.*[Minecraft];…'` with all 15, each once); `test_minecraft_rerun_adds_nothing` (existing list already has all → no `--setplaytimeactivities` call); `test_minecraft_default_no_with_yes`.
- [ ] Step 2–4: FAIL → implement → PASS. Step 5: commit `feat(setup): open timekpr's limits, global PlayTime switch, optional Minecraft`.

### Task 5: Agent install and configuration

**Interfaces — produces:** `install_agent` (runs `sh "$SRC/tk-agent/packaging/install.sh"`; pacman package `tk-agent` installed → skip with the `makepkg -si` hint), `ask_connection` (fills `BROKER PORT MQTT_USER MQTT_PASSWORD`; defaults from an existing config), `write_config` (`$TK_ROOT/etc/tk-agent.conf`).

- [ ] Step 1: failing tests: `test_write_config_new` (sections `[broker]` with host/port/username/password, mode 600); `test_write_config_keeps_other_sections_and_password` (existing `[agent]`/`[remote]` kept; without `TK_MQTT_PASSWORD` in `--yes` mode the old password stays); `test_defaults_from_existing_config`; `test_password_from_env_not_echoed` (stdout/stderr do not contain it); `test_install_agent_skips_pacman_package` (stub `pacman -Q tk-agent` exit 0 → skip text with `makepkg -si`, not essential).
- [ ] Step 2–4: FAIL → implement (INI edit with a small inline Python `configparser` call, since Python is installed by then) → PASS. Step 5: commit `feat(setup): install tk-agent and write its configuration`.

### Task 6: Connection test, summary, checklist

**Interfaces — produces:** `mqtt_check` (inline Python with paho: connect, classify `host not found` / `connection refused` / `not authorised` / `ok`; then wait up to `TK_WAIT_S` (default 120) for retained `timekpr/<kid>/remaining` per kid; prints one line per kid), `start_agent` (`systemctl enable --now tk-agent`, `restart` if active), `summary` (checklist + failed steps), exit code.

- [ ] Step 1: failing tests: `test_checklist_names_kids_and_options` (contains `Add to dashboard`, `dashboard_kids`, each kid, `Experimental`, `Family Link`, `Telegram`, the README URL); `test_checklist_marks_done` (with `MQTT_OK=1 BUDGET_OK=1` → the two items marked done); `test_exit_code_nonzero_on_essential_failure`; `test_mqtt_check_refused` (no broker on `127.0.0.1:1`; real Python + paho if importable, else skip → output `connection refused`).
- [ ] Step 2–4: FAIL → implement → PASS. `--no-test` skips `mqtt_check` (reported as SKIP).
- [ ] Step 5: commit `feat(setup): connection test and add-on checklist`.

### Task 7: Docs and a full stub run

- [ ] Step 1: `test_full_run_with_stubs` (debian os-release, every command stubbed, `--yes --kid kid-a --create-kid --minecraft --no-test`, `TK_ROOT` scratch root → exit 0, config written, timekpr.conf set, log order: timekpr install, useradd, the seven calls, activities, install.sh). Run — PASS after any fixes.
- [ ] Step 2: README: Quick install uses the two-line command for each kid's PC; the manual steps stay under "Setup in detail" as the alternative; options and env variables listed; the timekpr.conf exception and the Minecraft side effect (every Java program counts) stated. CHANGELOG entry "setup-kid-pc.sh". Link check (`checklinks.py`) — no broken anchors.
- [ ] Step 3: all three suites green; commit `docs: one-step setup of a kid's PC`.
