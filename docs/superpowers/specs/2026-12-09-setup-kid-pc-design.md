# setup-kid-pc.sh: one script that makes a kid's PC ready

Status: draft for approval, 2026-12-09.

## Intent

Today a kid's PC needs several manual steps from the README: install Timekpr-nExT (differently on
every distribution), enable its service, open timekpr's own limits with seven `timekpra` commands,
install tk-agent, write `/etc/tk-agent.conf`, start the agent, read the log. Parents get this wrong
or give up. The human partner wants **one bash script** that a parent runs as root on the kid's PC as
the **first and only installation step**, on any distribution, and that leaves the PC fully set up,
with a connection test and, at the end, a list of what still has to be set in the tk-budget add-on.

## Goals

- One file, `setup-kid-pc.sh` in the repository root, fetched and run as
  `curl -fsSL https://github.com/betterbitsbites/ha-timekprnext/raw/main/setup-kid-pc.sh -o setup.sh && sudo bash setup.sh`.
- Works on Debian/Ubuntu and derivatives, Fedora, Arch and derivatives (Manjaro, EndeavourOS,
  CachyOS, Mabox, ...); on anything else it says what to install by hand and continues with what it can.
- Installs and enables Timekpr-nExT, installs tk-agent (through the existing `install.sh`), configures
  and starts it, tests the connection end to end, prints the add-on checklist.
- Asks which local users timekpr limits; offers to create a kid user that does not exist yet.
- Can run again (idempotent): an existing config, existing users and installed packages are kept or
  reused; re-running is the way to add a kid or change the broker.
- A non-interactive mode for VMs and repeat runs.

## Non-goals

- Changing anything in Home Assistant (no HA login, no token, no port 8123). The script only reports
  what to do there.
- Desktop-specific extras (remote-desktop servers, screenshot tools: these come with the screenshot
  feature's agent update and `install.sh`).
- Uninstalling (stays `install.sh --uninstall`; the script mentions it).

## Anti-goals

- Limiting a parent or admin account by accident: the script never picks a user in group
  `wheel`/`sudo`/`admin` or with uid < 1000 as a kid without an explicit "yes".
- Printing the MQTT password, or leaving it in a world-readable file or in shell history (prompt with
  `read -s`; the config stays mode 600).
- A half-finished PC that looks finished: every step reports OK / FAILED, the script ends with a
  summary of failed steps and a non-zero exit code if any essential step failed.
- Running code from an unpinned branch by default.

## Constraints

- bash 4+, run as root (`sudo bash setup.sh`); refuses without root. Uses only tools present on all
  targets (`curl` or `wget`, `tar`, `systemctl`, `useradd`, `id`, `getent`), plus the package manager.
- Touch timekpr only through `timekpra` (project rule). The agent's runtime rules are unchanged.
- tk-agent itself is installed only by `tk-agent/packaging/install.sh` (no second copy of that logic).
- AUR packages must not be built as root.
- Placeholders only in the repo (`kid-a`, `<kid-user>`, `pc1`).

## Approaches

- **A – standalone script that fetches the rest (picked).** It downloads the latest release's source
  archive from GitHub into a temporary directory and runs `install.sh` from there; run inside a
  checkout, it uses the checkout. No git on the kid's PC; one step.
- **B – script in the repo, clone first.** Simpler, but needs git and one more step on the kid's PC.
- **C – interactive mode in `install.sh`.** Rejected: `install.sh` is small POSIX sh under tests;
  prompts, AUR builds and the connection test would bury it.

## Design

### Source of the agent code

- Run from a checkout (the script finds `tk-agent/packaging/install.sh` next to itself): use it.
- Otherwise: ask GitHub for the latest release tag (`https://api.github.com/repos/betterbitsbites/ha-timekprnext/releases/latest`,
  field `tag_name`), download `https://github.com/betterbitsbites/ha-timekprnext/archive/refs/tags/<tag>.tar.gz`,
  unpack into `mktemp -d`, remove it at exit. `--ref <tag-or-branch>` overrides (e.g. to test a branch).
- Print which tag or checkout is used.

### Steps (in this order; each prints `[ OK ]`, `[SKIP]` or `[FAIL] <reason>`)

1. **Checks:** root, systemd running, distribution family (same detection as `install.sh --detect`:
   `arch`, `debian`, `fedora`, `unknown`), network reachability of GitHub (only when downloading).
2. **Timekpr-nExT:**
   - already installed (`command -v timekpra`): skip;
   - debian: `apt-get update && apt-get install -y timekpr-next`;
   - fedora: `dnf install -y dnf-plugins-core`, `dnf copr enable -y johanh/timekpr-next`,
     `dnf install -y timekpr-next` (say that this is a third-party COPR before enabling it; ask unless
     `--yes`);
   - arch: as the invoking parent (`$SUDO_USER`; refuse if empty or root and tell to run with sudo
     from a normal account): use `paru` or `yay` if present (`-S --needed --noconfirm timekpr-next`),
     else `pamac build --no-confirm timekpr-next` if present, else install `base-devel git` with pacman
     and build with `git clone https://aur.archlinux.org/timekpr-next.git` + `makepkg -si --noconfirm`
     in a temporary directory owned by that user;
   - unknown: FAIL with the upstream link; the script continues only if `timekpra` exists.
   - then `systemctl enable --now timekpr`; check `systemctl is-active timekpr`.
3. **Kids:**
   - list candidate accounts: `getent passwd` with uid ≥ 1000 and < 60000, a real login shell; mark
     those in admin groups (`wheel`, `sudo`, `admin`) and those already in `timekpra --userlist`;
   - ask for the kid user names (space-separated; `--kid NAME`, repeatable, in non-interactive mode);
     names must match `^[a-z_][a-z0-9_-]*$` (the agent's rule for kids);
   - a name that does not exist: offer to create it (`useradd -m -s /bin/bash`, then set a password with
     `passwd` interactively, or `--kid-password` / skipped in non-interactive mode, then `passwd -e` is not
     used: the parent sets it); refuse admin-group users unless confirmed;
   - users already in `timekpra --userlist` that were not picked (timekpr adds every user who logs in,
     e.g. the parent): no action; the script says they are measured and appear in HA as
     "Screen time <user>", but stay unlimited as long as their limits are off in HA (the agent writes
     only to users tk-budget reports as limited). No removal: `timekpra` cannot remove users.
4. **Open timekpr's own limits per kid** (the agent sets the real time left; timekpr's limits must not
   bind), exactly:
   `--settimelimitweek <kid> 604800`, `--settimelimitmonth <kid> 2678400`,
   `--setalloweddays <kid> '1;2;3;4;5;6;7'`, `--settimelimits <kid> '86400;86400;86400;86400;86400;86400;86400'`,
   `--setplaytimeenabled <kid> true`, `--setplaytimealloweddays <kid> '1;2;3;4;5;6;7'`,
   `--setplaytimelimits <kid> '86400;86400;86400;86400;86400;86400;86400'`
   (with `LANGUAGE=C LC_ALL=C.UTF-8`, as the agent does). Adding a kid to timekpr happens by these
   calls (timekpr creates its user config on first `--set...`); verify with `timekpra --userlist`.
   PlayTime also needs timekpr's **global** switch, which `timekpra` cannot set: the script sets
   `TIMEKPR_PLAYTIME_ENABLED = True` in `/etc/timekpr/timekpr.conf` (only that line; a copy of the
   file as `timekpr.conf.bak` first; skip if already `True`; add the line if missing) and restarts
   `timekpr`. This is the one exception to "timekpr only through `timekpra`" (decided by the human
   partner, 2026-12-09; recorded in CLAUDE.md). Verified need: the human partner's working client has
   it `True`, the package default is `False`.

   **Minecraft (optional):** asked per run ("Count Minecraft as PlayTime? [Y/n]"; `--minecraft` /
   `--no-minecraft` for non-interactive runs, default with `--yes`: no). It adds the human partner's
   tested masks, each with the description `Minecraft`, to the kid's PlayTime activities:
   `.*java.*`, `.*minecraft.*`, `.*Minecraft.*`, `.*(L|l)unar.*`, `.*(B|b)adlion.*`,
   `.*(N|n)o(R|r)isk.*`, `.*(P|p)rism(L|l)auncher.*`, `.*multimc.*`, `.*MultiMC.*`,
   `.*(P|p)oly(M|m)(C|c).*`, `.*(F|f)eather.*`, `.*(M|m)odrinth.*`, `.*(G|g)(D|d)(L|l)auncher.*`,
   `.*mcpelauncher.*`, `.*(C|c)urse(F|f)orge.*`.
   Existing masks are kept: read `PLAYTIME_ACTIVITIES` from `timekpra --getuserinfo <kid>`, append the
   missing ones (compared by mask), write the whole list with `--setplaytimeactivities`. The script
   says the side effect from the notes: every Java program counts as play. A later version offers more
   games or "all"; the mask list lives in one array so it can grow.
5. **tk-agent:** `sh <src>/tk-agent/packaging/install.sh` (installs Python, paho-mqtt, code, unit).
   If the pacman package `tk-agent` is installed (Arch, PKGBUILD route), `install.sh` refuses: the
   script reports `[SKIP] tk-agent is installed as a pacman package; upgrade it with makepkg -si` and
   goes on with the configuration; this does not count as a failed step.
6. **Connection settings** (prompt with defaults; flags for non-interactive):
   broker host `homeassistant.local` (`--broker`), port `1883` (`--port`), user `tk-agent` (`--user`),
   password `tkagent` (`--password`; prompt hidden, default shown as "(default)").
   With an existing `/etc/tk-agent.conf`, its values are the defaults and the password is kept unless
   changed. Write `[broker]` (host, port, username, password) and keep any other sections; mode 600.
7. **Connection test** (Python with the just-installed paho-mqtt, a small inline script):
   a) resolve the host and connect with the credentials: report "host not found", "connection refused",
      "not authorised (user/password)" distinctly;
   b) `systemctl enable --now tk-agent` (restart if running);
   c) wait up to 120 s for a retained message on `timekpr/<kid>/remaining` for each kid (tk-budget
      publishes it once the agent's first report arrived): OK = the add-on runs and knows the kid;
      timeout = "agent connected, but tk-budget did not answer: is the add-on running?";
   d) show the last 10 lines of `journalctl -u tk-agent`.
8. **Summary and add-on checklist** (always printed; items the script can tell are done are marked):
   - Mosquitto add-on installed; HA user `<user>` exists (Settings → People → Users) — "done" if 7a
     authorised;
   - tk-budget add-on installed and running — "done" if 7c succeeded;
   - per kid: in tk-budget → Configuration → **Add to dashboard** (`dashboard_kids`) add `<kid>`;
     on the dashboard turn on the kid's limits and set the minutes (nothing is limited before that);
   - optional: Family Link mapping, Telegram parents, Experimental switches (each one line with the
     README anchor);
   - the device "Screen time <kid>" should now exist in HA;
   - failed steps again, with what to do; exit code 0 only if steps 2, 5, 6, 7a and 7b succeeded.

### Options

`--kid NAME` (repeatable), `--create-kid` (create missing kids without asking),
`--allow-admin-kid` (accept an account in `wheel`/`sudo`/`admin` or with uid < 1000 as a kid),
`--broker HOST`, `--port N`, `--user U`, `--yes` (accept every default: non-interactive),
`--ref TAG`, `--no-test`, `--help`. Without `--yes` every question has a shown default.

*(Decided after the builder check:)*
- Secrets never go on the command line (they would land in shell history and `ps`): the MQTT
  password comes from the environment variable `TK_MQTT_PASSWORD`, a new kid's password from
  `TK_KID_PASSWORD`; without them the script prompts hidden (interactive) or uses the default
  password `tkagent` (MQTT) / leaves a new kid without a password and says so (`--yes`).
- `--yes` never confirms an admin account as a kid; that needs `--allow-admin-kid`.
- `--yes` without `--kid` fails at once with "name the kids with --kid".

### Tests

- `bash -n` and, if present, `shellcheck`.
- Unit tests in `tk-agent/tests/test_setup_script.py` with `TK_ROOT`/stub commands like
  `test_install.py`: argument parsing, kid name validation, admin-account refusal, config writing
  (keeps other sections, mode 600, keeps the password), the exact `timekpra` calls per kid (stub
  `timekpra` records its arguments), distribution branches choose the right commands (stub package
  managers), checklist content.
- Manual: the VirtualBox Mabox VM (Arch family) and containers for Debian/Ubuntu/Fedora as for
  `install.sh`, with the human partner's broker for step 7.

### Versions and releases *(decided after the builder check)*

The script is fetched from `main` and installs the agent from the **latest release** (pinned code
by default; `--ref` for anything else). It must work with every release tree that has
`tk-agent/packaging/install.sh` (v0.18.1 and later); older trees: fail with "use --ref main".
Consequence: a fix reaches parents only with a release. After this feature is merged, the next
release (tag = add-on version, as always) is cut; the handover says so, since releases are made
when the human partner asks.

### Documentation

README Quick install becomes: install the add-ons (steps 1–2 as today), then on each kid's PC the
two-line command above; the manual steps move to "Setup in detail" as the alternative. CHANGELOG
entry (no version bump of add-on or agent needed unless code changes; the script carries its own
`VERSION` line printed at start).

## Left to the builder

- Wording of prompts and messages, colours (only when stdout is a terminal).
- How stub commands are injected in tests (PATH with a stub directory, as `test_install.py` does or
  extends).
