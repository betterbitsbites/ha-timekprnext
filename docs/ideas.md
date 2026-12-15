# Ideas for later

Not designed, not planned. Each idea goes through brainstorming → spec → plan before any code.

## Local DNS monitoring and filtering in the agent

**Why.** timekpr counts PlayTime only for processes it knows by name, so browser games and unlisted games pass as normal PC time. This idea adds detection and blocking that run entirely in `tk-agent`, without pfSense or Pi-hole.

**Idea:**
- **DNS proxy.** The agent (root) runs a small DNS forwarder on the PC, written with the Python stdlib only.
- **Kid traffic only.** An nftables rule redirects only the kid account's DNS queries to the forwarder (`meta skuid <kid-user>`, UDP/TCP 53 → local port). Other accounts are not touched. The agent calls `nft` the way it calls `timekpra`.
- **Monitoring.** Each query is matched against a game-domain list. When a query matches while the kid is active, that time counts as PlayTime; the agent lowers PlayTime left accordingly. Recent matched domains could also be shown on the parents' dashboard.
- **Filtering.** The same forwarder answers listed domains with NXDOMAIN while game sites are blocked. Two cases:
  - always, outside an active "play mode";
  - or when PlayTime is used up.
- **List.** UT1 `games` category (Université Toulouse Capitole, about 35,000 domains, CC BY-SA 4.0; mirror `olbat/ut1-blacklists`, `blacklists/games/domains`). It is fetched like the remote update, or distributed by the add-on over MQTT together with the parents' own additions and exceptions (e.g. learning games).

**Needed to make it hold:**
- **No DNS over HTTPS in browsers.** Firefox `policies.json` `DNSOverHTTPS` and Chrome `DnsOverHttpsMode` under `/etc` (policies, not extensions).
- **No DNS over TLS.** Block port 853 and known DoH resolvers for the kid account with nftables.
- **systemd-resolved.** Check that the redirect works with its local stub (127.0.0.53).

**Limits:**
- **PCs with the agent only.** Phones and consoles still need the network lock (pfSense/Pi-hole switches).
- **Unlisted sites pass.** The window-title check catches part of them.
- **DNS is not activity.** A tab left open in the background keeps resolving; cached answers resolve nothing. Monitoring needs a time window and should be combined with the active window title.
- **VPNs and hotspots bypass it.**

**Related:** "play mode" (game network closed by default, opened on demand, counted as PlayTime) is a separate project that would use this filter.

**Start with a spike** on a kid PC: forwarder + nftables redirect + systemd-resolved + Firefox with DoH off.

## Active window not in Home Assistant's history by default

**Why.** The sensor "Active window" (`experimental.window_title`, 0.22.12) is recorded by Home Assistant's recorder like any other sensor, so every title a kid had in front stays in the history database. That should be off by default and switchable (e.g. an option `window_title_history`, default off).

**Constraints found so far:**
- **No recorder exclusion over MQTT discovery.** Recorder `exclude` lives only in `configuration.yaml`; MQTT discovery has no field for it. `_unrecorded_attributes` exists only for integrations written in Python.
- **Ways to look at:**
  - The add-on writes a package file (`recorder: exclude: entities: [sensor.tk_<kid>_active_window]`) into `/config/packages/`. That needs `homeassistant_config` access for the add-on, packages enabled in the user's configuration, and a Home Assistant restart. It is invasive.
  - The add-on purges the entity's history regularly through `recorder.purge_entities`, using the Supervisor token it already has for the dashboards. This is simple and needs no config change, but the titles stay in the history until the next purge.
  - Keep the title out of the sensor and show it on the card only. There is no entity-less way to get MQTT data into a card, so this probably does not work.
  - At least: no title in the attributes history, and `force_update` off, so only changes are written (already the case).

**Start by checking** whether `recorder.purge_entities` with `keep_days: 0` is enough, and how often it would have to run.

## Booting another system as a way around the controls

**Why.** A kid who can boot another operating system (a second installation, a live USB stick, a GRUB menu entry or GRUB's command line) gets around timekpr entirely.

**First step, no changes:**
- **Where:** `setup-kid-pc.sh` (and the agent installation).
- **What it checks:** whether a boot manager offers other systems or editing. With GRUB: a visible menu (`GRUB_TIMEOUT_STYLE`, `GRUB_TIMEOUT`), `GRUB_DISABLE_OS_PROBER`, no superuser password set. With systemd-boot: other entries, the editor (`editor` in `loader.conf`).
- **What it does:** only says that such a configuration allows a way around, and how to close it. It changes nothing.
- **Firmware/BIOS:** the boot order, the boot menu and a firmware password are the parents' job. The script can only point at that.

**Later, if wanted:**
- the agent reports the boot configuration's state to Home Assistant, e.g. as a diagnostic sensor;
- `setup-kid-pc.sh` offers to hide the menu or set a GRUB password, only after asking and with a backup of the files.
