# ha-timekprnext

<p align="center"><img src="docs/images/hero.svg" width="100%" alt="ha-timekprnext: screen time for Linux PCs, run from Home Assistant"></p>

Home Assistant control of [Timekpr-nExT](https://launchpad.net/timekpr-next) on Linux PCs (Ubuntu, Debian, Fedora, Arch and their derivatives), with **one shared weekly time budget per kid across all PCs**.

- **tk-budget** (Home Assistant add-on) sums usage per kid and ISO week, owns limit switch, budget, weekly adjustment and time-up action, keeps daily statistics (SQLite), publishes `remaining` and the HA entities via MQTT discovery.
- **tk-agent** (each PC, root, systemd) measures usage of every timekpr user through the `timekpra` CLI, reports it, and enforces the remaining time as timekpr's "time left today" for kids whose limit is active.
- **tk_protocol** (`protocol/`) is shared by both.

Design: `docs/superpowers/specs/2026-11-16-timekpr-ha-design.md`. Spike findings: `spike/RESULTS.md`.

## What it does

<table>
  <tr><td width="50%"><img src="docs/images/feature-shared-budget.svg" width="100%" alt="One budget across all PCs"></td><td width="50%"><img src="docs/images/feature-playtime-computer-time.svg" width="100%" alt="Playtime and computer time limits"></td></tr>
  <tr><td width="50%"><img src="docs/images/feature-telegram.svg" width="100%" alt="Kid requests approved by parents in Telegram"></td><td width="50%"><img src="docs/images/feature-playtime-reserve.svg" width="100%" alt="Unused playtime goes into a reserve"></td></tr>
  <tr><td width="50%"><img src="docs/images/feature-day-unlock.svg" width="100%" alt="Optional day unlock by a parent"></td><td width="50%"><img src="docs/images/feature-dashboards.svg" width="100%" alt="Home Assistant dashboards and kid card"></td></tr>
</table>

## Behaviour worth knowing

- **Kids appear by themselves.** Every user in timekpr on any PC (`timekpra --userlist`) shows up in HA as "Screen time <user>" after its first report, parents included. The user name is the kid id, so it must be the same on every PC and match `[a-z0-9_-]+`.
- **Limits are opt-in.** "Limit active" off (default): no limit, the agent writes nothing to timekpr; usage is still counted. On: the weekly budget applies; no budget set = 0 minutes. Turning it off releases a locked kid (time left back to the end of the day). timekpr's own daily limit, if configured there, still applies.
- **Fail closed.** Without a fresh `remaining` the agent keeps enforcing the last one it received, minus what the PC used since; it never grants unlimited time. The last value survives a reboot without broker.
- Adjustments (`+15 min` / `−15 min`) apply to the current week only and reset on Monday.
- **A grant counts from 0.** If a limit is overrun (more used than allowed), a grant that raises it (`+15`, play `+15`, computer time, redeemed reserve) first forgives the overrun, so the kid gets the full grant. Only the allowance grows; the used time in the statistics stays as reported. `−15` forgives nothing.
- Two PCs used at once drain the budget twice as fast. Overshoot is bounded by about one or two report intervals (45 s).
- timekpr ignores writes for users who are not logged in, so a kid is limited from the first report after login (≤ 45 s); until then timekpr's own settings apply.
- At midnight timekpr resets "time left" to its own daily limit; the agent writes the budget again within one interval.
- Each PC's id is its host name (lower case, first label). A timekpr user with the same name as a PC is skipped. Override with `host_id` in `/etc/tk-agent.conf` if needed.
- To remove a user from HA, delete its device there (Settings → Devices).

## 1. Broker (Mosquitto add-on)

Nothing to change in Mosquitto. Requirements: the Mosquitto broker add-on runs and the MQTT integration is set up in HA.

- **tk-budget** gets its broker login from the Supervisor automatically (`services: mqtt:need`).
- **All PCs** log in with one Home Assistant user (the Mosquitto add-on accepts HA users): HA → Settings → People → Users → Add user, user name `tk-agent`, not an administrator, "Can only log in from the local network". If HA rejects the `-`, use `tk_agent`. Put this user name and password into every PC's `/etc/tk-agent.conf`.

Without an ACL every MQTT user may read and write every topic (the add-on's default). The kid cannot use the PCs' login: `/etc/tk-agent.conf` is readable by root only. Optional hardening: activate `mosquitto/acl.example` via the Mosquitto add-on's `customize` option — first add the add-on's internal users `homeassistant` and `addons` and every existing device user with `topic readwrite #`, or they lose access.

## 2. tk-budget add-on

1. HA → Settings → Add-ons → Add-on store → ⋮ → Repositories → add this repository's URL.
2. Install **tk-budget**, set the options:
   - `db_path`: keep `/data/tk-budget.db` (statistics live there and are kept with add-on backups)
   - `familylink`: optional, kids with a Google Family Link sensor (see below)
   - `link_base_url`: how your devices reach the add-on's redirect links, default `http://homeassistant.local:8199` (see Presence and remote links)
   - `dashboard_kids` ("Add to dashboard"), `dashboard_style`, `dashboard_language`, `dashboard_title`: optional, the add-on's own dashboard (see Dashboard)
   - `broker_host` / `broker_port` / `broker_user` / `broker_password`: leave empty; only to use a broker other than the Mosquitto add-on
3. Start it. The log shows `using MQTT broker core-mosquitto:1883 as addons`. Once the PCs report, per user a device "Screen time <user>" appears with: the limit numbers and switches below, Remaining total, Remaining this week / today, Week left / Today left (percent), Total time today, +15 min, −15 min, Time-up action, plus the play, session and button entities described below.
4. For each kid: set a limit and turn on its switch.

### Limits

Each limit is a number plus a switch; a limit applies only while its switch is on (default off). The effective "Remaining total" is the smallest remaining time of all active limits.

| Limit | Number | Switch |
|---|---|---|
| Weekly (all PCs) | Weekly total budget | Weekly limit active |
| Daily (all PCs) | Daily total limit | Daily limit active |
| Daily, PC + phone (Family Link kids only) | Daily combined limit | Combined limit active |

Per limit there is a sensor "Remaining this week / today / combined" (minutes) and a percent sensor "Week left / Today left / Combined left" (state: percent of that limit left, unknown while the limit is off; attributes `remaining_min` and `limit_min`). The +15 / −15 min buttons add to this week's and today's allowance only; they do not change the saved limits.

The switch "Weekly limit off this week" lifts the weekly limit until the end of the current week (Sunday 24:00); from Monday on it binds again by itself, and the switch shows off. "Weekly limit active" stays on meanwhile, and the daily and combined limits still bind. The percent sensor "Week left" is unknown while the pause lasts. The switch "Weekly play limit off this week" does the same for the weekly play limit (the daily play limit and the total still bind).

For dashboards there is one control per weekly limit: the selects "Weekly limit" and "Weekly play limit" with the options `on`, `off this week` and `off`. They set the matching switch and pause together and show their combined state.

### Play time (optional)

A separate play budget per kid: weekly and daily play limits, each with its own number and switch (default off), plus "Play +15 / −15 min" buttons, "Play time today", "Remaining play" and the percent sensors "Play week left / Play today left". Play is capped by the total: the effective remaining play time is never more than "Remaining total".

- **PlayTime must be enabled in timekpr** for the kid, with activity masks (process names) for the games or launchers. Do not rely on the `PLAYTIME_ENABLED` flag in `timekpra --getuserinfo`; it can be stale.
- **Play counts only while a matching process runs.** A running Steam client counts as play if a mask matches it. Locked screen time counts for neither total nor play (timekpr's `TRACK_INACTIVE` off).
- **timekpr's own limits must not bind**, because the lower limit always wins: HA governs. On every PC, per kid (values in seconds):

  ```sh
  sudo timekpra --settimelimitweek <kid-user> 604800        # weekly limit: 7 days
  sudo timekpra --setalloweddays <kid-user> '1;2;3;4;5;6;7' # all days allowed (check with `timekpra --help`)
  sudo timekpra --settimelimits <kid-user> '86400;86400;86400;86400;86400;86400;86400'          # daily: 24 h per allowed day
  sudo timekpra --settimelimitmonth <kid-user> 2678400      # monthly limit: 31 days
  sudo timekpra --setplaytimeenabled <kid-user> true
  sudo timekpra --setplaytimealloweddays <kid-user> '1;2;3;4;5;6;7'  # PlayTime on all days (check with `timekpra --help`)
  sudo timekpra --setplaytimelimits <kid-user> '86400;86400;86400;86400;86400;86400;86400'      # PlayTime daily: 24 h
  ```

  The option names are taken from our timekpr notes and `spike/probe-play.sh`, not from a captured `timekpra --help`; `--setalloweddays` and its value format in particular are unverified, so check them with `timekpra --help`. Allowed hours (`--setallowedhours`) are a separate restriction: HA does not lift them, so only restrict hours there on purpose. PlayTime also needs the global switch `TIMEKPR_PLAYTIME_ENABLED = True` in `/etc/timekpr/timekpr.conf` (then `systemctl restart timekpr`).
- **What is played:** the sensor "Playing" names the PlayTime activities running now on any PC (`none` if none), e.g. `Factorio, java`; its attribute `playing_by_host` has them per PC, and each `where` entry of "Presence" has `playing`. The name is the activity's description in timekpr (`mask[description]`) if it has one, else the program name. The agent looks only while timekpr counts a running activity, and matches the masks like timekpr does: against the real executable path, or, if no executable matches, against the command line (timekpr's "enhanced activity monitor"). Masks like `.*java.*` or `.*wine.*` match every Java or Wine program, not only games.
- The agent writes the remaining play time with `timekpra --setplaytimeleft`. If timekpr does not apply it (for example PlayTime is off), the agent logs one warning "PlayTime seems off" and leaves play alone, retrying every 15 minutes, on the next day and when a play limit is switched on or off.
- **Play limits are verified on real hardware only once** `sudo spike/probe-play.sh write` (test user only) has been run. Until then, watch the agent log (`journalctl -u tk-agent`) for "PlayTime seems off".

### Sessions

The sensor "Sessions" shows how many login sessions the kid has across all PCs (only `Class=user` sessions count, sessions already closing do not; the attributes list `locked` and `by_host`; a PC that is offline counts 0). Two buttons act on all PCs of the kid:

- **End inactive sessions** ends sessions that are locked or not the active one.
- **Log out everywhere** terminates all sessions of the kid (`loginctl terminate-user`).

Agents run an action as soon as the message arrives; only the session count refreshes on the next report (≤ 45 s). They ignore actions older than 2 minutes, so a PC that was offline does not log the kid out later. This needs the HA host and the PCs within 2 minutes of each other and in the same timezone: keep their clocks synced (NTP).

### Presence and remote links

The sensor "Presence" says where the kid is logged in, e.g. `pc1: active (Wayland) · pc2: locked (X11)` (or `not logged in`). Its attribute `where` is a list with one entry per PC where the kid has a session: `host`, `state` (`active`, `locked`, ...; `none` from old agents), `kind` (`wayland`, `x11`, `tty`; `none` from old agents), `connect` (the remote-desktop URL) and `link` (`<link_base_url>/connect/<kid>/<host>`, e.g. `http://homeassistant.local:8199/connect/kid-a/pc1`; empty without a URL). The dashboard cards show it with a connect link per PC (see Dashboard).

- **The agent reports the connect URL** from `[remote]` in `/etc/tk-agent.conf`: Wayland sessions get `rdp://<kid>@<host>:<rdp_port>`, X11 sessions `vnc://<host>:<vnc_base_port + display number>` (display `:1` is port 5901 with the default base 5900). `host` defaults to the PC's host name; set a host name or an IPv4 address (not IPv6) your PC can reach. Defaults: `rdp_port = 3389`, `vnc_base_port = 5900`.
- **The PC must offer the service.** For Wayland (Plasma) `krdp` has to be set up in the kid's own Plasma session; for X11 a VNC server per display (display number + base port). The agent only reports the URL, it does not install or start anything.
- **Your Linux desktop needs a handler for `rdp://` and `vnc://`**: KRDC or Remmina.
- **Why a redirect?** HA's markdown card drops `rdp://` and `vnc://` links, so the card links to `<link_base_url>/connect/<kid>/<host>` (default `http://homeassistant.local:8199/...`) and tk-budget answers with a 302 to the current connect URL. On the HA host the links use port 8199 (since add-on 0.6.1; 8099 is often taken by other add-ons). Inside the add-on the option `link_port` stays at 8099; to use another port on the HA host, change the host-side port in the add-on's Network settings and in `link_base_url`.
- **Port 8199 has no authentication and is for the LAN only.** It serves nothing but redirects to `rdp://` and `vnc://` URLs (everything else is a 404); the redirect itself does not log anybody in. If the port cannot be bound, the add-on logs an error ("remote links disabled") and runs on without links.

### Apply feedback (hourglass)

After you change anything as a parent (limits, switches, the time-up action, the ±15 min buttons; each input bumps the revision), the agent wakes at once and applies it (no waiting for the next 45 s interval), then acknowledges the revision it applied. The binary sensor "Applying" is on until every PC that matters has acknowledged:

- It waits only for PCs that are online, where the kid is logged in, and whose agent has acknowledged before (agent 0.3.0 or later). PCs with an older agent, PCs without a session and offline PCs are not waited for.
- At most 120 s after the change (in practice up to about 150 s, as the check runs every 30 s); then it goes off and the add-on log says on which PCs the revision was not applied.
- It works from the first change on, once a PC with agent 0.3.0 has received a remaining value and the kid is logged in there. A PC where the kid only has a text or ssh session that timekpr does not track may not acknowledge; the hourglass then ends after the 120 s timeout.
- The dashboard cards show an hourglass while it is on.

### Upgrade to add-on 0.6.0 / agent 0.3.0

Update tk-agent on every PC (see 3., tk-agent 0.3.0) and update the add-on to 0.6.0. Presence, remote links and the hourglass need both; with an old agent the sensor "Presence" shows the sessions without state, kind or link and the hourglass does not wait for that PC. Add `[remote]` to `/etc/tk-agent.conf` if the host name is not what your PC can reach (see `packaging/tk-agent.conf.example`). In the add-on's Network settings the port appears after the update.

### Upgrade to add-on 0.6.1

The host-side link port moves from 8099 to 8199, because 8099 is often already used by another add-on ("port 8099 is already in use", the add-on did not start). If you set a host port yourself in the add-on's Network settings, it stays. Otherwise change the links in your card from `:8099` to `:8199`.

### Upgrade to agent 0.3.1

Agents up to 0.3.0 could count hours of play time at once: when the total time left was cut (a limit switched on) or PlayTime was switched off in timekpr while a PlayTime activity ran, the whole drop of timekpr's play time left counted as play. From 0.3.1 on, play counts at most as much as the total time used in the same interval. Update tk-agent on every PC (see 3.). With add-on 0.6.2 or later, play time already over-counted is repaired at once (see below).

### Upgrade to add-on 0.6.2

tk-budget counts play time on each PC at most as the total time used on that PC (play is part of the total), per day and per week: what a PC reported for a day above its total use that day is taken out of its week play time. This repairs play time that an agent before 0.3.1 over-counted, without waiting for the next week, and guards against such reports in the future. Days without stored statistics take nothing out. "Play time today" and the play limits use the capped values; the reported raw values stay in the database.

### Upgrade to tk-agent 0.5.0

tk-agent now runs on Ubuntu, Debian, Fedora and all Arch-based systems (see 3.): `install.sh` for any of them, the pacman package stays for Arch. Python 3.10 is enough now (Ubuntu 22.04). The package installs its modules into `/usr/lib/tk-agent` instead of Python's site-packages, so a Python upgrade no longer leaves them behind; just run `makepkg -si` again. Nothing changes in HA.

### Upgrade to add-on 0.18.1

On the kid's card, "Unlock the day" / "Tag freischalten" no longer asks for hours or a reason: both rows are hidden while it is picked (a state condition, fine with ha-rbac). Copy the kid's card again if you use it outside the add-on's dashboards.

### Upgrade to add-on 0.18.0

Today's approvals of computer time and redeemed playtime reserve can be revoked until midnight: button **↩️ Zurücknehmen / Revoke** under the approved Telegram message, and **Revoke today** in the parents' corner (new entity `button.tk_<kid>_bonus_revoke`; do not grant it to the kid's ha-rbac role). Only the unused part is taken back. Settled messages still end with the separator line; the only button a settled message can keep is Revoke, until midnight.

### Upgrade to add-on 0.17.0

The kid now asks in hours on a slider (0.5 to 3 h in half hours) instead of typing minutes. The entity id stays `number.tk_<kid>_request_minutes`, so ha-rbac grants keep working. Parents still see and approve minutes in Telegram (e.g. 1.5 h → ✅ 90 / 70 / 45 / 25).

### Upgrade to add-on 0.16.0

New, optional **day unlock** (see "Day unlock" below): each day only a few free PC minutes (default 5) and no play until a parent unlocks the day in Telegram or on the parents' card; the request goes out automatically at the day's first login. It is off for every kid until you switch on "Day unlock needed". New entities per kid: switch `day_unlock`, number `day_unlock_free_min`, button `unlock_day`, binary sensor `day_locked`; the request choice "Unlock the day" / "Tag freischalten" is new. With ha-rbac nothing changes: the kid's controls are the same five entities. The add-on's dashboards update themselves; copy the cards again if you use them elsewhere.

### Upgrade to add-on 0.15.7

A grant on an overrun limit now arrives in full. Before, the overrun was a hidden debt: the card showed 0 min, and e.g. 30 min of computer time on a week 50 min over left 0 min. Now the grant first forgives the overrun of each active limit it raises, then adds its minutes. Used time and statistics are unchanged; the forgiven minutes are kept apart in the database (table `forgiven`).

### Upgrade to add-on 0.15.6

The parents' cards (built-in and Mushroom) take the status line, "limited by" and where the kid is logged in from the sensors added in 0.15.5 instead of computing them in templates; they look the same. Login states read like "pc1: active (Wayland)". The texts come in the add-on's `dashboard_language`: a card copied in the other language shows them in that language. The add-on's own dashboard updates itself; copy the cards again if you use them elsewhere.

### Upgrade to add-on 0.15.5

tk-budget now publishes ready-made texts in the card language (`dashboard_language`), so cards can show them without templates. There are three new sensors per kid:

- `sensor.tk_<kid>_status`: "96 min left today" or "unlimited", with the attributes `status_bound` ("limited by PC + phone") and `status_detail` ("limited by PC + phone · Play unlimited").
- `sensor.tk_<kid>_limited_by`: the limit with the least time left ("Week", "Daily limit", "PC + phone"), or "unlimited".
- `sensor.tk_<kid>_presence_text`: where the kid is logged in, e.g. "pc1: active (Wayland)", or "not logged in".

The kid's card uses them: a status line "Today: 96 min left today · limited by PC + phone", and the login state in the card language. With ha-rbac nothing changes, the new sensors belong to the kid's tk-budget device.

### Upgrade to add-on 0.15.4

The kid's card also shows the minutes used today (PC, phone, play) in its heading, where the kid is logged in ("not logged in" otherwise) and the bars of the limits that are on, as on the parents' card. "Limited by" is left out: it needs a template. With ha-rbac nothing changes, the kid already reads the whole tk-budget device. The kid dashboard updates itself; copy the kid's card again if you use it elsewhere.

### Upgrade to add-on 0.15.3

The kid's own dashboard (option `kid_dashboard`) is now `/<kid-user>-tk-budget` with the title `<kid-user>-tk-budget`. tk-budget creates it and removes the old `/screen-time-<kid-user>`. With ha-rbac, allow the new dashboard in the kid's role instead of the old one.

### Upgrade to add-on 0.15.2

The kid's card always shows "Left today" and "Play left". With no limit on, the tile reads "Left today · unlimited" (German: "Heute übrig · unbegrenzt") instead of disappearing. Copy the kid's card again from the add-on page.

### Upgrade to add-on 0.15.1

A settled request in Telegram (approved, rejected, expired, withdrawn) keeps what was asked, shows the outcome below it and ends with a line `━━━━━━━━━━━━━━━━`. A message without that line and with buttons is a new, open request.

### Upgrade to add-on 0.15.0

New wording: the bonus account is now the **playtime reserve**, learning time is **computer time**. The kid's choices are in the card language (German: "Playtime-Reserve aufstocken", "Playtime-Reserve jetzt einlösen", "Computerzeit jetzt erhöhen"). Entity ids stay the same; only names and texts change. A request to raise computer time no longer shows the reserve in the parents' Telegram message.

### Upgrade to add-on 0.14.1

Telegram messages now address parents with `chat_id`, as current Home Assistant versions require (the old `target` field is gone). Each parent's id must be an allowed chat id of the bot. With more than one Telegram bot set up in Home Assistant, set `telegram_config_entry_id`, otherwise Home Assistant answers "Please specify at least 1 notify entity".

### Upgrade to add-on 0.14.0

"Play +15" / "Play −15" now also change total time by the same amount (week and today), so play time you give is always usable even when the total limit is used up.

New: bonus account, learning time and kid requests approved in Telegram (see Playtime reserve, computer time and requests), and an optional dashboard per kid for use with ha-rbac (see Kid access with ha-rbac). New options `parents`, `telegram_config_entry_id`, `kid_dashboard`. From now on the unused weekly play rest goes onto the bonus account every Monday (first time for the week the add-on was updated in); without a weekly play limit nothing rolls.

### Upgrade to add-on 0.13.0

New button "Update dashboard" on the new device "tk-budget": rewrites the add-on's dashboard at once instead of waiting for the next check (see Dashboard). It exists only while `dashboard_kids` lists a kid. A note at the bottom of the dashboard says that it is renewed every 5 minutes.

### Upgrade to add-on 0.12.0

New options `dashboard_kids` ("Add to dashboard"), `dashboard_style`, `dashboard_language`, `dashboard_title`: the add-on creates and maintains the dashboard "Screen time" with a card per listed kid (see Dashboard). The long example card in this README is replaced by the generated files in `docs/cards/`.

### Upgrade to add-on 0.11.0

New option `link_base_url` (default `http://homeassistant.local:8199`): how dashboards reach the redirect links. The `link` of each "Presence" `where` entry is now a full URL, so cards use `{{ p.link }}` as is instead of `http://<ha-host>:8199{{ p.link }}`. Set it to your HA host name or IP and the host-side port if `homeassistant.local` does not resolve on your devices; leave it empty to get the old path-only links.

### Upgrade to add-on 0.10.0

New selects "Weekly limit" and "Weekly play limit" (`on` / `off this week` / `off`, see Limits). Add-on only.

### Upgrade to add-on 0.9.0

New switch "Weekly play limit off this week" (see Limits). Add-on only.

### Upgrade to add-on 0.8.0

New switch "Weekly limit off this week" (see Limits). Add-on only; agents need no update.

### Upgrade to add-on 0.7.0 / agent 0.4.0

New sensor "Playing" (what PlayTime activity runs now). It needs both: update tk-agent on every PC (see 3.) and update the add-on. With an older agent the sensor shows `none`.

### Upgrade to add-on 0.5.0 / agent 0.2.0

Update tk-agent on every PC (see 3., tk-agent 0.2.0) and update the add-on to 0.5.0. On PCs still running agent 0.1.x the total limits keep working, but **play limits are not enforced** there and no sessions are reported.

### Phone time from Google Family Link (optional)

1. Install the HACS integration "Google Family Link" (github.com/noiwid/HAFamilyLink) and its authentication add-on, and make sure it provides a daily screen-time sensor for the child.
2. Map the kid to that sensor in the tk-budget options:

   ```yaml
   familylink:
     - kid: <kid-user>
       entity: sensor.<child>_daily_screen_time
   ```

3. Such kids get the entities "Phone time today", "Daily combined limit", "Combined limit active", "Remaining combined" and "Combined left". Phone minutes count only against the combined daily limit, not against the weekly or the PC-only daily limit. A midnight guard at 00:15 keeps yesterday's phone value from being counted for the new day.

## 3. tk-agent on each PC

Runs on any Linux with systemd and Python 3.10+: tested on Ubuntu 22.04 and 24.04, Debian 12, Fedora 45, Arch and Manjaro (derivatives such as Linux Mint, Pop!_OS, EndeavourOS or CachyOS are detected as their base). It needs only Python, paho-mqtt and Timekpr-nExT.

**1. Install Timekpr-nExT**

| Distribution | Command |
|---|---|
| Ubuntu, Debian, Mint | `sudo apt install timekpr-next` |
| Arch, Manjaro, EndeavourOS, ... | from the AUR, e.g. `yay -S timekpr-next` or `pamac build timekpr-next` |
| Fedora | no official package; e.g. the COPR `johanh/timekpr-next` (`sudo dnf copr enable johanh/timekpr-next && sudo dnf install timekpr-next`) or [upstream](https://launchpad.net/timekpr-next) |

**2. Install tk-agent** from a [release](../../releases) archive or a clone:

```sh
git clone <repository-url> ha-timekprnext     # or unpack a release archive
sudo sh ha-timekprnext/tk-agent/packaging/install.sh
sudoedit /etc/tk-agent.conf                   # HA host + the shared HA user tk-agent (same file on every PC)
sudo systemctl enable --now tk-agent
journalctl -u tk-agent -f
```

`install.sh` installs Python and paho-mqtt with the distribution's package manager (pacman, apt or dnf), puts tk-agent into `/usr/local/lib/tk-agent` and the unit into `/etc/systemd/system`. On other distributions install `python3` and paho-mqtt yourself and run it with `--no-deps`. **Upgrade:** pull or unpack the new version and run `install.sh` again; it keeps `/etc/tk-agent.conf` and restarts a running agent. **Remove:** `sudo sh .../install.sh --uninstall` (keeps the config and `/var/lib/tk-agent`).

**Arch-based alternative, as a pacman package** (use either this or `install.sh`, not both):

```sh
cd ha-timekprnext/tk-agent/packaging
makepkg -si                                   # depends: python, python-paho-mqtt, timekpr-next (AUR)
```

`/etc/tk-agent.conf` is installed with mode 600 (it holds the MQTT password) and kept on upgrades. The optional `[remote]` section sets the host and ports of the remote-desktop links (see Presence and remote links). Kids are the timekpr users: add a kid to timekpr on a PC and it appears in HA after the next report (≤ 45 s).

## Dashboard

**Add to dashboard (recommended).** List kids (their Linux user names) in the add-on option `dashboard_kids` ("Add to dashboard"). tk-budget then creates the dashboard **Screen time** (`/screen-time`, in the sidebar) with one card per listed kid and keeps it current: new tk-budget versions update the cards on their own, and entity ids are looked up in HA's entity registry, so ids HA gave earlier versions (e.g. `screen_time_kid_a_*`) keep working. The dashboard belongs to the add-on: manual edits there are overwritten (copy a card to your own dashboard to customise it). Options:

- `dashboard_style`: `builtin` (Home Assistant's own cards) or `mushroom` (needs [Mushroom](https://github.com/piitaya/lovelace-mushroom) from HACS)
- `dashboard_language`: `en` or `de`
- `dashboard_title`: optional; default "Screen time" / "Bildschirmzeit"

A kid listed before HA knows its entities (no PC has reported yet) is skipped and added on a later check (every 5 minutes); the add-on log says which kids got a card.

To rewrite the dashboard at once, press the button **Update dashboard** (`button.tk_budget_update_dashboard`, device "tk-budget", section Configuration; it is also at the bottom of the dashboard). Saving the add-on options restarts the add-on, which updates the dashboard after about 20 s as well.

**Copy by hand.** [`docs/cards/`](docs/cards/) holds the same cards for the placeholder kid `kid-a`, one whole card element per file: `builtin-en.yaml`, `builtin-de.yaml`, `mushroom-en.yaml`, `mushroom-de.yaml`, and the kid's own card `kid-en.yaml`, `kid-de.yaml`. Replace `kid_a` / `kid-a` with your kid. They include the Family Link parts (phone chip, PC + phone limit); drop those for kids without a mapping. The files are generated from the add-on's code (`scripts/gen-cards.py`) and a test keeps them current.

What the cards show: minutes left today and which limit binds, play time left, where the kid is logged in with the running PlayTime activity and a connect link per PC, an hourglass while settings are being applied, bars only for limits that are on (weekly ones also hidden while off for this week), ±15 min for total and play time, and the settings (weekly limits as one control: on / off this week / off; Mushroom: tap cycles, hold opens the list; yellow while on).

## Playtime reserve, computer time and requests

Every kid has a **playtime reserve** in minutes that never expires (e.g. saved up for the holidays). Only two kinds of time exist: playtime and computer time (time at the PC that is not play, e.g. for school); the total limits stay as the guard around both.

**What the kid can do** (own card, e.g. in the HA companion app on their phone): pick what to ask for, the hours on a slider (0.5 to 3 h in half hours) and a reason, press **Send**, and **Withdraw** an open request. One request at a time. The choices follow `dashboard_language`:

- *Redeem playtime reserve now* / *Playtime-Reserve jetzt einlösen*: playtime today from the reserve. Refused at once if the reserve has less, or if no playtime limit is on (it would buy nothing).
- *Top up playtime reserve* / *Playtime-Reserve aufstocken*: ask for minutes onto the reserve (a reason is required), e.g. for help in the household. Expires after 7 days.
- *Raise computer time now* / *Computerzeit jetzt erhöhen*: more PC time today that is not play; raises today's total limits only, playtime limits stay. Expires at midnight like redeem.

The sensor **Request** shows what happened (pending, approved by whom, rejected, expired, or why it was not sent).

**Telegram.** Each parent in the option `parents` (name + numeric Telegram user id) gets the request from Home Assistant's own [Telegram bot integration](https://www.home-assistant.io/integrations/telegram_bot/), which must be set up with these ids as allowed chat ids. Requests to redeem or top up the reserve show its current balance. Buttons: full, ¾, ½, ¼ of the minutes (rounded to 5) or ❌. The first answer counts; all parents' messages then show who decided. With several bots in HA, set `telegram_config_entry_id`. Without parents, requests are refused.

**Parents' corner** (parents' cards): minutes, reason, **Top up** and **Deduct** (a deduction never takes the reserve below 0), the balance, the open request and the last 5 bookings.

**Rules worth knowing**

- Redeemed reserve raises playtime **and** total time by the same amount (week and today), like "Play +15".
- **Nightly return:** what was redeemed but not played by the end of the day goes back into the reserve (and out of the week's limits again).
- **Weekly rollover (Monday):** the unused rest of last week's **playtime** goes into the playtime reserve, not into the next week, so "more time than usual" stays the parents' decision. Only when the weekly playtime limit was on (not off, not off this week). Capped by the room the weekly total limit left for play.
  Example: weekly playtime 300 min, weekly total 600 min, played 250 min, 350 min computer time → 50 min into the reserve. With weekly playtime 700 min and total 600 min fully played: 0 (the total limit never allowed more).
- Computer time used on a day is given back to the week's total, so it never costs normal time; unused computer time does not carry over and never goes into the reserve.
- A Telegram notice tells the parents about each rollover above 0 min.
- **Revoke today's approval:** until midnight, an approved "raise computer time" or "redeem playtime reserve" keeps a button **↩️ Revoke** in Telegram, and the parents' card has **Revoke today** (all of today's approvals of that kid). Only the unused part is taken back, never more than is left today, so the kid never ends up below zero; redeemed reserve goes back into the reserve. Topping up the reserve is not revoked this way; use **Deduct**.

## Day unlock (optional)

So that a day does not start with gaming or too much PC: with **Day unlock needed** on, a kid gets each day only a few free PC minutes and no play until a parent unlocks the day. After the unlock everything runs as before until midnight.

- **Free minutes before unlock** (default 5, 0–120): PC time over all PCs together, not phone time. When they are used up, the kid's "When time is up" action applies, as at 0 min. No play at all before the unlock, even without a play limit.
- **Asking is automatic:** at the day's first login on any PC, the parents get in Telegram "<kid-user> logged in on <client-host> – unlock the day?" with ✅ / ❌. At most one automatic request per day (two PCs, re-logins, add-on restarts and a kid still logged in at midnight included).
- **After ❌** (or if the request expired) the kid can ask again on their card with **Unlock the day** / **Tag freischalten** (no minutes, no reason). While the day is locked, only this request can be sent; an open top-up request does not block it.
- **Unlock day** on the parents' card unlocks at once, also before any login; an open unlock request then counts as approved by "Home Assistant".
- An unlock request expires at midnight. Grants on a locked day (+15, computer time, redeemed reserve) are booked but take effect only once the day is unlocked.
- Switching it on during a day does not lock that day; the gate starts with the next day. Usage statistics and the limit settings are not touched.
- The cards show "waiting for day unlock" / "wartet auf Tagesfreigabe" and "limited by Day unlock" while the day is locked.

## Kid access with ha-rbac

The kid gets their own Home Assistant user whose only control is the request. Home Assistant alone cannot restrict a user that far; [ha-rbac](https://github.com/FezVrasta/ha-rbac) ("Access Control", HACS) can. The kid card has no templates and only state conditions, because ha-rbac refuses templates for restricted users.

1. In the tk-budget options set `kid_dashboard: true` and list the kid in `dashboard_kids`. tk-budget then also keeps the dashboard `/<kid-user>-tk-budget` (title `<kid-user>-tk-budget`, underscores in the path become `-`) with only the kid's card.
2. Install **Access Control** from HACS and follow its setup (it restarts Home Assistant).
3. Create a Home Assistant user for the kid (**not** an administrator). Log in with it in the companion app on the kid's phone.
4. In Access Control create a role "Kid" based on **Read only**.
5. Grant **read** on the kid's tk-budget device ("Screen time <kid-user>").
6. Grant **control** only on the five request entities:
   `select.tk_<kid>_request_kind`, `number.tk_<kid>_request_minutes`, `text.tk_<kid>_request_reason`, `button.tk_<kid>_request_send`, `button.tk_<kid>_request_withdraw` (`<kid>` = the Linux user name with `-` as `_`).
7. Allow only the dashboard `/<kid-user>-tk-budget` in the sidebar; deny the parents' `/screen-time`, history, logbook, energy and settings panels.
8. Assign the role to the kid's user.
9. Check as the kid: searching for "limit" finds nothing to change, opening `/screen-time` is refused, sending a request works. If a card stays empty, the **Denials** tab of Access Control shows what was refused. Also make sure the role denies services that need no entity, above all `mqtt.publish` (with it the kid could publish to tk-budget's topics directly): as the kid, calling `mqtt.publish` must be refused.

ha-rbac must stay installed and enabled; it protects Home Assistant only, not add-ons or the machine itself. Every tk-budget entity except the five above stays read-only for the kid.

## Development

Tests per package (Python ≥ 3.11, pytest):

```sh
(cd protocol && python -m pytest -q)
(cd tk-budget && python -m pytest -q)
(cd tk-agent && python -m pytest -q)
```

The add-on is built by the HA Supervisor with `tk-budget/` as Docker context, so it ships a copy of `tk_protocol` in `tk-budget/vendor/`. After changing `protocol/`, run `scripts/sync-protocol.sh` (a test fails if the copy is stale).
