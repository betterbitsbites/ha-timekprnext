# ha-timekprnext

<p align="center"><img src="docs/images/hero.svg" width="100%" alt="ha-timekprnext: screen time for Linux PCs, run from Home Assistant"></p>

Home Assistant control of [Timekpr-nExT](https://launchpad.net/timekpr-next) on Linux PCs (Ubuntu, Debian, Fedora, Arch and their derivatives), with **one shared time budget per kid across all PCs**.

- **tk-budget** (Home Assistant add-on) adds up the usage of each kid over all PCs, owns the limits (weekly and daily, total and play, PC + phone), the requests and the playtime reserve, keeps daily statistics (SQLite) and creates the HA entities (MQTT discovery) and dashboards.
- **tk-agent** (each PC, root, systemd) measures usage of every timekpr user through the `timekpra` CLI, reports it, and enforces the remaining time as timekpr's "time left today" for kids whose limit is active.
- **tk_protocol** (`protocol/`) is shared by both.

## What it does

<table>
  <tr><td width="50%"><img src="docs/images/feature-shared-budget.svg" width="100%" alt="One budget across all PCs"></td><td width="50%"><img src="docs/images/feature-playtime-computer-time.svg" width="100%" alt="Playtime and computer time limits"></td></tr>
  <tr><td width="50%"><img src="docs/images/feature-telegram.svg" width="100%" alt="Kid requests approved by parents in Telegram"></td><td width="50%"><img src="docs/images/feature-playtime-reserve.svg" width="100%" alt="Unused playtime goes into a reserve"></td></tr>
  <tr><td width="50%"><img src="docs/images/feature-day-unlock.svg" width="100%" alt="Optional day unlock by a parent"></td><td width="50%"><img src="docs/images/feature-dashboards.svg" width="100%" alt="Home Assistant dashboards and kid card"></td></tr>
</table>

## Screenshots

The dashboards the add-on creates by itself, here from a test Home Assistant with simulated data (one kid on two PCs):

<table>
  <tr>
    <th>Parents, Home Assistant cards</th>
    <th>Parents, Mushroom cards</th>
    <th>Kid (phone, works with ha-rbac)</th>
  </tr>
  <tr>
    <td valign="top"><img src="docs/images/screenshots/parents-builtin.png" width="100%" alt="Parents' dashboard with built-in Home Assistant cards"></td>
    <td valign="top"><img src="docs/images/screenshots/parents-mushroom.png" width="100%" alt="Parents' dashboard with Mushroom cards"></td>
    <td valign="top"><img src="docs/images/screenshots/kid.png" width="100%" alt="Kid's dashboard with the request slider"></td>
  </tr>
</table>

The card style **App**, the add-on's own card (phone):

<table>
  <tr>
    <th>Parents</th>
    <th>Settings sheet</th>
    <th>Kid</th>
    <th>Kid asks for more</th>
  </tr>
  <tr>
    <td valign="top"><img src="docs/images/screenshots/app-phone.png" width="100%" alt="Parents' dashboard with the app card"></td>
    <td valign="top"><img src="docs/images/screenshots/app-settings.png" width="100%" alt="The app card's settings sheet"></td>
    <td valign="top"><img src="docs/images/screenshots/app-kid.png" width="100%" alt="Kid's dashboard with the app card"></td>
    <td valign="top"><img src="docs/images/screenshots/app-kid-ask.png" width="100%" alt="The kid's request sheet"></td>
  </tr>
</table>

## Quick install

1. **Home Assistant:** run the Mosquitto broker add-on with the MQTT integration, and add an HA user `tk-agent` (not an administrator) for the PCs.
2. **Add-on:** Settings → Add-ons → Add-on store → ⋮ → Repositories → add `https://github.com/betterbitsbites/ha-timekprnext`, install **tk-budget** and start it.
3. **Each PC** (Ubuntu, Debian, Fedora, Arch and derivatives), from a parent's account with sudo:

   ```sh
   curl -fsSLO https://raw.githubusercontent.com/betterbitsbites/ha-timekprnext/main/setup-kid-pc.sh
   sudo bash setup-kid-pc.sh
   ```

   The script installs and starts Timekpr-nExT and tk-agent, asks which accounts to limit (and creates missing ones), opens timekpr's own limits so that HA governs, switches PlayTime on, asks for the MQTT connection (defaults `homeassistant.local:1883`, user `tk-agent`, password `tkagent`), tests it and ends with a checklist of what is still to do in HA. Running it again is safe. Options and the manual way: [The setup script](#the-setup-script) and [3. tk-agent on each PC](#3-tk-agent-on-each-pc). If `homeassistant.local` does not resolve on the PC (no mDNS), give Home Assistant's IP address as the broker.

4. **Arch-based PCs:** the script builds Timekpr-nExT from the AUR as the account that ran `sudo` (never as root), so start it with `sudo` from a normal account, not from a root shell.

5. **In HA:** within a minute each timekpr user shows up as an MQTT device "Screen time <kid-user>" (Settings → Devices & services → MQTT). Set **Weekly total budget** (minutes) and switch on **Weekly limit active**, or use the daily pair **Daily total limit** / **Daily limit active**. For a ready-made card, switch on **On dashboard** on the device "Screen time <kid-user> · Parents": the dashboard "Screen time" appears in the sidebar.

6. **Optional, the kid's own access** (asking for more time from their phone): switch on **Dashboard per kid** on the page **Screen time settings** (sidebar), give the kid a non-admin HA user, and restrict it with [ha-rbac](https://github.com/FezVrasta/ha-rbac) ("Access Control", HACS) so that only the five request controls (and, with the feature Play time, the three play controls) and the dashboard `/<kid-user>-tk-budget` are allowed. Without ha-rbac the kid's user could change the limits. Step by step: [Kid access with ha-rbac](#kid-access-with-ha-rbac).

Optional: Telegram requests ([step by step](#telegram-for-the-kids-requests-step-by-step)), Family Link phone time, playtime limits, day unlock and dashboards are described in [Features in detail](#features-in-detail). Upgrade notes are in [CHANGELOG.md](CHANGELOG.md).

## Behaviour worth knowing

- **Kids appear by themselves.** Every user in timekpr on any PC (`timekpra --userlist`) shows up in HA as "Screen time <user>" after its first report, parents included. The user name is the kid id, so it must be the same on every PC and match `[a-z0-9_-]+`.
- **Limits are opt-in.** Every limit has its own switch, all off by default: then nothing is limited and the agent writes nothing to timekpr; usage is still counted. A limit switched on with no minutes set allows 0 minutes. Switching the limits off releases a locked kid (time left back to the end of the day). timekpr's own limits still apply, so open them wide (the [setup script](#the-setup-script) does it; by hand: [3. tk-agent on each PC](#3-tk-agent-on-each-pc)).
- **Fail closed.** Without a fresh `remaining` the agent keeps enforcing the last one it received, minus what the PC used since; it never grants unlimited time. The last value survives a reboot without broker.
- `+15 min` / `−15 min` change only this week's and today's allowance, not the saved limits; they end with the week.
- **A grant counts from 0.** If a limit is overrun (more used than allowed), a grant that raises it (`+15`, play `+15`, computer time, redeemed reserve) first forgives the overrun, so the kid gets the full grant. Only the allowance grows; the used time in the statistics stays as reported. `−15` forgives nothing.
- Two PCs used at once drain the budget twice as fast. Overshoot is bounded by about one or two report intervals (45 s).
- timekpr ignores writes for users who are not logged in, so a kid is limited from the first report after login (≤ 45 s); until then timekpr's own settings apply.
- At midnight timekpr resets "time left" to its own daily limit; the agent writes the budget again within one interval.
- Each PC's id is its host name (lower case, first label). A timekpr user with the same name as a PC is skipped. Override with `host_id` in `/etc/tk-agent.conf` if needed.
- To remove a user from HA, delete its device there (Settings → Devices).

## Setup in detail

### 1. Broker (Mosquitto add-on)

Nothing to change in Mosquitto. Requirements: the Mosquitto broker add-on runs and the MQTT integration is set up in HA.

- **tk-budget** gets its broker login from the Supervisor automatically (`services: mqtt:need`).
- **All PCs** log in with one Home Assistant user (the Mosquitto add-on accepts HA users): HA → Settings → People → Users → Add user, user name `tk-agent`, not an administrator, "Can only log in from the local network". If HA rejects the `-`, use `tk_agent`. Put this user name and password into every PC's `/etc/tk-agent.conf`.

Without an ACL every MQTT user may read and write every topic (the add-on's default). The kid cannot use the PCs' login: `/etc/tk-agent.conf` is readable by root only. Optional hardening: activate `mosquitto/acl.example` via the Mosquitto add-on's `customize` option — first add the add-on's internal users `homeassistant` and `addons` and every existing device user with `topic readwrite #`, or they lose access.

### 2. tk-budget add-on

1. HA → Settings → Add-ons → Add-on store → ⋮ → Repositories → add `https://github.com/betterbitsbites/ha-timekprnext`.
2. Install **tk-budget** and start it. Everything you set is on the page **Screen time settings** in HA's sidebar (administrators only): a tab **General** and one tab per kid. All settings are optional; the add-on starts with the defaults. Saving reloads the add-on within a few seconds.

   | Tab | Section | What it does |
   |---|---|---|
   | General | Dashboard | Card style (`builtin`: Home Assistant's own cards, `mushroom`: needs Mushroom from HACS, `app`: the add-on's own card, see [Card style App](#card-style-app)), language `en`/`de` of the cards and the texts tk-budget publishes, title, and **Dashboard per kid** (a dashboard `/<kid-user>-tk-budget` with only the kid's card, see [Kid access with ha-rbac](#kid-access-with-ha-rbac)). See [Dashboard](#dashboard). |
   | General | Telegram | The parents who answer the kid's requests, see [Telegram for the kid's requests](#telegram-for-the-kids-requests-step-by-step). No parents = requests are refused. |
   | General | Pi-hole | Address and app password of Pi-hole v6, for [Game lock](#game-lock-block-games-in-the-network-when-time-is-up-optional). |
   | General | Play groups | Which games count as play, see [Which games count as play](#which-games-count-as-play). |
   | General | Remote links | How your devices reach the remote-desktop links, default `http://homeassistant.local:8199`, see [Presence and remote links](#presence-and-remote-links). |
   | General | Experimental | Switches for features that reach into the kid's PC, all off by default, see [Experimental features](#experimental-features). |
   | per kid | PCs | The PCs that reported the kid (read only). |
   | per kid | Phone time sensor | Phone time, see [Phone time from Google Family Link](#phone-time-from-google-family-link-optional). |
   | per kid | Game lock | What happens in the network when time is up, see [Game lock](#game-lock-block-games-in-the-network-when-time-is-up-optional). |
   | per kid | Remove kid | Deletes the kid's data, settings and entities, e.g. for a test user that will not come back. A PC that still has the user brings the kid back. |

   Kids are not entered anywhere: every timekpr user a PC reports gets its tab. The add-on's own **Configuration** tab keeps only the database path, the link port and the MQTT broker (leave the broker empty: the add-on gets the Mosquitto add-on's login by itself).

   Upgrading from 0.22.x: the first start of 0.23.0 takes the old options over to the page and removes them from the Configuration tab.
3. Start it. The log shows `using MQTT broker core-mosquitto:1883 as addons`. Once the PCs report, per user a device "Screen time <user>" appears with: the limit numbers and switches (see Limits), Remaining total, Remaining this week / today, Week left / Today left (percent), Total time today, +15 min, −15 min, Time-up action, plus the play, session and button entities described under Features in detail. The buttons that end sessions sit on a second device, "Screen time <user> · Parents", and only with the switch End sessions under [Experimental features](#experimental-features).
4. For each kid: set a limit and turn on its switch.

### 3. tk-agent on each PC

The [setup script](#the-setup-script) does all of this section in one go. The manual way:


Runs on any Linux with systemd and Python 3.10+: tested on Ubuntu 22.04 and 24.04, Debian 12, Fedora 45, Arch and Manjaro (derivatives such as Linux Mint, Pop!_OS, EndeavourOS or CachyOS are detected as their base). It needs only Python, paho-mqtt and Timekpr-nExT.

**1. Install Timekpr-nExT**

| Distribution | Command |
|---|---|
| Ubuntu, Debian, Mint | `sudo apt install timekpr-next`; on Ubuntu 26.04 the archive package (0.5.4) does not work: add the author's PPA first (`sudo add-apt-repository ppa:mjasnik/ppa`) |
| Arch, Manjaro, EndeavourOS, ... | from the AUR, e.g. `yay -S timekpr-next` or `pamac build timekpr-next` |
| Fedora | no official package; e.g. the COPR `johanh/timekpr-next` (`sudo dnf copr enable johanh/timekpr-next && sudo dnf install timekpr-next`) or [upstream](https://launchpad.net/timekpr-next) |

Make sure the timekpr service runs: `sudo systemctl enable --now timekpr`.

**2. Install tk-agent** from a [release](../../releases) archive or a clone:

```sh
git clone https://github.com/betterbitsbites/ha-timekprnext     # or unpack a release archive
sudo sh ha-timekprnext/tk-agent/packaging/install.sh
sudoedit /etc/tk-agent.conf                   # HA host + the shared HA user tk-agent (same file on every PC)
sudo systemctl enable --now tk-agent
journalctl -u tk-agent -f
```

`install.sh` installs Python and paho-mqtt with the distribution's package manager (pacman, apt or dnf), puts tk-agent into `/usr/local/lib/tk-agent` and the unit into `/etc/systemd/system`. On other distributions install `python3` and paho-mqtt yourself and run it with `--no-deps`. **Upgrade:** pull or unpack the new version and run `install.sh` again; it keeps `/etc/tk-agent.conf` and restarts a running agent. **Which version runs where:** the sensor **Agent versions** on the device "Screen time <kid-user> · Parents" (under Diagnostic) lists each PC the kid used this week or is logged in on, with its tk-agent version ("before 0.7.3" for older agents); on the PC, the agent's start line names its version: `journalctl -u tk-agent -g 'running for'` (timekpr logs several `timekpra-su` lines into the same journal per call, so `-n 20` alone may not reach it). **Remove:** `sudo sh .../install.sh --uninstall` (keeps the config and `/var/lib/tk-agent`).

**Arch-based alternative, as a pacman package** (use either this or `install.sh`, not both):

```sh
cd ha-timekprnext/tk-agent/packaging
makepkg -si                                   # depends: python, python-paho-mqtt, timekpr-next (AUR)
```

**3. Open timekpr's own limits** for every kid on every PC: the lower limit always wins, and HA should govern (values in seconds):

```sh
sudo timekpra --settimelimitweek <kid-user> 604800                                          # weekly: 7 days
sudo timekpra --settimelimitmonth <kid-user> 2678400                                        # monthly: 31 days
sudo timekpra --setalloweddays <kid-user> '1;2;3;4;5;6;7'                                   # all days allowed
sudo timekpra --settimelimits <kid-user> '86400;86400;86400;86400;86400;86400;86400'        # daily: 24 h
sudo timekpra --setplaytimeenabled <kid-user> true                                          # PlayTime, for play limits
sudo timekpra --setplaytimealloweddays <kid-user> '1;2;3;4;5;6;7'
sudo timekpra --setplaytimelimits <kid-user> '86400;86400;86400;86400;86400;86400;86400'    # PlayTime daily: 24 h
```

Leave allowed hours unrestricted unless you mean it. For play limits also set the global PlayTime switch (see [Play time](#play-time-optional)); the activity masks come from Home Assistant ([Which games count as play](#which-games-count-as-play)).

**4. Configure and start:** in `/etc/tk-agent.conf` set `[broker]` `host` (Home Assistant's IP address; `homeassistant.local` only resolves on PCs with mDNS), `username = tk-agent` and its password, then `sudo systemctl enable --now tk-agent` and check `journalctl -u tk-agent -n 20` for "MQTT connected".

`/etc/tk-agent.conf` is installed with mode 600 (it holds the MQTT password) and kept on upgrades. The optional `[remote]` section sets the host and ports of the remote-desktop links (see Presence and remote links). Kids are the timekpr users: add a kid to timekpr on a PC and it appears in HA after the next report (≤ 45 s).

### The setup script

`setup-kid-pc.sh` (in the repository root) sets up a kid's PC in one step; run it as root (`sudo bash setup-kid-pc.sh`). It installs tk-agent from the latest release (or from the checkout it is run in). Without options it asks every question, with a default for each:

| Option | Meaning |
|---|---|
| `--kid NAME` | a Linux account to limit (repeatable); asked if not given, with the last choice as the default (first run: the non-admin accounts timekpr knows) |
| `--create-kid` | create kid accounts that do not exist yet without asking |
| `--allow-admin-kid` | accept an administrator account (wheel/sudo/admin) as a kid; otherwise refused with `--yes` and asked without |
| `--minecraft`, `--no-minecraft`, `--games`, `--no-games` | ignored: which games count is set in Home Assistant ([Which games count as play](#which-games-count-as-play)) |
| `--remote` / `--no-remote` | prepare remote access for the experimental remote links (asks: RustDesk, or VNC for X11 and krdp for Plasma), or do not ask; off by default |
| `--rustdesk` | remote access with RustDesk (X11 and Wayland, no one needed at the PC; implies `--remote`) |
| `--packages` / `--no-packages` | let parents allow a kid to install programs with Discover or GNOME Software (experimental; Arch-based, Debian/Ubuntu, Fedora; see [Package management](#package-management)), or do not ask; off by default |
| `--broker HOST`, `--port N`, `--user NAME` | MQTT connection (defaults `homeassistant.local`, `1883`, `tk-agent`, or the values already in `/etc/tk-agent.conf`) |
| `--yes` | no questions, every default taken; needs `--kid` |
| `--ref TAG` | install tk-agent from this tag or branch instead of the latest release |
| `--no-test` | skip the connection test |

Passwords are never options (they would land in the shell history): `TK_MQTT_PASSWORD` sets the MQTT password (default `tkagent`, or the one already configured), `TK_KID_PASSWORD` the password of kid accounts the script creates, `TK_VNC_PASSWORD` the VNC password and `TK_RUSTDESK_PASSWORD` the RustDesk password for remote access. Example without questions:

```sh
sudo TK_MQTT_PASSWORD='<its password>' bash setup-kid-pc.sh --yes --kid <kid-user> --broker <ha-ip>
```

Worth knowing:

- **Timekpr-nExT:** from the distribution on Ubuntu/Debian (on Ubuntu and derivatives from the author's PPA `ppa:mjasnik/ppa` when the distribution's package does not work, e.g. Ubuntu 26.04; the script asks first), from the COPR `johanh/timekpr-next` on Fedora (a third-party repository; the script asks first), built from the AUR on Arch as the account that ran `sudo`.
- **The one file outside `timekpra`:** `timekpra` has no option for two global settings, so the script sets them in `/etc/timekpr/timekpr.conf` (backup `timekpr.conf.bak`) and restarts timekpr:
  - `TIMEKPR_PLAYTIME_ENABLED = True`: timekpr counts play only with this global switch on.
  - `TIMEKPR_FINAL_NOTIFICATION_TIME = 600`: with the time-up action "lock" the session stays, and timekpr repeats its critical "0 hours 0 minutes 0 seconds left" notification every 60 s by default. Desktops such as KDE Plasma keep critical notifications open until they are clicked away, so they piled up while the screen was locked. With 600 the notification first comes 10 minutes before the end and then every 10 minutes. This setting changes no other notification of timekpr, and nothing on the desktop.
- **Games** are no longer asked: which games count as PlayTime is set in Home Assistant, see [Which games count as play](#which-games-count-as-play).
- **Remote access** (only with `--remote`/`--rustdesk` or a yes to the question): it first asks whether to use **RustDesk** (default yes; `--yes` alone picks VNC/krdp). RustDesk (experimental) works on X11 and Wayland without anyone at the PC: the script installs RustDesk from the distribution's package sources if they offer 1.5.4 or later (e.g. CachyOS; updates then come with the system), otherwise the RustDesk 1.5.5 release package from GitHub (deb, rpm or Arch package, checksum-pinned; a package file with that name copied next to the script or into the current folder is used instead of the download, if its checksum matches). A RustDesk already installed is kept if it is 1.5.4 or later (before 1.5.4 it shows no screen without someone at the PC). On Arch, running the script again moves a release install to the package sources when they offer it, and removes the release package's service copy in `/etc/systemd/system` once a package brings its own: the release package's install script copies its desktop files outside pacman, and a newer package from the sources then stops system updates with "conflicting files", loads `uinput`, starts the service `rustdesk`, switches on direct IP access (port 21118, no RustDesk server involved; the port answers on every network the PC is on, guarded only by the password, so a laptop on public Wi-Fi exposes it) and DRM screen capture (`allow-drm-capture`), sets the password (`TK_RUSTDESK_PASSWORD` or asked; RustDesk takes it only on its command line, so it is visible for a moment in the PC's process list; change it later with `sudo rustdesk --password '<new-password>'`) and opens 21118/tcp if firewalld or ufw is active. x86_64 only. Without RustDesk: on X11 desktops the script installs x11vnc as the service `tk-x11vnc@0` (display `:0`, port 5900, password required, stored in `/etc/tk-x11vnc.passwd`; VNC uses only its first 8 characters) and opens ports 5900–5909/tcp if firewalld or ufw is active. On Plasma (Wayland) it installs krdp; its user and password are set in the kid's session (System Settings → Remote Desktop), the checklist says so. Then switch on **Remote connect links** under Experimental on the page **Screen time settings**.
- **Connection test:** the script logs in to the broker, starts tk-agent and waits up to two minutes for tk-budget to answer for each kid. A missing add-on is reported, not fatal; the checklist at the end names what is still to do in HA (dashboard, limits, optional Family Link, Telegram, Experimental).
- **Exit code** 0 when the PC is ready, 1 when something essential failed (listed in the summary).

## Features in detail

### Basic, advanced and experimental features

The add-on starts simple. Page **Screen time settings** → tab **General** → **Features**:

| Category | What | On |
|---|---|---|
| **Basic** | PC time per day and per week, ±15 minutes, what happens when time is up | always |
| **Advanced** | **Play time** (own limits for games, play groups), **Day unlock**, **Bonus** (account, requests, learning time), **Phone time** (Family Link), **Game lock** | switch each one on |
| **Experimental** | tools that reach into the kid's PC, see [Experimental features](#experimental-features) | switch each one on |

- A new install has the basics only. An install from before 0.25.0 keeps every advanced feature on.
- A switched-off feature has no entities in Home Assistant, no part on any dashboard, and no effect: e.g. without **Play time** timekpr gets no play limit and no play groups, without **Day unlock** no day is gated.
- After a save, the page shows the settings of the features that are on (Telegram for bonus and day unlock, play groups, Pi-hole and game lock, Family Link).
- The sections below marked "(optional)" are advanced features.

### Dashboard

**On dashboard (recommended).** Each kid has a switch **On dashboard**: on top of the dashboard "Screen time", the card **Kids** has a tile per kid that switches it with a tap and shows the tk-agent version on the kid's PCs (the same switch is on the device "Screen time <kid-user> · Parents"). New kids start with it off, so test accounts or siblings stay off the dashboard until you pick them; after that only the switch counts. tk-budget creates the dashboard **Screen time** (`/screen-time`, in the sidebar) with one card per kid whose switch is on and keeps it current; a switch change updates it at once, and a kid switched off loses its card and its kid dashboard. With every switch off the dashboard stays, without cards. new tk-budget versions update the cards on their own, and entity ids are looked up in HA's entity registry, so ids HA gave earlier versions (e.g. `screen_time_kid_a_*`) keep working. The dashboard belongs to the add-on: manual edits there are overwritten (copy a card to your own dashboard to customise it). On the page **Screen time settings**, tab **General** → **Dashboard**:

- **Card style**: Home Assistant's own cards, Mushroom (needs [Mushroom](https://github.com/piitaya/lovelace-mushroom) from HACS), or App (the add-on's own card, see [Card style App](#card-style-app))
- **Language**: English or Deutsch
- **Title**: optional; default "Screen time" / "Bildschirmzeit"

A kid switched on before HA knows its entities (no PC has reported yet) is skipped and added on a later check (every 5 minutes); the add-on log says which kids got a card.

To rewrite the dashboard at once, press the button **Update dashboard** (`button.tk_budget_update_dashboard`, device "tk-budget", section Configuration; it is also at the bottom of the dashboard). Saving on the page **Screen time settings** reloads the add-on, which updates the dashboard after about 20 s as well.

**Copy by hand.** [`docs/cards/`](docs/cards/) holds the same cards for the placeholder kid `kid-a`, one whole card element per file: `builtin-en.yaml`, `builtin-de.yaml`, `mushroom-en.yaml`, `mushroom-de.yaml`, the kid's own card `kid-en.yaml`, `kid-de.yaml`, and the card for the experimental features with every switch on, `experimental-builtin-en.yaml` etc. Replace `kid_a` / `kid-a` with your kid. They include the Family Link parts (phone chip, PC + phone limit); drop those for kids without a mapping. The files are generated from the add-on's code (`scripts/gen-cards.py`) and a test keeps them current.

What the cards show: minutes left today and which limit binds, play time left and whether it runs now ("Play running (Steam)" / "Play not running"; orange while it runs), where the kid is logged in with the running PlayTime activity, an hourglass while settings are being applied, bars only for limits that are on, each named with what its number counts ("Week · min left", icon per limit; weekly ones also hidden while off for this week), ±15 min for total and play time, and the settings (weekly limits as one control: on / off this week / off; Mushroom: tap cycles, hold opens the list; yellow while on; settings grouped as PC time, Playtime, Day unlock and Sessions; the built-in card groups them the same way). The kid's card says the PC time left once, in its status line, and has no unlabelled "used today" numbers in its header.

#### Card style App

One card per kid, made for the phone, in the look of an app: dark, orange accent, big numbers.

- **Header**: the time left today, used / today's limit, the status with the binding limit, a progress bar. The cog opens the settings.
- **Action tiles**: ±15 min, play time (sheet with ±15), reserve (sheet: minutes, reason, top up, deduct, take back today's approvals), and *Unlock day* while the day is locked or *Withdraw* while it is unlocked.
- **Request banner**: the kid's open request; a tap opens it with **Approve** and **Deny**. They decide it like a parent's Telegram answer (the requested minutes, or the day unlock), so they also work without Telegram buttons at hand. The same two buttons are on the device "Screen time <kid-user> · Parents".
- **Switches**: one tile per on/off setting, tap to switch: day unlock, weekly limit (on ↔ off; amber while off for this week), daily limit, play per week and per day, PC + phone (Family Link), game lock, package management. Only the ones whose feature is on appear.
- **PCs**: where the kid is logged in, the running game, the agent version; below each PC the active window (with the experimental option *Active window*), and a tap on it opens the sensor **Active window** with its history. The kid's other PCs follow, greyed out as "not logged in".
- **Limits**: one bar per limit that is on, with what is left.
- **Play groups**: one tile per play group, tap to count its games as play time for this kid or not.
- **This week, today by hour, last 14 days**: from Home Assistant's long-term statistics of "PC time today" (the recorder keeps them; a new installation fills them hour by hour).
- **Settings sheet**: weekly limit (on / off this week / off), minutes per week and day as −/+ steppers, the daily limit switch, PC + phone, play time, day unlock, what happens when time is up. **Save** sets them through Home Assistant, as the entities would.

Only what is switched on appears: without play time no play tiles or bars, without the reserve no reserve tile, and so on. With **Dashboard per kid** the kid's dashboard gets the same card without the parent controls: time left, PCs, limits, the charts, and **Ask for more** (a sheet with the request kinds, how long, a reason, Send and Withdraw).

The card is a single file without a build step (`tk-budget/tk_budget/web/tk-budget-card.js`). The add-on writes it to Home Assistant's config folder (`www/tk-budget/tk-budget-card.js`, which is why the add-on maps the config folder) and registers it as a dashboard resource (`/local/tk-budget/tk-budget-card.js?v=…`); a new version replaces both. If `www/` did not exist before, restart Home Assistant once so it serves `/local` (the add-on log says so). The experimental parts (remote links, screenshots, packages) stay Home Assistant cards below the kid's card.

### Limits

Each limit is a number plus a switch; a limit applies only while its switch is on (default off). The effective "Remaining total" is the smallest remaining time of all active limits.

| Limit | Number | Switch |
|---|---|---|
| Weekly (all PCs) | Weekly total budget | Weekly limit active |
| Daily (all PCs) | Daily total limit | Daily limit active |
| Daily, PC + phone (Family Link kids only) | Daily combined limit | Combined limit active |

Per limit there is a sensor "Remaining this week / today / combined" (minutes) and a percent sensor "Week left / Today left / Combined left" (state: percent of that limit left, unknown while the limit is off; attributes `remaining_min`, `limit_min`, `adjust_min` and `remaining_text`). The +15 / −15 min buttons add to this week's and today's allowance only; they do not change the saved limits.

The bars in the cards show the minutes left and, in brackets, what this week's (or today's) allowance differs from the saved limit, e.g. `810 (+30)` after two "+15" this week. That covers ±15, grants and learning time. Without a bracket, the saved limit applies unchanged. The saved limits themselves are the settings "min / week" and "min / day"; next week starts again from them.

The switch "Weekly limit off this week" lifts the weekly limit until the end of the current week (Sunday 24:00); from Monday on it binds again by itself, and the switch shows off. "Weekly limit active" stays on meanwhile, and the daily and combined limits still bind. The percent sensor "Week left" is unknown while the pause lasts. The switch "Weekly play limit off this week" does the same for the weekly play limit (the daily play limit and the total still bind).

For dashboards there is one control per weekly limit: the selects "Weekly limit" and "Weekly play limit" with the options `on`, `off this week` and `off`. They set the matching switch and pause together and show their combined state.

### Play time (optional)

A separate play budget per kid: weekly and daily play limits, each with its own number and switch (default off), plus "Play +15 / −15 min" buttons, "Play time today", "Remaining play" and the percent sensors "Play week left / Play today left". Play is capped by the total: the effective remaining play time is never more than "Remaining total".

- **PlayTime must be enabled in timekpr** for the kid, with activity masks (process names) for the games or launchers: see [Which games count as play](#which-games-count-as-play). Do not rely on the `PLAYTIME_ENABLED` flag in `timekpra --getuserinfo`; it can be stale.
- **Play counts only while a matching process runs.** A running Steam client counts as play if a mask matches it. Locked screen time counts for neither total nor play (timekpr's `TRACK_INACTIVE` off).
- **timekpr's own limits must not bind** (the lower limit always wins, HA governs): the [setup script](#the-setup-script) does it, by hand see [3. tk-agent on each PC](#3-tk-agent-on-each-pc). Allowed hours (`--setallowedhours`) are a separate restriction: HA does not lift them, so only restrict hours there on purpose. PlayTime also needs the global switch `TIMEKPR_PLAYTIME_ENABLED = True` in `/etc/timekpr/timekpr.conf` (then `systemctl restart timekpr`); the setup script sets it.
- **What is played:** the sensor "Playing" names the PlayTime activities running now on any PC (`none` if none), e.g. `Factorio, java`; its attribute `playing_by_host` has them per PC, and each `where` entry of "Presence" has `playing`. The name is the activity's description in timekpr (`mask[description]`) if it has one, else the program name. The agent looks only while timekpr counts a running activity, and matches the masks like timekpr does: against the real executable path, or, if no executable matches, against the command line (timekpr's "enhanced activity monitor"). Masks like `.*java.*` or `.*wine.*` match every Java or Wine program, not only games.
- The agent writes the remaining play time with `timekpra --setplaytimeleft`. If timekpr does not apply it (for example PlayTime is off), the agent logs one warning "PlayTime seems off" and leaves play alone, retrying every 15 minutes, on the next day and when a play limit is switched on or off.

### Which games count as play

Each kid has a switch **Play: <group>** per play group on its device. The agents set the masks of the groups that are on as the kid's PlayTime activities in timekpr, on every PC, and remove the masks of groups that are off. Masks you entered in timekpr yourself are kept.

| Group | Counts as play | Default |
|---|---|---|
| Minecraft | Minecraft while it runs (Java and Bedrock edition), not its launchers. One mask is `.*java.*`: **every Java program counts**. | on |
| Steam | Every Steam game, also Windows games through Proton, from start to end (the programs in Steam's library folders `steamapps/common`, and with the older 32-bit client Steam's `reaper`). Also Steam games started from another launcher's library (e.g. Epic's), since Steam runs them. The Steam client itself (shop, chat, library) does not count. | on |
| Windows games | Windows games through Wine or Proton from a game launcher: Epic Games Launcher, Heroic, Lutris, Bottles, and Protons in `compatibilitytools.d` (e.g. from ProtonUp-Qt). Only the launchers' own Wine/Proton counts, not the system's Wine. | on |
| Wine | Every Windows program through Wine, also Windows programs that are no games (e.g. Notepad through the system's Wine). Switch it off where Windows games is enough. | off |
| Emulators | RetroArch, Dolphin, PCSX2, PPSSPP, Ryujinx, DuckStation, mGBA, melonDS, Cemu, RPCS3, xemu | on |
| Roblox | Roblox through Sober | on |
| gamescope | everything started in gamescope | on |
| Launchers | Game launchers while they are open, also in the tray: Lunar Client, Epic Games Launcher, Heroic, Badlion, NoRisk, Prism Launcher, MultiMC, PolyMC, Feather, Modrinth, GDLauncher, CurseForge. On for a kid that should use them only in play time (with "Network open for games: only while play time runs" the launcher opens the network too). | off |

**Change or extend the groups:** **Screen time settings** (sidebar) → tab **General** → **Play groups**. Each group has:
- `name`: letters, digits, space, `_` and `-`. It is shown by the sensor "Playing".
- `masks`: timekpr process masks. Each mask shows as a chip; × removes it, the field below adds one.
- `default`: the switch state for a kid that has none yet.

After saving, new groups get their switch and removed groups lose theirs. The masks of a removed group are also removed from the PCs.

**How masks match:** timekpr compares a mask with the program's path (`/proc/<pid>/exe`), as `^mask$` and as `/mask` at the end of the path. So `.*/gamescope` and `gamescope` both match `/usr/bin/gamescope`. timekpr's "enhanced activity monitor", which would also search command lines, stays off. Masks must not contain `[`, `]` or `;`; invalid ones are skipped with a warning in the add-on log.

**Not covered:** native Linux games outside Steam (add a group for them), and browser games: block those in the network with [Game lock](#game-lock-block-games-in-the-network-when-time-is-up-optional).

The agents need 0.22.11 or later ("Update agents"); older agents leave the activities alone.

### Played without play time

A game that no play group knows runs as normal PC time. The agents look for such games: while timekpr counts no PlayTime activity for the kid and the kid's desktop session is active and unlocked, a program of the kid counts as game-like once it has, for at least 3 minutes in a row, used the graphics card for rendering or at least 20 % of one CPU core. The graphics card counts from 2 % render engine time on. Browsers, desktops and compositors, video players, terminals, the Steam client, shells and compilers are left out, also after an update replaced them while they run.

- **Binary sensor "Playing without play time"** on the device "Screen time <kid-user> · Parents": on while a PC reports such a program (it goes off at most 2 minutes after the last report). Its attribute `programs` names them with the PC, e.g. `hollow_knight.x86_64 (pc1)`. Use it in an automation for a notification.
- **List "Played without play time"** on the page **Screen time settings** → tab **General**, below Play groups: name, program path, PC, kid, last run and minutes. Rows stay 14 days after the program last ran.
  - **Add to:** tick the row, pick a group or "New group …" (with a name), then **Add selected**. The add-on adds the mask `.*/<program name>` to the group and switches "Play: <group>" on for that kid; the PCs get it on the next settings update, and the row leaves the list. A new group starts off for the other kids.
  - **Switch on Play: <group> for <kid>:** shown when a group already matches the program but is off for the kid (e.g. Wine for a Windows game).
  - **Shared runners** (`wine64-preloader`, `java`, Steam's `reaper`, `umu-run`, …) run many games under one path; a mask for them would count all of them. The row says so; switch on the matching group instead.
  - **Ignore:** hides the program for this kid on every PC; it no longer switches the sensor on.
- Only while the feature **Play time** is on. Agents before 0.26.0 report nothing, so the list stays empty there.
- Not covered: browser games (no program of their own), and releasing a single game without its group (needs timekpr's enhanced activity monitor; later).

### Game lock: block games in the network when time is up (optional)

timekpr counts play only for the processes it knows. Browser games, unlisted games and games on phones or consoles are not counted. If you block games in your network, tk-budget can switch the block for you. Examples: a pfSense rule, or a Pi-hole group assignment.

- **Network open for games** (per kid, tab of the kid → Game lock):
  - **while play time is left** (default): **locked** when the kid's play time or total time is used up, and while the day is not unlocked (see [Day unlock](#day-unlock-optional)); **unlocked** again when both are available: a new day or week, "+15 min", a bonus.
  - **only while play time runs**: locked also while the kid plays nothing. It opens while a play group counts (a game runs) and at once on **Start play time** (see [Play time on demand](#play-time-on-demand)); it closes 60 seconds after play was last seen (so about 1–2 minutes after the game ends: the PCs report about every 45 seconds), and at once on **Stop play time**. Time used up locks as before.
- **Only on these transitions.** If you change something by hand, it stays until the next transition. After an add-on start, the current state is applied once.
- If Home Assistant is not reachable, the add-on retries every 30 seconds. A failing entry does not hold up the others.
- The binary sensor **Game lock** on the parents' device shows the state, for dashboards and automations.
- The switch **Game lock active** on the same device turns it off for this kid, e.g. for a day without it: the lock lifts at once, and switched on again it follows the time as before. The kid's entries stay.

**Screen time settings** (sidebar) → the kid's tab → **Game lock** → **Add**. Each entry is of one type: switch an *entity*, call an *action*, or put devices into a *Pi-hole group*:

| Field | Meaning |
|---|---|
| Entity | A switch (any entity `homeassistant.turn_on`/`turn_off` can switch). It goes **off** when time is up: right for a rule that **allows** games. |
| On when locked | Reverses an entity: it goes **on** when time is up, for a rule or group that **blocks** games. |
| Action | Any Home Assistant action you choose, e.g. a script `script.<name>`. |
| Data | The action's data as JSON. The value `"$locked"` becomes `true` when time is up and `false` when it is back; `"$unlocked"` the other way round. |
| Pi-hole group | Pi-hole v6 without any script: the group, e.g. `block-games`; **PC the kid is logged in at** and/or **other devices of the kid** (e.g. the smartphone, several per entry). See [Pi-hole follows the kid](#pi-hole-follows-the-kid). The page offers Pi-hole's clients and groups to pick from. Needs **Pi-hole** address and app password on the tab **General**. |
| When | Entity and action only: both ways (default), only when locked or only when unlocked: run the entry only when time runs out, or only when it is back. |

A kid's entries run in their order on the page (↑ ↓ move them); an entry waits until the ones before it are done.

**Mind the direction.** A firewall rule that **allows** games must go off when time is up: that is the default for `entity`. A Pi-hole group that **blocks** games must be assigned when time is up: the type Pi-hole group does that by itself; for a switch it is **On when locked**, in an action's data `"$locked"`.

**Firewall rules need a state reset.** A changed rule applies only to new connections; a game that is already connected keeps playing. The pfSense integration has the action `pfsense.kill_states` for this. Add it right **after** the rule, with **When: only when locked**, so it runs only when time runs out. Its data names the pfSense entity and the kid PC's address (see the integration's README for the fields). If states come back because the rule is not active yet, put the switch, a short delay and `pfsense.kill_states` into one script of your own and call that instead.

Invalid entries are skipped with a warning in the add-on log. Step by step with Pi-hole: [Game lock with Pi-hole](docs/game-lock-pihole.md).

#### Play time on demand

Browser games, phone or console games and online games that need the network before they start have no process timekpr counts. For them the kid presses **Start play time** (kid's card and parents' cards; needs the feature Play time):

- Play time runs and counts at the PC where the kid is active, as if a game ran: the agent starts a small placeholder program as the kid (`/usr/local/lib/tk-agent/tk-playtime`, a copy of `sleep`; every kid gets the play activity `.*/tk-agent/tk-playtime[Play time]`). With the mode "only while play time runs", the game lock opens at once.
- **Duration** (select next to the buttons): 15, 30, 60 min or until stopped (until midnight); default 30.
- **Refused** while the day waits for the parents' unlock, without play time or PC time left, while the kid is not active at a desktop of any PC, or without play groups. A second Start while it runs changes nothing. The status ("Started play time") says why; while it runs, until when.
- **Ends** after the duration, when play time is used up (timekpr ends it like a game), at logout, after 5 minutes of locked screen, or on **Stop play time**.
- **Stop play time** also ends every game of the kid on every PC: each of the kid's processes that matches the kid's play masks (the play groups switched on for the kid), first politely, after 5 seconds by force. It helps when a game hangs in the background or in the tray. Only the program path counts here, not the command line. Mind wide masks: the Minecraft group's `.*java.*` matches every Java program of the kid.
- The sensor "Playing" names it "Play time" (German "Spielzeit") while it runs. Needs agent 0.27.0 on the PCs.

#### Pi-hole follows the kid

Pi-hole blocks by device, but a kid may log in at any PC. So Pi-hole entries follow the login:

- **Once, tab General → PCs in Pi-hole:** for every PC that reported, its Pi-hole clients (IP address, name or comment; a PC with cable and Wi-Fi has two).
- **A PC** is in the group while a locked kid with **PC the kid is logged in at** is logged in at it and using it (a locked screen does not count). A locked kid at a sibling's PC blocks that PC; a sibling at the locked kid's PC is not blocked. Two kids logged in at one PC: blocked if either is locked. Nobody there: not blocked.
- **Other devices of the kid** (smartphone, own tablet) follow the kid wherever it is. A device listed for several kids is blocked while any of them is locked.
- One decision per device and group, so entries of different kids never undo each other. Logins count after the PC's next report (about a minute); after an add-on start, also only then.
- Entity and action entries (e.g. pfSense rules) do not follow the login: they act per kid, wherever it is.
- Entries from before 0.24.0 (one Pi-hole client) count as other devices of the kid until you change them.

### Phone time from Google Family Link (optional)

1. Install the HACS integration "Google Family Link" (github.com/noiwid/HAFamilyLink) and its authentication add-on, and make sure it provides a daily screen-time sensor for the child.
2. Map the kid to that sensor: **Screen time settings** (sidebar) → the kid's tab → **Phone time sensor**: the kid's Family Link sensor with today's screen time (the field suggests HA's sensors; search `daily_screen_time`). Save.

3. Such kids get the entities "Phone time today", "Daily combined limit", "Combined limit active", "Remaining combined" and "Combined left". Phone minutes count only against the combined daily limit, not against the weekly or the PC-only daily limit. A midnight guard at 00:15 keeps yesterday's phone value from being counted for the new day.

### Playtime reserve, computer time and requests

Every kid has a **playtime reserve** in minutes that never expires (e.g. saved up for the holidays). Only two kinds of time exist: playtime and computer time (time at the PC that is not play, e.g. for school); the total limits stay as the guard around both.

**What the kid can do** (own card, e.g. in the HA companion app on their phone): pick what to ask for, the hours on a slider (0.5 to 3 h in half hours) and a reason, press **Send**, and **Withdraw** an open request. One request at a time. The choices follow the dashboard language (page **Screen time settings**):

- *Redeem playtime reserve now* / *Playtime-Reserve jetzt einlösen*: playtime today from the reserve. Refused at once if the reserve has less, or if no playtime limit is on (it would buy nothing).
- *Top up playtime reserve* / *Playtime-Reserve aufstocken*: ask for minutes onto the reserve (a reason is required), e.g. for help in the household. Expires after 7 days.
- *Raise computer time now* / *Computerzeit jetzt erhöhen*: more PC time today that is not play; raises today's total limits only, playtime limits stay. Expires at midnight like redeem.

The sensor **Request** shows what happened (pending, approved by whom, rejected, expired, or why it was not sent).

**Telegram.** Each parent on the page **Screen time settings** (tab **General** → **Telegram**: name + numeric Telegram user id) gets the request from Home Assistant's own [Telegram bot integration](https://www.home-assistant.io/integrations/telegram_bot/), which must be set up with these ids as allowed chat ids; setup step by step: [Telegram for the kid's requests](#telegram-for-the-kids-requests-step-by-step). Requests to redeem or top up the reserve show its current balance. Buttons: full, ¾, ½, ¼ of the minutes (rounded to 5) or ❌. The first answer counts; all parents' messages then show who decided. With several bots in HA, set the bot's config entry id there. Without parents, requests are refused.

**Parents' corner** (parents' cards): minutes, reason, **Top up** and **Deduct** (a deduction never takes the reserve below 0), the balance, the open request and the last 5 bookings.

**Rules worth knowing**

- Redeemed reserve raises playtime **and** total time by the same amount (week and today), like "Play +15".
- **Nightly return:** what was redeemed but not played by the end of the day goes back into the reserve (and out of the week's limits again).
- **Weekly rollover (Monday):** the unused rest of last week's **playtime** goes into the playtime reserve, not into the next week, so "more time than usual" stays the parents' decision. Only when the weekly playtime limit was on (not off, not off this week). Capped by the room the weekly total limit left for play.
  Example: weekly playtime 300 min, weekly total 600 min, played 250 min, 350 min computer time → 50 min into the reserve. With weekly playtime 700 min and total 600 min fully played: 0 (the total limit never allowed more).
- Computer time used on a day is given back to the week's total, so it never costs normal time; unused computer time does not carry over and never goes into the reserve.
- A Telegram notice tells the parents about each rollover above 0 min.
- **Revoke today's approval:** until midnight, an approved "raise computer time" or "redeem playtime reserve" keeps a button **↩️ Revoke** in Telegram, and the parents' card has **Revoke today** (all of today's approvals of that kid). Only the unused part is taken back, never more than is left today, so the kid never ends up below zero; redeemed reserve goes back into the reserve. Topping up the reserve is not revoked this way; use **Deduct**.

### Telegram for the kid's requests (step by step)

The kid's requests (more computer time, redeem or top up the playtime reserve, unlock the day) go to the parents in Telegram, with buttons to answer. tk-budget sends them through Home Assistant's own Telegram bot integration, so you need your own bot once. About 15 minutes.

**1. Create a bot** (in the Telegram app, on your phone or PC)

1. Search for **@BotFather** (the official one, with the blue check mark) and open the chat.
2. Send `/newbot`.
3. Send a display name, e.g. `Screen time`.
4. Send a user name for the bot; it must end in `bot`, e.g. `screen_time_example_bot`.
5. BotFather answers with the **token**, a line like `123456789:AAF...`. Keep it secret: whoever has it controls the bot.

**2. Find each parent's numeric Telegram id**

Each parent opens **@userinfobot** in Telegram and sends `/start`; it answers with the id, a number like `123456789`. Note it down per parent.

**3. Each parent starts the bot**

Each parent searches for the bot's user name from step 1.4, opens the chat and presses **Start** (or sends `/start`). A bot may only write to people who started it.

**4. Add the Telegram bot integration in Home Assistant**

1. Settings → Devices & services → **Add integration** → **Telegram bot**.
2. Platform: choose **Polling**. (*Broadcast* can only send: the answer buttons would not reach tk-budget. *Webhooks* also works but needs Home Assistant reachable from the internet.)
3. API key: paste the token from step 1.5. Finish the dialog.
4. Open the new Telegram bot entry (Settings → Devices & services → Telegram bot) and **add an allowed chat ID** for every parent: the numbers from step 2. Messages and button presses from other chats are ignored.

**5. Test from Home Assistant**

Developer tools → Actions → YAML mode, put in the whole action and press **Perform action**:

```yaml
action: telegram_bot.send_message
data:
  chat_id: 123456789
  message: Test from Home Assistant
```

Use the id of one parent instead of `123456789`. The message must arrive in that parent's chat with the bot. With several Telegram bots in HA, add `config_entry_id:` (see step 6). An error "Please specify at least 1 notify entity" means `target:` was used; current Home Assistant needs `chat_id:`.

**6. Enter the parents in tk-budget**

**Screen time settings** (sidebar) → tab **General** → **Telegram**:

- Parents → **Add**, once per parent: *Name* = how the parent appears in the messages ("✅ 30 min approved by Parent A"), *Telegram user id* = the number from step 2.
- **Bot config entry id**: leave empty if this is your only Telegram bot in Home Assistant. With several bots: the entry id of the one to use. Find it in Developer tools → Template with `{{ config_entry_id('notify.<an entity of that bot>') }}` (any entity of the bot works).

Save; the add-on reloads and logs `Telegram: requests go to Parent A, Parent B`.

**7. Try it.** On the kid's card pick a request, set the hours, press **Send**. Every parent gets the message with the buttons ✅ full / ¾ / ½ / ¼ and ❌; the first answer counts, and all parents' messages then show who decided.

If nothing arrives: the add-on log names the problem (e.g. "Telegram disabled", a refused action); check that each parent pressed Start (step 3) and is an allowed chat ID (step 4.4), and that the integration uses Polling.

### Day unlock (optional)

So that a day does not start with gaming or too much PC: with **Day unlock needed** on, a kid gets each day only a few free PC minutes and no play until a parent unlocks the day. After the unlock everything runs as before until midnight.

- **Free minutes before unlock** (default 5, 0–120): PC time over all PCs together, not phone time. When they are used up, the kid's "When time is up" action applies, as at 0 min. No play at all before the unlock, even without a play limit.
- **Asking is automatic:** at the day's first login on any PC, the parents get in Telegram "<kid-user> logged in on <client-host> – unlock the day?" with ✅ / ❌. At most one automatic request per day (two PCs, re-logins, add-on restarts and a kid still logged in at midnight included).
- **After ❌** (or if the request expired) the kid can ask again on their card with **Unlock the day** / **Tag freischalten** (no minutes, no reason). While the day is locked, only this request can be sent; an open top-up request does not block it.
- **Unlock day** on the parents' card unlocks at once, also before any login; an open unlock request then counts as approved by "Home Assistant".
- **Withdraw day unlock** (`button.tk_<kid>_relock_day`, on the parents' card while the day is unlocked) locks today again. The kid gets **2 more minutes** to save and log out, games included: neither timekpr nor the game lock stops a game during them. Then the "When time is up" action applies, play and the game lock are on again. The kid's card shows "day unlock withdrawn by …"; the kid asks again with **Unlock the day** (the automatic request at login stays once a day).
- An unlock request expires at midnight. Grants on a locked day (+15, computer time, redeemed reserve) are booked but take effect only once the day is unlocked.
- Switching it on during a day does not lock that day; the gate starts with the next day. Usage statistics and the limit settings are not touched.
- The cards show "waiting for day unlock" / "wartet auf Tagesfreigabe" and "limited by Day unlock" while the day is locked.

### Sessions

The sensor "Sessions" shows how many login sessions the kid has across all PCs (only `Class=user` sessions count, sessions already closing do not; the attributes list `locked` and `by_host`; a PC that is offline counts 0). With the experimental switch **End sessions** on, two buttons in the card "Experimental" act on all PCs of the kid:

- **End inactive sessions** ends sessions that are locked or not the active one.
- **Log out everywhere** terminates all sessions of the kid (`loginctl terminate-user`).

Agents run an action as soon as the message arrives; only the session count refreshes on the next report (≤ 45 s). They ignore actions older than 2 minutes, so a PC that was offline does not log the kid out later. This needs the HA host and the PCs within 2 minutes of each other and in the same timezone: keep their clocks synced (NTP).

### Presence and remote links

The sensor "Presence" says where the kid is logged in, e.g. `pc1: active (Wayland) · pc2: locked (X11)` (or `not logged in`). Its attribute `where` is a list with one entry per PC where the kid has a session: `host`, `state` (`active`, `locked`, ...; `none` from old agents), `kind` (`wayland`, `x11`, `tty`; `none` from old agents), `connect` (the remote-desktop URL) and `link` (`<link_base_url>/connect/<kid>/<host>`, e.g. `http://homeassistant.local:8199/connect/kid-a/pc1`; empty without a URL). `connect` and `link` are filled only with the experimental switch **Remote connect links** on; the card "Experimental" then shows a connect link per PC, and without it the redirect server answers every link with a 404.

- **The agent reports the connect URL** from `[remote]` in `/etc/tk-agent.conf`: while RustDesk's direct access answers on the PC (`rustdesk_port`, default 21118, checked at every report), every desktop session gets `rustdesk://connect/<host>:<rustdesk_port>`; it switches back by itself when RustDesk is gone. Otherwise Wayland sessions get `rdp://<kid>@<host>:<rdp_port>`, X11 sessions `vnc://<host>:<vnc_base_port + display number>` (display `:1` is port 5901 with the default base 5900). `host` defaults to the PC's host name; set a host name or an IPv4 address (not IPv6) your PC can reach. Defaults: `rdp_port = 3389`, `vnc_base_port = 5900`.
- **The PC must offer the service.** For Wayland (Plasma) `krdp` has to be set up in the kid's own Plasma session; for X11 a VNC server per display (display number + base port). RustDesk needs direct IP access on and a permanent password. The agent only reports the URL; the [setup script](#the-setup-script) with `--remote` sets up RustDesk, or x11vnc (X11) and krdp (Plasma).
- **Your Linux desktop needs a handler for `rdp://` and `vnc://`**: KRDC or Remmina; for `rustdesk://` the RustDesk app (it asks for the password the first time and can remember it). The password is never part of the link.
- **Why a redirect?** HA's markdown card drops `rdp://`, `vnc://` and `rustdesk://` links, so the card links to `<link address>/connect/<kid>/<host>` (default `http://homeassistant.local:8199/...`) and tk-budget answers with a 302 to the current connect URL. On the HA host the links use port 8199 (8099 is often taken by other add-ons). Inside the add-on the option `link_port` stays at 8099; to use another port on the HA host, change the host-side port in the add-on's Network settings and in **Remote links** on the page **Screen time settings**.
- **Port 8199 has no authentication and is for the LAN only.** It serves nothing but redirects to `rdp://`, `vnc://` and `rustdesk://` URLs (everything else is a 404); the redirect itself does not log anybody in. If the port cannot be bound, the add-on logs an error ("remote links disabled") and runs on without links.

### Experimental features

Some tools reach further into the kid's PC than the time budget does. They sit in the part **Experimental** of the section **Features** on the tab **General** on the page **Screen time settings**, each switch **off** by default. Off means the feature is not visible anywhere: no entities, no links, and tk-budget refuses the action. Switched on, it appears in its own card **"Experimental · <kid>"** on the parents' dashboard, right after the kid's card; the kid's own card and dashboard never show it.

| Switch | Key | What it does |
|---|---|---|
| Remote connect links | `remote_connect` | A link per PC to open the kid's desktop (RustDesk while it runs there, else RDP/VNC), see [Presence and remote links](#presence-and-remote-links). |
| End sessions | `end_sessions` | Buttons "End inactive sessions" and "Log out everywhere", see [Sessions](#sessions). |
| Screenshot on demand | `screenshot` | One picture of the kid's screen per button press, see [Screenshots](#screenshots). Needs tk-agent 0.6.0 on the PC. |
| Tell the kid about a screenshot | `screenshot_notify_kid` | On by default: the kid gets a desktop notification after each screenshot. |
| Active window | `window_title` | Sensor "Active window": title and program of the window the kid has in front, see [Active window](#active-window). Needs tk-agent 0.22.12 on the PC. |
| Message to the kid | `messages` | Field "Message" and button "Send message": the text pops up on the kid's desktop, see [Message to the kid](#message-to-the-kid). Needs tk-agent 0.22.16 on the PC. |
| Package management | `package_manager` | Switch "Package management" with a duration: the kid may install, remove and update programs with Discover or GNOME Software (on Arch also the CachyOS Package Installer), see [Package management](#package-management). Needs `setup-kid-pc.sh --packages` and tk-agent 0.22.17 on the PC. |
| Update agents remotely | `remote_update` | Button "Update agents" in the card "Kids" on the parents' dashboard, see [Remote agent update](#remote-agent-update). Needs tk-agent 0.22.6 on the PC. |

The buttons and the screenshot belong to the HA device **"Screen time <kid> · Parents"**, not to "Screen time <kid>", so a kid with [read access via ha-rbac](#kid-access-with-ha-rbac) cannot see or press them. Entity ids keep their names (`button.tk_<kid>_logout`, ...); "experimental" is only the stage of a feature, so nothing has to be renamed when one becomes a regular feature.

#### Screenshots

Pick the PC under **Screenshot of** and press **Take screenshot** on the card "Experimental · <kid>": within a few seconds the picture appears below, and the status line says which PC and when (`pc1 · 14:32`), or why not (`pc1: screen locked`, `pc1: not logged in`, `pc1: no answer`). One picture per press, at most one every 10 seconds, at most 1280 pixels wide.

- **No question to the kid:** the picture is taken without a dialog. With **Tell the kid about a screenshot** on (the default) the kid gets a desktop notification "A parent took a screenshot of your screen." afterwards.
- **Nothing is kept:** the picture travels over MQTT without being retained, the PC deletes it right away, the add-on never writes it to disk; Home Assistant shows the last one until the next picture or a restart. There is no history.
- **Locked screens are not captured** (the picture would only show the lock screen), nor a session the kid switched away from.

| Desktop | Screenshot | Tool (installed by `install.sh`) |
|---|---|---|
| KDE Plasma (Wayland and X11) | yes, verified | spectacle |
| other X11 desktops (Openbox, Xfce, ...) | yes | ImageMagick `import` |
| wlroots (Sway, Hyprland) | yes, not verified | grim |
| GNOME on Wayland | no (GNOME only allows it with a confirmation dialog) | — |

The agent runs the tool as the kid in the kid's session, never as root on the kid's display. Update the agent on each PC (`setup-kid-pc.sh` or `install.sh` again); `install.sh` adds ImageMagick, `notify-send` and the desktop's capture tool.

#### Active window

The sensor **Active window** (`sensor.tk_<kid>_active_window`, on the parents' device) shows the title of the window the kid has in front, e.g. `Krunker.io – Mozilla Firefox`, or `none`. Its attributes say which program (`app`, e.g. `firefox`), on which PC (`host`), and the window on every PC the kid uses (`by_host`). The card "Experimental · <kid>" shows it with the time of the last change.

- **When it is read:** about every 45 s, only while the kid's session is active and unlocked. With several PCs in use, the sensor shows the first PC by name that reports a window.
- **What it is for:** seeing what a kid does, e.g. a browser game, which PlayTime does not count. Titles can show private things (chat names, searches, document names): only switch it on if the kids know.
- **Nothing is kept by the add-on:** the title travels with the sessions report; Home Assistant's history records the sensor like any other (exclude it in the `recorder` settings if you do not want that).
- **The title is what the kid's desktop says:** a program can name its window anything.

| Desktop | Active window | How |
|---|---|---|
| KDE Plasma (Wayland and X11) | yes | a small KWin script over the session bus; its answer comes back through the journal |
| other X11 desktops (Openbox, Xfce, ...) | yes, not verified | `xprop` (installed by `install.sh`) |
| GNOME on Wayland, wlroots (Sway, Hyprland) | no | — |

#### Message to the kid

Type a short text into **Message** on the card "Experimental · <kid>" (at most 255 characters, e.g. "Dinner in 10 minutes") and press **Send message**. On every PC where the kid is logged in with a desktop, it pops up as a critical notification "Message from your parents". The status line says where it went (`sent to pc1 · 17:40`) or why not (`not logged in · 17:40`, `empty message`). The text stays in the field for the next time.

- **For information only:** nothing reports back whether the kid saw it. The status says where it was sent, not that it arrived.
- **How long it stays:** critical notifications stay until clicked away on KDE Plasma, GNOME, Cinnamon, Xfce and with mako, dunst or swaync; other notification services may let them expire.
- **When it does not show:** without a notification service (a bare window manager such as i3), in games running in gamescope (Steam Big Picture), with "Do not disturb" on (then it only lands in the notification list), and on PCs that are off. Over a fullscreen game it usually shows on Wayland desktops, but not always on X11. A locked screen shows it after unlocking, if the desktop keeps it.
- **Not sent later:** a kid who is not logged in does not get the message when they log in.

The agent runs `notify-send` as the kid in the kid's session, like the screenshot notification; `install.sh` installs it.

#### Package management

Lets a kid install, remove and update programs for a while, e.g. one afternoon with a parent around, without making them an administrator. The kid uses **KDE Discover** or **GNOME Software** (repository packages and Flatpaks from Flathub), on Arch also the **CachyOS Package Installer**, and confirms with their own password.

1. **On the PC, once:** run `sudo bash setup-kid-pc.sh --packages` (Arch-based, Debian/Ubuntu and Fedora). It creates the group `tk-pkg` and installs:
   - **a polkit rule** (`/etc/polkit-1/rules.d/40-tk-pkg.rules`): members of `tk-pkg` may install, remove and update software from the configured sources (PackageKit, Flatpak, CachyOS Package Installer), at the PC only;
   - **a protection for the parental controls,** so that no transaction removes them:

     | Distribution | File | Protects |
     |---|---|---|
     | Arch-based | pacman hook `/etc/pacman.d/hooks/00-tk-protect.hook` | `timekpr-next`, `tk-agent`, `python-paho-mqtt`, `polkit`, `sudo` |
     | Debian, Ubuntu | apt hook `/etc/apt/apt.conf.d/50tk-protect` (runs `/usr/local/lib/ha-timekprnext/apt-protect`) | `timekpr-next`, `python3-paho-mqtt`, `polkitd`, `pkexec`, `policykit-1`, `sudo` |
     | Fedora | `/etc/dnf/protected.d/tk-protect.conf` | `timekpr-next`, `python3-paho-mqtt`, `polkit`, `sudo` |

     tk-agent itself is a package only on Arch; elsewhere `install.sh` puts it in place outside the package manager.

   Verified on CachyOS. **Debian/Ubuntu and Fedora are not tested on a real PC yet**: check once that removing `timekpr-next` in Discover or GNOME Software is refused.
2. **In Home Assistant:** switch on **Package management** (`package_manager`) under Experimental. The card "Experimental · <kid>" then has a switch **Package management**, a **Duration** (1 h, 2 h, 4 h, until midnight, unlimited) and a status line (`allowed until 18:00`, `off`, `pc2: not set up`).

**How it works:**
- **Switching on** adds the kid to `tk-pkg` on every PC within about a minute; at the end the kid is taken out again.
- **The end is enforced on the PC itself,** also without Home Assistant. After a restart, the agent takes the kid out until it has heard from the add-on.
- **Changing the duration while it is on** restarts it from now.

**What stays forbidden:**
- local or unsigned package files (a downloaded `.deb` or `.rpm`, Flatpak bundles) and the AUR, because they can run any code as root;
- new package sources and signing keys;
- **Snap** (Ubuntu App Center): snapd's one permission also installs local snaps, whose install hooks can run as root, so a kid could take over the PC;
- **pamac** (Manjaro): its one permission also installs self-built packages; on Manjaro the kid uses Discover;
- replacing conflicting packages and ranking the mirrors (CachyOS Package Installer);
- the package manager on the command line (no sudo);
- removing the parental controls.

Flatpaks installed only for the kid's own account (`flatpak install --user`) need no permission at all; this switch cannot stop them.

Anyone who may install packages can still change a lot on the PC. Only switch it on when you trust the kid with it.

**To remove timekpr on purpose,** an administrator first deletes the protection file from the table above, e.g. `sudo rm /etc/pacman.d/hooks/00-tk-protect.hook`.

#### Remote agent update

Add-on and agent share one version, which is also the release tag (since 0.22.6). With **Update agents remotely** on, the card "Kids" on top of the parents' dashboard gets a button **Update agents** and a line **Agent update** with the state per PC.

- **What a press does:** after a confirmation, every PC that is on and whose agent runs another version than the add-on is asked to install release `v<add-on version>`. The agent downloads that release's source archive from GitHub over HTTPS and runs its `install.sh` (as root, outside the agent's own service), which keeps `/etc/tk-agent.conf` and restarts the agent. Within a minute or two the PC reports the new version.
- **States per PC:** `0.22.6 → 0.22.7` (older, not asked yet), asked, installing, up to date, failed (with the reason, e.g. no internet), skipped (e.g. installed with `makepkg`: update those with `makepkg -si`).
- **Not reached:** PCs that are off (press again later), and agents before 0.22.6, which do not understand the request; run `setup-kid-pc.sh` there once. Agents before 0.7.3 show "before 0.7.3: run setup-kid-pc.sh".
- **Trust:** the code comes from this repository's release on GitHub, as with `setup-kid-pc.sh`; the PC needs internet. Only clients with the MQTT credentials can ask for an update, and only to a release tag.

### Apply feedback (hourglass)

After you change anything as a parent (limits, switches, the time-up action, the ±15 min buttons; each input bumps the revision), the agent wakes at once and applies it (no waiting for the next 45 s interval), then acknowledges the revision it applied. The binary sensor "Applying" is on until every PC that matters has acknowledged:

- It waits only for PCs that are online, where the kid is logged in, and whose agent has acknowledged before (agent 0.3.0 or later). PCs with an older agent, PCs without a session and offline PCs are not waited for.
- At most 120 s after the change (in practice up to about 150 s, as the check runs every 30 s); then it goes off and the add-on log says on which PCs the revision was not applied.
- It works from the first change on, once a PC with agent 0.3.0 has received a remaining value and the kid is logged in there. A PC where the kid only has a text or ssh session that timekpr does not track may not acknowledge; the hourglass then ends after the 120 s timeout.
- The dashboard cards show an hourglass while it is on.

### Kid access with ha-rbac

The kid gets their own Home Assistant user whose only control is the request. Home Assistant alone cannot restrict a user that far; [ha-rbac](https://github.com/FezVrasta/ha-rbac) ("Access Control", HACS) can. The kid card has no templates and only state conditions, because ha-rbac refuses templates for restricted users.

1. On the page **Screen time settings** switch on **Dashboard per kid** (tab **General**), and switch on **On dashboard** for the kid. tk-budget then also keeps the dashboard `/<kid-user>-tk-budget` (title "Screen time <kid-user>" or "Bildschirmzeit <kid-user>", underscores in the path become `-`) with only the kid's card.
2. Install **Access Control** from HACS and follow its setup (it restarts Home Assistant).
3. Create a Home Assistant user for the kid (**not** an administrator). Log in with it in the companion app on the kid's phone.
4. In Access Control create a role "Kid" based on **Read only**.
5. Grant **read** on the kid's tk-budget device ("Screen time <kid-user>"). Do **not** grant the device "Screen time <kid-user> · Parents": it holds the session buttons (and later the screenshots).
6. Grant **control** only on the five request entities:
   `select.tk_<kid>_request_kind`, `number.tk_<kid>_request_minutes`, `text.tk_<kid>_request_reason`, `button.tk_<kid>_request_send`, `button.tk_<kid>_request_withdraw` (`<kid>` = the Linux user name with `-` as `_`), and, with the feature Play time, on the three play controls `button.tk_<kid>_play_start`, `button.tk_<kid>_play_stop`, `select.tk_<kid>_play_duration`.
7. Allow only the dashboard `/<kid-user>-tk-budget` in the sidebar; deny the parents' `/screen-time`, history, logbook, energy and settings panels.
8. Assign the role to the kid's user.
9. Check as the kid: searching for "limit" finds nothing to change, opening `/screen-time` is refused, sending a request works. If a card stays empty, the **Denials** tab of Access Control shows what was refused. Also make sure the role denies services that need no entity, above all `mqtt.publish` (with it the kid could publish to tk-budget's topics directly): as the kid, calling `mqtt.publish` must be refused.

With the card style App the kid's card is the add-on's own card; it needs the same five entities, plus read access to the statistics for the charts (if ha-rbac refuses them, the charts stay empty and the rest works).

ha-rbac must stay installed and enabled; it protects Home Assistant only, not add-ons or the machine itself. Every tk-budget entity except the ones above stays read-only for the kid.

## Development

Design notes and plans: `docs/superpowers/specs/` and `docs/superpowers/plans/` (the first design: `2026-11-16-timekpr-ha-design.md`); timekpr findings: `spike/RESULTS.md`.

Tests per package (Python ≥ 3.10, pytest):

```sh
(cd protocol && python -m pytest -q)
(cd tk-budget && python -m pytest -q)
(cd tk-agent && python -m pytest -q)
```

The add-on is built by the HA Supervisor with `tk-budget/` as Docker context, so it ships a copy of `tk_protocol` in `tk-budget/vendor/`. After changing `protocol/`, run `scripts/sync-protocol.sh` (a test fails if the copy is stale).

Pictures in the README: `scripts/gen-readme-images.py` draws the feature tiles (`docs/images/*.svg`); `scripts/readme-screenshots.py` takes the dashboard screenshots (`docs/images/screenshots/`) from a throwaway Home Assistant in Docker with simulated data (needs docker, ImageMagick and Chromium):

```sh
uv run --with paho-mqtt --with websocket-client --with requests --with playwright scripts/readme-screenshots.py
```
