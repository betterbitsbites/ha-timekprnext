# Changelog

Upgrade notes, newest first. tk-budget is the Home Assistant add-on, tk-agent runs on each PC (update it as in the README's install section).

## 0.27.6 (add-on and tk-agent)

**App card: the game beside Stop.** While a game makes play time run (not Start play time), the row beside **Stop play time** shows what plays ("playing Steam") instead of "not started".

**tk-agent reads timekpr once per report** while play time on demand runs (it read the play activities twice). Updating the agents is optional.

## 0.27.5 (add-on; tk-agent only the version)

**Start play time right after Stop works.** Pressed within 15 seconds after **Stop play time**, the new play time counted as "not started" after 2 minutes, and with "Network open for games: only while play time runs" the network closed although play time ran.

**"Until stopped" on the night of a clock change** now runs until midnight; before, the PC ended it an hour too late or too early.

The README's screenshots show Start and Stop play time.

## 0.27.4 (add-on; tk-agent only the version)

**New play group Windows games (on by default).** It counts Windows games through Wine or Proton from a game launcher: the Epic Games Launcher (measured), Heroic, Lutris, Bottles and Protons in `compatibilitytools.d` (by their usual folders). The system's Wine does not count here, so Notepad and other Windows programs are no play time. The group Wine (every Windows program) stays as it is: switch **Play: Wine** off for a kid where Windows games is enough. The update adds the group once to the stored play groups; if you remove it, it stays removed.

## 0.27.3 (add-on; tk-agent only the version)

**Launchers no longer count as play time; new play group Launchers.** The play group Minecraft now counts Minecraft only while it runs, no longer an open launcher (Lunar Client often stays in the tray); Lunar's game is matched by its own Java (`.*/.lunarclient/jre/.*/bin/java`). The launchers (Lunar Client, Epic Games Launcher, Heroic, Badlion, NoRisk, Prism Launcher, MultiMC, PolyMC, Feather, Modrinth, GDLauncher, CurseForge) are the new group **Launchers**, off by default: switch **Play: Launchers** on for a kid whose open launchers should count. At the update a Minecraft group with the default masks is split in two; a changed one keeps its masks, only `.*(L|l)unar.*` becomes the Lunar Java mask.

## 0.27.2 (add-on; tk-agent only the version)

**Stop play time asks first.** All cards ask "Stop play time? All games on all PCs are closed; unsaved progress is lost." before stopping. The app card has it with the add-on update; the built-in, Mushroom and kid cards in existing dashboards get it when you add them again with "Add to dashboard" (or copy the YAML from `docs/cards/`).

## 0.27.1 (setup script and tk-agent; add-on only the version)

**Ubuntu 26.04: a broken Timekpr-nExT is no longer reported as OK.** Ubuntu 26.04's own `timekpr-next` 0.5.4 does not work (empty launchers, crash with Python 3.14). `setup-kid-pc.sh` now checks that `timekpra` works and that the timekpr service is still running a few seconds after the start. On Ubuntu and its derivatives it offers the PPA of the Timekpr-nExT author (`ppa:mjasnik/ppa`) when the distribution's package does not work. If a PC already has the broken package: run `setup-kid-pc.sh` again.

**No ERROR at boot.** When tk-agent starts before timekpr, it logs one warning "timekpr is not ready yet" instead of an error on every boot.

## 0.27.0 (add-on and tk-agent)

**Play time on demand.** Buttons **Start play time** and **Stop play time** and a select **Play duration** (15/30/60 min, until stopped) on the kid's card and the parents' cards, with the status **Started play time**. Start makes play time run at the PC where the kid is active, without a game (for browser, phone or console games); it is refused while the day waits for the unlock, without play time left, or when the kid is not active at any PC. It ends after the duration, when play time is used up, at logout or after 5 minutes of locked screen. **Stop also ends every game of the kid** on every PC (each process matching a play mask), also one hanging in the background. With ha-rbac, grant the kid control of `button.tk_<kid>_play_start`, `button.tk_<kid>_play_stop` and `select.tk_<kid>_play_duration`.

**Game lock: open only while play time runs.** New per-kid setting on the page Screen time settings → kid's tab → Game lock: **Network open for games** "while play time is left" (as before, default) or "only while play time runs". With the second, Pi-hole groups and the other game lock entries lock whenever the kid plays nothing (60 seconds after the last play), open at once on Start play time and close at once on Stop.

Update the agent on every PC (`setup-kid-pc.sh` again, or "Update agents"); older agents ignore Start and Stop.

## 0.26.1 (add-on; tk-agent only the version)

**Steam games count again with the 64-bit Steam client.** The new client starts games without `reaper`, so 0.26.0's mask still missed them. The group Steam now also counts every program in Steam's library folder: `.*/(ubuntu12_32/reaper|steamapps/common/.*)`. That is every Steam game, native or through Proton, on any library drive and with Flatpak Steam; the Steam client itself (shop, chat, library) still does not count. The masks of 0.26.0 and before are replaced on start, and the settings page now shows the new mask. No action needed; the agents need no update.

## 0.26.0 (add-on and tk-agent)

**Played without play time.** The agents report programs that look like a game (graphics card or at least 20 % of a CPU core, for at least 3 minutes) while play time does not run for the kid. The add-on shows them:

- binary sensor **Playing without play time** on the parents' device, attribute `programs`;
- list **Played without play time** on the page Screen time settings → General: add a program to a play group (an existing one or a new one), switch on the group that already matches it, or ignore it. Rows stay 14 days.

Only while the feature Play time is on. Update the agent on every PC (`setup-kid-pc.sh` again, or "Update agents"); older agents report nothing.

**Play time running, at a glance.** Every card says whether play time runs now: the status line ends with "🎮 Play running (Steam) · 49 min" or "Play not running · 49 min" (new state key and status attribute `status_play`; `status_detail` includes it). The app card shows it as a line of its own with an orange dot while play runs; the built-in and the kid's card name it in the heading badge ("Play running: Steam"), Mushroom in its chip. It follows the sensor "Playing", so it lags up to 45 seconds.

**Steam's 64-bit client.** Since 2026 Steam starts games through `steamrt64/reaper`; the group Steam only knew `ubuntu12_32/reaper`, so no Steam game counted on PCs with the new client. The default mask is now `.*/(ubuntu12_32|steamrt64)/reaper`, and the old mask is replaced on start where it still stands in the options. No action needed.

**Masks as chips.** In the play group editor each mask is a chip; × removes it, a field adds one. The stored form (`;`-separated) is unchanged.

## 0.25.3 (add-on and tk-agent)

**Screenshot failures say why (agent).** When the capture tool fails, the agent's log warning now ends with the first line of the tool's error output, e.g. `the capture tool wrote no picture: spectacle: symbol lookup error: …` (a Spectacle that does not fit the installed Qt after a partial system update; `pacman -Syu` fixes it).

**"Family Link" is now "Phone time sensor"** on the page Screen time settings (kid's tab; German "Handyzeit-Sensor"). The field takes any sensor with today's phone screen time in minutes, not only Google Family Link's. Nothing else changes; the stored mapping stays.

## 0.25.2 (add-on; tk-agent only the version)

**App card: switches, play groups, active window.**

- **Switches:** a tile for each on/off setting, tap to switch: day unlock, weekly limit, daily limit, play per week and per day, PC + phone, game lock, package management.
- **Play groups:** one tile per group, above the week.
- **PCs:** the active window below each PC; a tap opens its history. The kid's other PCs are listed as "not logged in".
- **Request banner:** only while a request is open; an outcome such as "Day unlock withdrawn" no longer shows as a request.
- The action tiles stay in one row on a phone.

**New switch "Game lock active"** on the device "Screen time <kid-user> · Parents": off, the game lock lifts for this kid and stays off; on, it follows the time again.

## 0.25.1 (add-on; tk-agent only the version)

**Fixes saving the tab General on the page Screen time settings** after an update from 0.24 or earlier (error "KeyError: 'advanced'" in the add-on log). Settings stored by an older version are now brought up to date before they are changed; every advanced feature stays on, as for any install from before 0.25.0.

## 0.25.0 (add-on and setup-kid-pc.sh; tk-agent only the version)

**Basic, advanced and experimental features.** The add-on starts with day and week time only; everything else is switched on when you need it. Page **Screen time settings** → General → **Features**.

- **Basic, always on:** PC time per day and per week, ±15 minutes, what happens when time is up.
- **Advanced, switch each on:** play time, day unlock, bonus, phone time (Family Link), game lock. Switched off, a feature has no entities, no dashboard parts and no effect.
- **Experimental:** as before, now in the same section.
- **Your install keeps everything:** an install from before 0.25.0 has every advanced feature on. Switch off what you do not use; its entities and dashboard parts go.
- The settings page shows the sections of the features that are on, and fits a phone better.

**New card style App.** The add-on's own card, made for the phone, in the look of an app: time left today in big numbers, action tiles, the open request, the PCs, the limits, this week, today by hour and the last 14 days. Settings, play time, reserve and the kid's request open as sheets with −/+ steppers and switches. Choose it on the page **Screen time settings** → General → Dashboard → Card style **App**. The add-on now maps Home Assistant's config folder: it writes the card to `www/tk-budget/` and registers it as a dashboard resource. If `www/` is new, restart Home Assistant once (the add-on log says so). Details: README, [Card style App](README.md#card-style-app).

**Approve or deny a request from Home Assistant.** Two new buttons on the device "Screen time <kid-user> · Parents", **Approve request** and **Deny request**, decide the open request like a parent's Telegram answer. The App card uses them in its request banner.

**Dashboards on the phone.** The parents' card has the ±15 buttons two per row. With screenshots on, the kid's column is twice as wide on a big screen, and a tap opens the picture full size (pinch to zoom on a phone).

**setup-kid-pc.sh: clear steps.** A banner, then three steps: 1 Basic (timekpr, kids, agent, Home Assistant), 2 Advanced (nothing to do on the PC, switched on in Home Assistant), 3 Experimental with one menu for remote access and package management (`1 2`, Enter = none).

## 0.24.3 (add-on and setup-kid-pc.sh; tk-agent only the version)

**Withdraw day unlock: the 2 minutes to save now cover games.** Until now play time went to 0 right away, so timekpr ended a running game and the game lock (Pi-hole, pfSense) came on at once: the game could not be saved. Now play time and the game lock follow the same 2 minutes.

**setup-kid-pc.sh: RustDesk from the package sources counts as installed.** Arch's own `rustdesk` (and CachyOS's) keeps its program in `/usr/lib/rustdesk/`, not in `/usr/share/rustdesk/` like the release package. A run after the switch took RustDesk for missing and asked for a new password every time; now it keeps RustDesk and its password as they are.

## 0.24.2 (setup-kid-pc.sh; add-on and tk-agent only the version)

**RustDesk: the old service file no longer overrides the package's own.** The release package from GitHub left a copy of the service in `/etc/systemd/system/rustdesk.service`, and that copy keeps overriding the one a package from the sources brings in `/usr/lib/systemd/system/`. Every run of `setup-kid-pc.sh --rustdesk` now removes the copy in `/etc` when no package owns it and the package has its own. This also covers a PC already updated by hand, e.g. after a system update.

## 0.24.1 (setup-kid-pc.sh; add-on and tk-agent only the version)

**RustDesk from the package sources.** `setup-kid-pc.sh --rustdesk` installs RustDesk from the distribution's package sources when they offer 1.5.4 or later, e.g. CachyOS, so updates come with the system. Otherwise it uses the RustDesk 1.5.5 release from GitHub as before. A RustDesk before 1.5.4 is updated, because only from 1.5.4 on does it show the screen without someone at the PC.

**Fixes "conflicting files" for rustdesk on system updates (Arch-based).** The release package's install script copies `rustdesk.desktop`, `rustdesk-link.desktop` and the service unit outside pacman. A newer `rustdesk` from the sources then stops the whole system update. Run `sudo bash setup-kid-pc.sh --rustdesk` again: it removes those copies and switches to the package from the sources. RustDesk's password and settings stay.

## 0.24.0 (add-on and setup-kid-pc.sh; tk-agent only the version)

**Pi-hole game lock follows the kid.** Pi-hole blocks by device, but a kid may log in at any PC.

- **Map once:** on the page **Screen time settings**, tab General → **PCs in Pi-hole**, map each PC to its Pi-hole clients.
- **A Pi-hole entry now has:** the group, **PC the kid is logged in at**, and **other devices of the kid**. There can be several devices per entry, e.g. one entry `block-games` for the PC and the smartphone.
- **Where the block applies:** a PC is blocked while a locked kid is logged in at it and using it.
  - A locked kid at a sibling's PC blocks that PC.
  - A sibling at the locked kid's PC is not blocked.
- **No more conflicts:** the add-on decides once per device and group, so entries of different kids no longer undo each other.
- **Your old Pi-hole entries** keep working as "other devices of the kid" until you change them. Enter your PCs under **PCs in Pi-hole** and tick **PC the kid is logged in at** to switch over.
- **Not affected:** entity and action entries (e.g. pfSense) still act per kid. See [Pi-hole follows the kid](README.md#pi-hole-follows-the-kid).

**Withdraw day unlock.** New button **Withdraw day unlock** / **Tagesfreigabe zurückziehen** on the parents' card while a gated day is unlocked (`button.tk_<kid>_relock_day`). The kid gets 2 more minutes of PC time to save and log out, then the day is locked again, and the kid asks again with **Unlock the day**. See [Day unlock](README.md#day-unlock-optional).

**Package management on more distributions (experimental).** `setup-kid-pc.sh --packages` now works on Arch-based distributions, Debian/Ubuntu and Fedora:

- **Tools:** the kid installs, removes and updates programs with **KDE Discover** or **GNOME Software**: repository packages and Flatpaks from Flathub. On Arch the CachyOS Package Installer still works.
- **Protection of the parental controls:** an apt hook on Debian/Ubuntu and a dnf protected list on Fedora. The pacman hook on Arch stays as it was.
- **Stays locked:** Snap, because snapd's one permission also installs local snaps that can run code as root. Also pamac, local package files, new sources and the command line. See [Package management](README.md#package-management).
- **Not tested yet:** Debian/Ubuntu and Fedora on a real PC. Check once that removing `timekpr-next` in Discover or GNOME Software is refused.

**Package management:** run `sudo bash setup-kid-pc.sh --packages` again on Arch PCs to get the new permission rule for Discover and Flatpak.

## 0.23.0 (add-on; tk-agent only the version)

**Settings page with a tab per kid.** The settings move from the add-on's Configuration tab to the new page **Screen time settings** in HA's sidebar (administrators only):

- **Tab General:** dashboard, Telegram, Pi-hole, play groups, remote links and the experimental switches. They apply to all kids and are set only once.
- **One tab per kid:** the kid's PCs, the Family Link sensor and the game lock entries. The page offers HA's sensors and Pi-hole's clients and groups to pick from.
- **Remove kid:** deletes a kid's data, settings and entities, e.g. a test user that will never come back. Kids are still added only by their PCs.
- **Saving** checks the input, shows mistakes at the field and reloads the add-on within a few seconds.

**Upgrade:** nothing to do. The first start of 0.23.0 takes your options over to the page (they are kept in the add-on's database, so add-on backups include them) and removes them from the Configuration tab. That tab keeps only the database path, the link port and the MQTT broker. Settings are no longer edited as YAML there.

## 0.22.17 (add-on, tk-agent and setup-kid-pc.sh)

**Package management for a kid (experimental).** New switch **Package management** (`package_manager`, off by default) in the add-on option section Experimental. The card "Experimental · <kid>" gets a switch **Package management**, a **Duration** (1 h, 2 h, 4 h, until midnight, unlimited) and a status line.

While on, the kid may install, remove and update programs from the repositories with the **CachyOS Package Installer**, confirming with their own password.

- **Not allowed:** the AUR, the command line, removing timekpr or tk-agent.
- **The end is enforced on the PC itself,** also without Home Assistant.
- So far for Arch-based distributions; other tools and distributions will follow. See [Package management](README.md#package-management).

**Setup:**
- **Once per PC:** `sudo bash setup-kid-pc.sh --packages`. It installs a polkit rule for the new group `tk-pkg` and a pacman hook that keeps any transaction from removing `timekpr-next`, `tk-agent`, `python-paho-mqtt`, `polkit` and `sudo`.
- **Then:** update the agents to 0.22.17. Without the switch and without `--packages`, nothing changes.

## 0.22.16 (add-on and tk-agent)

**Message to the kid (experimental).** New switch **Message to the kid** (`messages`, off by default) in the add-on option section Experimental. The card "Experimental · <kid>" gets a field **Message**, a button **Send message** and a status line. The text pops up as a critical desktop notification "Message from your parents" on every PC where the kid is logged in with a desktop.

- It is for information only: nothing reports back whether the kid saw it, and it does not show without a notification service, in gamescope or with "Do not disturb". See [Message to the kid](README.md#message-to-the-kid).
- New entities on the parents' device: `text.tk_<kid>_message`, `button.tk_<kid>_send_message`, `sensor.tk_<kid>_message_status`.

Update the agents to 0.22.16 for the messages (agents before ignore them with a warning in their log). Without the switch, nothing changes.

## 0.22.15 (add-on; tk-agent only the version)

**The bars show this week's adjustment.** Next to the minutes left, a bracket says what this week's (or today's) allowance differs from the saved limit, e.g. `Week · min left 810 (+30)` after two "+15" this week. It covers ±15, grants and learning time; without a bracket the saved limit applies unchanged. So the cards show at a glance what is only for this week, and the settings "min / week" what applies from next week on.

- The percent sensors ("Week left", "Today left", ...) have two new attributes: `adjust_min` and `remaining_text`.
- The add-on's own dashboard updates by itself. Cards you copied from `docs/cards/` show the bracket after replacing `state_content: remaining_min` with `remaining_text` in the bars.

Only the add-on changes; updating the agents is optional.

## 0.22.14 (add-on; tk-agent only the version)

Game lock with Pi-hole, after the first real use:

- **Pi-hole address and app password are always shown** in the configuration. Before, they appeared only with "Show unused optional configuration options".
- **Short message for an unknown client:** it names up to five similar names (`client 'pc.lan' not in Pi-hole; similar: pc-desktop, pc-desktop.lan (40 clients)`) instead of every client Pi-hole knows.
- **A failure is logged once**, not again on every retry every 30 seconds; after a success, a new failure is logged again.
- **Warning for a Pi-hole entry with `when: locked`** (or `unlocked`): the PC would never be taken out of the group (or put in). Use `when: both` or leave it empty.

Only the add-on changes; updating the agents is optional.

## 0.22.13 (add-on; tk-agent only the version)

**Game lock talks to Pi-hole itself.** No Home Assistant script and no JSON needed any more:

- New options **Pi-hole address** (`pihole_url`) and **Pi-hole app password** (`pihole_password`), and for https **Check Pi-hole's certificate** (`pihole_verify_tls`, off by default).
- A game lock entry can now have `pihole_client` and `pihole_group` instead of `entity` or `action`. The kid's PC is in the group (e.g. `block-games`) while time is up, and taken out when time is back. Its other groups and its comment stay.
- `pihole_client` is found by the client entry (IP address or host name), by the host name Pi-hole shows for it, or by its comment; case does not matter. Unknown clients or groups are reported in the log with the names Pi-hole knows; the add-on never creates clients.
- Entries with `action: script.pihole_clients_set_group` keep working. To switch over, replace `action` and `data` by `pihole_client` and `pihole_group` and set the two options. See [Game lock with Pi-hole](docs/game-lock-pihole.md).
- The guide's own script no longer fails with `list object has no element 0` for a client Pi-hole does not know; it reports it.

Only the add-on changes. tk-agent 0.22.13 is the same as 0.22.12; updating the agents is optional.

## 0.22.12 (add-on and tk-agent)

**Active window (experimental).** New switch **Active window** (`window_title`) in the add-on option section **Experimental**, off by default. Switched on, each kid gets a sensor **Active window** on the parents' device: the title of the window the kid has in front (e.g. `Krunker.io – Mozilla Firefox`), with the program and the PC as attributes. The card "Experimental · <kid>" shows it.

- Read about every 45 s while the kid's session is active and unlocked: on KDE Plasma (Wayland and X11) through KWin, on other X11 desktops through `xprop`; not on GNOME with Wayland or wlroots.
- Titles can show private things: only switch it on if the kids know.
- Needs the new agent ("Update agents" or `setup-kid-pc.sh`); `install.sh` adds `xprop` on X11 desktops without Plasma.

## 0.22.11 (add-on and tk-agent)

**Which games count as PlayTime is set in Home Assistant.** Each kid gets a switch **Play: <group>** per play group. The agents set the masks of the groups that are on in timekpr, and remove those of groups that are off. Masks you entered in timekpr yourself are kept.

| Group | Counts as play | Default |
|---|---|---|
| Minecraft | Minecraft and its launchers; every Java program counts | on |
| Steam | every Steam game, also through Proton (not the Steam client) | on |
| Wine | every Windows program through Wine (Lutris, Heroic, Bottles), also non-games | off |
| Emulators | RetroArch, Dolphin, PCSX2, PPSSPP, Ryujinx, DuckStation, mGBA, melonDS, Cemu, RPCS3, xemu | on |
| Roblox | Roblox through Sober | on |
| gamescope | everything started in gamescope | on |

- **Edit or add groups** in the add-on option **Play groups** (`play_groups`): name, masks separated by `;`, default switch state.
- **Existing PCs:** after the update the kids' activities follow the switches. A PC that had only the Minecraft masks of the setup script gets Steam, Emulators, Roblox and gamescope too.
- **Setup script:** `setup-kid-pc.sh` no longer asks about Minecraft. `--minecraft`, `--no-minecraft`, `--games` and `--no-games` are ignored, with a note.

Update the add-on, then the agents (button "Update agents", or `setup-kid-pc.sh`). Older agents leave the activities alone.

## 0.22.10 (add-on and tk-agent)

**Game lock calls actions and blocks too (add-on).** The option **Game lock** (`game_lock`) can now do more than switch entities off:

- `on_when_locked: true` turns an entity **on** when time is up, for a rule or group that **blocks** games.
- `action` calls any Home Assistant action, with `data` as JSON. `"$locked"` in the data becomes `true` when time is up and `false` when it is back. Example: a Pi-hole script that puts the kid's PC into a "block-games" group.
- `when: locked` (or `unlocked`) runs an entry in one direction only. Use it for a firewall state reset: a changed rule applies only to new connections, so add `pfsense.kill_states` after the rule, with `when: locked`.
- A kid's entries run in their order. A failing entry holds up only the later entries of the same kid, not the other kids.

Existing entries with `kid` and `entity` keep working as before: off when time is up. **Mind the direction:** rules that allow games go off; groups that block games need `on_when_locked: true` or `"$locked"`. New guide: [Game lock with Pi-hole](docs/game-lock-pihole.md).

Restart the add-on after changing the option. The agent has no changes; its version only follows the release.

## 0.22.9 (add-on and tk-agent)

**Game lock: switch network blocks when time is up (add-on).** The new option **Game lock** (`game_lock`) lists Home Assistant entities per kid, for example a pfSense rule or a Pi-hole group assignment.

- They go off when the kid's play time or total time is used up, and on again when time is available.
- They are switched only on these transitions, so a manual switch stays until the next one.
- A new binary sensor **Game lock** per kid shows the state.

This also covers browser games and games timekpr does not know, as far as the network block reaches. See "Game lock" in the README.

Restart the add-on after setting the option. The agent has no changes; its version only follows the release.

## 0.22.8 (add-on and tk-agent)

**PlayTime stuck at 0 on the PC although the dashboard showed time left (agent).** timekpr applies `--setplaytimeleft` to its balance only and recalculates PlayTime left a few seconds later, in its poll loop. The agent read the value back right after writing, so it saw the previous value.

- It then took PlayTime for "off in timekpr" and left it alone for 15 minutes. Meanwhile timekpr kept the old value, e.g. 0 while the dashboard showed 66 min left, and ended the kid's games.
- The log said "PlayTime seems off in timekpr … read back" with the value of the write before.

The agent now checks a PlayTime write on its next tick, at least 5 seconds later. It does not write again or count play in between, and measures play from the written value.

Update the agents (button "Update agents", or `setup-kid-pc.sh`). The add-on has no changes; its version only follows the release.

## 0.22.7 (add-on and tk-agent)

**Fewer "time is up" notifications on the kid's PC.** With the time-up action "lock", timekpr showed its critical notification "You have 0 hours 0 minutes 0 seconds left" every minute while the time was up. KDE Plasma keeps critical notifications open until they are clicked away one by one, so they piled up.

`setup-kid-pc.sh` now sets `TIMEKPR_FINAL_NOTIFICATION_TIME = 600` in `/etc/timekpr/timekpr.conf`. The notification then comes every 10 minutes, and it first appears 10 minutes before the end instead of 1 minute. No other notification and nothing on the desktop changes.

Run `setup-kid-pc.sh` again on each PC. Add-on and agent have no changes; their version only follows the release.

## 0.22.6 (add-on and tk-agent)

**One version for add-on and agent.** From now on the add-on, tk-agent and the release tag share one version number. The agent jumps from 0.7.4 to 0.22.6 and gets the new number with every release, even if it did not change.

**Update the agents from the parents' dashboard (experimental, off by default).** With the new option **Update agents remotely** (`experimental.remote_update`), the card "Kids" gets a button **Update agents** and a line **Agent update** with the state per PC.

- A press asks every PC that is on and runs another agent version to install this add-on's release from GitHub. After a few minutes the PCs report the new version.
- Agents installed with `makepkg` are left alone.
- Details: README, "Remote agent update".

Agents before 0.22.6 do not know the request: run `setup-kid-pc.sh` once more on every PC, after that updates work from the dashboard.

## Add-on 0.22.5 and tk-agent 0.7.4

**The agent no longer depends on the order in which timekpr starts.** Its systemd unit was ordered after `timekpr.service`. On PCs where timekpr's own unit is ordered after `multi-user.target`, this formed a cycle with the agent's place before `multi-user.target`, and systemd broke it by dropping a job.

On one PC this stopped the agent, and it did not start again. Changes from Home Assistant then no longer reached the PC: after switching the limits off, timekpr kept counting down the last limit and would have locked the kid when it ran out. The agent copes with timekpr not running yet (it retries every tick), so the unit is no longer ordered after timekpr.

Update the agent on every PC (run `setup-kid-pc.sh` again). Until then, on a PC where `journalctl -u tk-agent` ends with "Stopped": `sudo systemctl start tk-agent`.

## Add-on 0.22.4

The agent versions (tile in the card "Kids", sensor "Agent versions", parents' cards) now list only the PCs a kid used this week or is logged in on now. Every agent reports every timekpr account on its PC, so before, each account listed every PC it merely exists on, and old PCs whose last report was still kept on the broker showed as "before 0.7.3".

## Add-on 0.22.3

**Kids overview on the parents' dashboard.** The dashboard "Screen time" now starts with a card "Kids" over the whole width. It has one tile per kid the add-on knows: a tap switches "On dashboard", and the tile shows the tk-agent version on each of the kid's PCs. Below it, every kid whose switch is on keeps a column of its own. The dashboard is now created as soon as any kid is known, even with every switch off, so a kid switched off weeks ago is found again where its card was. The dashboard now uses Home Assistant's sections view.

**Agent version on the parents' cards.** The built-in card shows it after each PC the kid is logged in on ("pc1 active · Agent 0.7.3"), the Mushroom card as a chip. Older agents show as "before 0.7.3". The kid's card has no version.

**setup-kid-pc.sh, RustDesk.** The agent has no changes. When run again with RustDesk, `setup-kid-pc.sh` now:

- Replaces a RustDesk older than 1.5.4 with the pinned release (1.5.5). Older versions show no screen without someone at the PC. Its settings and password stay.
- Keeps "RustDesk password" open in the checklist after a fresh install without a password, with the command to set it.
- Says which port to open (21118/tcp) if neither firewalld nor ufw is active.
- On Debian and Ubuntu, updates the package lists before it installs the RustDesk package.

The "last lines of the agent's log" in the connection test now leave out timekpr's own `timekpra-su` lines, which filled all ten lines before. To see which agent version runs on a PC: `journalctl -u tk-agent -g 'running for'`.

## Add-on 0.22.2 and tk-agent 0.7.3

**Agent versions in Home Assistant.** The device "Screen time <kid> · Parents" has a sensor **Agent versions** (under Diagnostic). It lists each of the kid's PCs with its tk-agent version, e.g. `pc1 0.7.3 · pc2 before 0.7.3`. Agents publish their version from 0.7.3 on, so older ones show as "before 0.7.3". The agent's start line in the journal also names its version: `tk-agent 0.7.3 on pc1 running for all timekpr users`. Update the agent on every PC (run `setup-kid-pc.sh` again).

## Add-on 0.22.1 and tk-agent 0.7.2

**Usage can no longer run ahead of the clock.** "PC today" could show more minutes than the day had (seen after re-running `setup-kid-pc.sh`). The agent counts a drop of timekpr's time left as usage, and a drop from outside counted in full. Opening timekpr's limits, a timekpr restart or a read-back taken before timekpr applied a write can all cause such a drop. Since the add-on keeps the highest total each PC reports, the wrong minutes stayed until the day or week ended and could lock a limited kid out.

- tk-agent 0.7.2 counts at most the time passed since its last look (plus 10 s), also across its own restarts. A bigger drop is logged as "time left fell … counting …".
- The add-on takes from each PC at most the time passed of that day and week (plus 10 min for clock differences), and logs a capped report with the PC's name.

Update the agent on every PC (run `setup-kid-pc.sh` again). The add-on fix alone already keeps a wrong report from locking a kid out.

## Add-on 0.22.0

**Switch "On dashboard"** per kid, on the device "Screen time <kid> · Parents": it puts the kid's card on the add-on's dashboard "Screen time", and switched off the card (and the kid dashboard of `kid_dashboard`) goes, at once. New kids start with the switch off, so test accounts or siblings stay off the dashboard until you pick them. Kids in the option `dashboard_kids` (now "Start on dashboard") start with it on, so your dashboard stays as it is; after that only the switch counts. Agents need no update.

**Clearer cards.** Every bar says what its number is ("Week · min left") and has its own icon (calendar, hourglass, gamepad) instead of the same percent sign. The built-in parents' card groups its settings like the Mushroom one: PC time, Playtime, Day unlock, When time is up. The kid's card says the PC time left once (the status line; the tile "Left today" is gone) and drops the unlabelled "used today" numbers from its header, which read like a second, different rest. The option text of "Remote connect links" now names RustDesk.

The buttons for the total time read **PC +15** / **PC −15** (next to Play +15 / −15). The request row (and on the kid's card the button **Withdraw**) shows only while there is a request. The kid's own dashboard is called "Screen time <kid>" / "Bildschirmzeit <kid>" in the sidebar instead of `<kid>-tk-budget`; its address `/<kid>-tk-budget` stays, so ha-rbac roles keep working. The add-on options start with the dashboard, Telegram and Family Link options; database, link port and broker come last.

## Add-on 0.21.3 and tk-agent 0.7.1

Screenshots now also work on Plasma where logind names the desktop `plasma` instead of `KDE` (seen on CachyOS with Plasma on Wayland, where the screenshot ended in "unsupported_desktop"). Where the login manager names no desktop at all, the agent now recognises it by the kid's compositor process (`kwin_wayland` or `kwin_x11` for Plasma, `sway`, `Hyprland`, ...). Update the agent on such PCs (run `setup-kid-pc.sh` again).

The add-on has no changes; its version only follows the release.

## Add-on 0.21.2: setup-kid-pc.sh, RustDesk service restart and ID

The add-on and the agent have no changes; the add-on version only follows the release.

The script shows the PC's RustDesk ID on every run, in the RustDesk step and in the summary (for connections through RustDesk's servers; the card's link uses the host name). The script now restarts the RustDesk service instead of only starting it. After an install or update the old, replaced program could keep running, and RustDesk then refused the password ("Failed to canonicalize peer executable path ... (deleted)"). On a PC where that happened: `sudo systemctl restart rustdesk`, then `sudo rustdesk --password '<new-password>'`, or run the script again.

## Add-on 0.21.1: setup-kid-pc.sh, RustDesk install

While it installs RustDesk, the script now says each step (download with a progress bar, checksum, package manager, service and options) instead of waiting silently during the 25 MB download. A RustDesk package copied next to the script (or into the current folder) is used instead of the download if its checksum matches: download it once, copy it to every PC.

The add-on and the agent have no changes; the add-on version only follows the release.

## Add-on 0.21.0 and tk-agent 0.7.0

**RustDesk as the remote connector** (experimental): `setup-kid-pc.sh --rustdesk` (or a yes to "Use RustDesk?" after "Prepare remote access?") installs the RustDesk 1.5.5 release package (deb, rpm or Arch package from GitHub, x86_64), switches on direct IP access (port 21118, no RustDesk server; the port answers on every network the PC is on, guarded by the password — a laptop on public Wi-Fi exposes it) and DRM screen capture (works on X11 and Wayland without anyone at the PC), sets a password (`TK_RUSTDESK_PASSWORD` or asked; briefly visible in the PC's process list while it is set, change it later with `sudo rustdesk --password '<new-password>'`) and opens the port. While RustDesk answers on a PC, the agent's connect link for that PC switches to `rustdesk://connect/<host>:21118` by itself, and back to RDP/VNC when it is gone; open it with the RustDesk app. New optional agent setting `[remote] rustdesk_port`.

Update the add-on (its link redirect now passes `rustdesk://`) and the agent on each PC (run `setup-kid-pc.sh` again). Not yet tried on real PCs: Fedora and Debian/Ubuntu with RustDesk, the `rustdesk://<host>:<port>` link form.

## Add-on 0.20.2

On the add-on's dashboard, each kid's "Experimental" card now sits directly below that kid's card, in the same column. Nothing else changes; agents need no update.

## Add-on 0.20.1 and tk-agent 0.6.1

Screenshots on KDE Plasma now also work while the kid has Spectacle open: the agent starts its own Spectacle instead of handing the capture to the open one (which closed and wrote the picture too late). Update the agent on each Plasma PC (run `setup-kid-pc.sh` again). The add-on has no changes; its version only follows the release.

## Add-on 0.20.0 and tk-agent 0.6.0

**Screenshots on demand** (experimental): switch on **Screenshot on demand** under Experimental on the add-on's Configuration tab, then pick the PC on the card "Experimental · <kid>" and press "Take screenshot". The picture is taken without a dialog; the kid gets a notification unless you switch **Tell the kid about a screenshot** off. Nothing is stored. Works on KDE Plasma and other X11 desktops, not on GNOME under Wayland. The four new entities belong to the device "Screen time <kid> · Parents".

Update the agent on each PC (run `setup-kid-pc.sh` again, or `install.sh` from this release): it installs ImageMagick, `notify-send` and spectacle on Plasma. The agent's systemd unit drops `ProtectHome` and `PrivateTmp`, so the screenshot can reach the kid's session; `install.sh` replaces the unit. Agents older than 0.6.0 keep working; a screenshot from such a PC ends in "no answer". The add-on's dashboard updates itself; copy the Experimental card again if you use it elsewhere.

## setup-kid-pc.sh: remote access

`setup-kid-pc.sh --remote` (or a yes to the new question, default no) prepares a PC for the experimental remote connect links: on X11 desktops it installs x11vnc as the service `tk-x11vnc@0` (port 5900, password from `TK_VNC_PASSWORD` or asked) and opens the VNC ports if firewalld or ufw is active; on Plasma (Wayland) it installs krdp, to be enabled in the kid's session. Nothing changes for PCs set up without it. When it asks which accounts to limit, Enter now takes the last choice (first run: the non-admin accounts timekpr knows).

## setup-kid-pc.sh

New: one script sets up a kid's PC (`sudo bash setup-kid-pc.sh`, see the README's Quick install). It installs Timekpr-nExT and tk-agent on Ubuntu/Debian, Fedora and Arch and their derivatives, picks or creates the kid accounts, opens timekpr's own limits, switches PlayTime on (also globally in `/etc/timekpr/timekpr.conf`, with a backup), optionally counts Minecraft as play, writes the MQTT connection, tests it and lists what is left to do in Home Assistant. Existing PCs need nothing; running it on one is safe and keeps `/etc/tk-agent.conf` apart from the broker settings you give.

## tk-agent 0.5.1

Fixes the agent on PCs whose system language is not English: timekpr printed its user list translated (e.g. "Insgesamt 2 Benutzer:"), the agent logged "cannot list timekpr users (unexpected timekpra --userlist output)" and managed nobody. The agent now runs `timekpra` and `loginctl` with English output. Update the agent on each PC (install section of the README); nothing changes in HA.

## Add-on 0.19.0

**Remote connect links and the session buttons are now off until you switch them on.** They moved to the new option section **Experimental** on the add-on's Configuration tab (`remote_connect`, `end_sessions`); switched on, they appear in a separate card "Experimental · <kid>" on the parents' dashboard instead of the main card. The two session buttons keep their entity ids but move to a new device "Screen time <kid> · Parents"; if the kid has an ha-rbac role, do not grant that device. The switches `screenshot` and `screenshot_notify_kid` are there already; screenshots come with the next agent update. The add-on's dashboard updates itself; copy the cards again if you use them elsewhere. Agents need no update.

## Add-on 0.18.3

Clearer explanations on the add-on's Configuration tab (English and German): where to find the Family Link sensor and the Telegram ids, what "Card language" changes, what an empty option means. Nothing else changes.

## Add-on 0.18.2

The Mushroom parents' card groups its settings under "PC time", "Playtime", "Day unlock" and "Sessions", and each switch is as tall as the number next to it. Switches read "on"/"off" ("an"/"aus") in the card language. The add-on's dashboard updates itself; copy the Mushroom card again if you use it elsewhere.

## tk-agent 0.5.0

tk-agent now runs on Ubuntu, Debian, Fedora and all Arch-based systems (see README, section 3): `install.sh` for any of them, the pacman package stays for Arch. Python 3.10 is enough now (Ubuntu 22.04). The package installs its modules into `/usr/lib/tk-agent` instead of Python's site-packages, so a Python upgrade no longer leaves them behind; just run `makepkg -si` again. Nothing changes in HA.

## Add-on 0.18.1

On the kid's card, "Unlock the day" / "Tag freischalten" no longer asks for hours or a reason: both rows are hidden while it is picked (a state condition, fine with ha-rbac). Copy the kid's card again if you use it outside the add-on's dashboards.

## Add-on 0.18.0

Today's approvals of computer time and redeemed playtime reserve can be revoked until midnight: button **↩️ Zurücknehmen / Revoke** under the approved Telegram message, and **Revoke today** in the parents' corner (new entity `button.tk_<kid>_bonus_revoke`; do not grant it to the kid's ha-rbac role). Only the unused part is taken back. Settled messages still end with the separator line; the only button a settled message can keep is Revoke, until midnight.

## Add-on 0.17.0

The kid now asks in hours on a slider (0.5 to 3 h in half hours) instead of typing minutes. The entity id stays `number.tk_<kid>_request_minutes`, so ha-rbac grants keep working. Parents still see and approve minutes in Telegram (e.g. 1.5 h → ✅ 90 / 70 / 45 / 25).

## Add-on 0.16.0

New, optional **day unlock** (see "Day unlock" below): each day only a few free PC minutes (default 5) and no play until a parent unlocks the day in Telegram or on the parents' card; the request goes out automatically at the day's first login. It is off for every kid until you switch on "Day unlock needed". New entities per kid: switch `day_unlock`, number `day_unlock_free_min`, button `unlock_day`, binary sensor `day_locked`; the request choice "Unlock the day" / "Tag freischalten" is new. With ha-rbac nothing changes: the kid's controls are the same five entities. The add-on's dashboards update themselves; copy the cards again if you use them elsewhere.

## Add-on 0.15.7

A grant on an overrun limit now arrives in full. Before, the overrun was a hidden debt: the card showed 0 min, and e.g. 30 min of computer time on a week 50 min over left 0 min. Now the grant first forgives the overrun of each active limit it raises, then adds its minutes. Used time and statistics are unchanged; the forgiven minutes are kept apart in the database (table `forgiven`).

## Add-on 0.15.6

The parents' cards (built-in and Mushroom) take the status line, "limited by" and where the kid is logged in from the sensors added in 0.15.5 instead of computing them in templates; they look the same. Login states read like "pc1: active (Wayland)". The texts come in the add-on's `dashboard_language`: a card copied in the other language shows them in that language. The add-on's own dashboard updates itself; copy the cards again if you use them elsewhere.

## Add-on 0.15.5

tk-budget now publishes ready-made texts in the card language (`dashboard_language`), so cards can show them without templates. There are three new sensors per kid:

- `sensor.tk_<kid>_status`: "96 min left today" or "unlimited", with the attributes `status_bound` ("limited by PC + phone") and `status_detail` ("limited by PC + phone · Play unlimited").
- `sensor.tk_<kid>_limited_by`: the limit with the least time left ("Week", "Daily limit", "PC + phone"), or "unlimited".
- `sensor.tk_<kid>_presence_text`: where the kid is logged in, e.g. "pc1: active (Wayland)", or "not logged in".

The kid's card uses them: a status line "Today: 96 min left today · limited by PC + phone", and the login state in the card language. With ha-rbac nothing changes, the new sensors belong to the kid's tk-budget device.

## Add-on 0.15.4

The kid's card also shows the minutes used today (PC, phone, play) in its heading, where the kid is logged in ("not logged in" otherwise) and the bars of the limits that are on, as on the parents' card. "Limited by" is left out: it needs a template. With ha-rbac nothing changes, the kid already reads the whole tk-budget device. The kid dashboard updates itself; copy the kid's card again if you use it elsewhere.

## Add-on 0.15.3

The kid's own dashboard (option `kid_dashboard`) is now `/<kid-user>-tk-budget` with the title `<kid-user>-tk-budget`. tk-budget creates it and removes the old `/screen-time-<kid-user>`. With ha-rbac, allow the new dashboard in the kid's role instead of the old one.

## Add-on 0.15.2

The kid's card always shows "Left today" and "Play left". With no limit on, the tile reads "Left today · unlimited" (German: "Heute übrig · unbegrenzt") instead of disappearing. Copy the kid's card again from the add-on page.

## Add-on 0.15.1

A settled request in Telegram (approved, rejected, expired, withdrawn) keeps what was asked, shows the outcome below it and ends with a line `━━━━━━━━━━━━━━━━`. A message without that line and with buttons is a new, open request.

## Add-on 0.15.0

New wording: the bonus account is now the **playtime reserve**, learning time is **computer time**. The kid's choices are in the card language (German: "Playtime-Reserve aufstocken", "Playtime-Reserve jetzt einlösen", "Computerzeit jetzt erhöhen"). Entity ids stay the same; only names and texts change. A request to raise computer time no longer shows the reserve in the parents' Telegram message.

## Add-on 0.14.1

Telegram messages now address parents with `chat_id`, as current Home Assistant versions require (the old `target` field is gone). Each parent's id must be an allowed chat id of the bot. With more than one Telegram bot set up in Home Assistant, set `telegram_config_entry_id`, otherwise Home Assistant answers "Please specify at least 1 notify entity".

## Add-on 0.14.0

"Play +15" / "Play −15" now also change total time by the same amount (week and today), so play time you give is always usable even when the total limit is used up.

New: bonus account, learning time and kid requests approved in Telegram (see Playtime reserve, computer time and requests), and an optional dashboard per kid for use with ha-rbac (see Kid access with ha-rbac). New options `parents`, `telegram_config_entry_id`, `kid_dashboard`. From now on the unused weekly play rest goes onto the bonus account every Monday (first time for the week the add-on was updated in); without a weekly play limit nothing rolls.

## Add-on 0.13.0

New button "Update dashboard" on the new device "tk-budget": rewrites the add-on's dashboard at once instead of waiting for the next check (see Dashboard). It exists only while `dashboard_kids` lists a kid. A note at the bottom of the dashboard says that it is renewed every 5 minutes.

## Add-on 0.12.0

New options `dashboard_kids` ("Add to dashboard"), `dashboard_style`, `dashboard_language`, `dashboard_title`: the add-on creates and maintains the dashboard "Screen time" with a card per listed kid (see Dashboard). The long example card in this README is replaced by the generated files in `docs/cards/`.

## Add-on 0.11.0

New option `link_base_url` (default `http://homeassistant.local:8199`): how dashboards reach the redirect links. The `link` of each "Presence" `where` entry is now a full URL, so cards use `{{ p.link }}` as is instead of `http://<ha-host>:8199{{ p.link }}`. Set it to your HA host name or IP and the host-side port if `homeassistant.local` does not resolve on your devices; leave it empty to get the old path-only links.

## Add-on 0.10.0

New selects "Weekly limit" and "Weekly play limit" (`on` / `off this week` / `off`, see Limits). Add-on only.

## Add-on 0.9.0

New switch "Weekly play limit off this week" (see Limits). Add-on only.

## Add-on 0.8.0

New switch "Weekly limit off this week" (see Limits). Add-on only; agents need no update.

## Add-on 0.7.0 / agent 0.4.0

New sensor "Playing" (what PlayTime activity runs now). It needs both: update tk-agent on every PC (see README, section 3) and update the add-on. With an older agent the sensor shows `none`.

## Add-on 0.6.2

tk-budget counts play time on each PC at most as the total time used on that PC (play is part of the total), per day and per week: what a PC reported for a day above its total use that day is taken out of its week play time. This repairs play time that an agent before 0.3.1 over-counted, without waiting for the next week, and guards against such reports in the future. Days without stored statistics take nothing out. "Play time today" and the play limits use the capped values; the reported raw values stay in the database.

## Agent 0.3.1

Agents up to 0.3.0 could count hours of play time at once: when the total time left was cut (a limit switched on) or PlayTime was switched off in timekpr while a PlayTime activity ran, the whole drop of timekpr's play time left counted as play. From 0.3.1 on, play counts at most as much as the total time used in the same interval. Update tk-agent on every PC (see README, section 3). With add-on 0.6.2 or later, play time already over-counted is repaired at once (see below).

## Add-on 0.6.1

The host-side link port moves from 8099 to 8199, because 8099 is often already used by another add-on ("port 8099 is already in use", the add-on did not start). If you set a host port yourself in the add-on's Network settings, it stays. Otherwise change the links in your card from `:8099` to `:8199`.

## Add-on 0.6.0 / agent 0.3.0

Update tk-agent on every PC (see README, section 3, tk-agent 0.3.0) and update the add-on to 0.6.0. Presence, remote links and the hourglass need both; with an old agent the sensor "Presence" shows the sessions without state, kind or link and the hourglass does not wait for that PC. Add `[remote]` to `/etc/tk-agent.conf` if the host name is not what your PC can reach (see `packaging/tk-agent.conf.example`). In the add-on's Network settings the port appears after the update.

## Add-on 0.5.0 / agent 0.2.0

Update tk-agent on every PC (see README, section 3, tk-agent 0.2.0) and update the add-on to 0.5.0. On PCs still running agent 0.1.x the total limits keep working, but **play limits are not enforced** there and no sessions are reported.
