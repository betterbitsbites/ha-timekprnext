# Experimental features: remote links, ending sessions, screenshot on demand

Status: draft for approval, 2026-12-09.

## Intent

Some parent tools reach into the kid's PC more than the time budget does: opening the kid's desktop
remotely, ending sessions, and (new) looking at the kid's screen. They work, but not on every
desktop and not in every family. The human partner wants them behind an explicit switch in the
add-on's configuration, in a section "Experimental": switched on, the feature shows up on the
parents' dashboard; switched off, it is not visible anywhere.

The new feature is a single screenshot of the kid's current desktop, taken when a parent presses a
button on the parents' dashboard. One picture per press, never a stream, never automatic.

## Goals

- Add-on option section **Experimental** with one switch per feature: remote connect links, ending
  sessions, screenshot; plus "tell the kid about a screenshot".
- Off = the feature's entities, links and card rows do not exist; the add-on refuses the action.
- A separate card **Experimental / Experimentell** per kid on the parents' dashboard (builtin and
  Mushroom, en/de), present only when at least one switch is on. The main parents' card loses the
  connect links and the session buttons in all cases (they move to the new card).
- Screenshot: parent picks the PC, presses the button, sees the picture with time and PC in the
  card a few seconds later, or a plain reason why there is none.
- The kid sees a desktop notification when a screenshot was taken (default on); parents can switch
  that notification off. The screenshot never asks the kid for confirmation.
- `install.sh` and the PKGBUILD install the tools the screenshot needs.

## Non-goals

- Continuous viewing, recording, history of pictures, screenshots on a schedule or on events.
- Screenshots on GNOME under Wayland (GNOME only allows them with a confirmation dialog; see
  Constraints). The card says "not possible on this PC" there.
- Screenshots on the kid's own dashboard or for the kid's ha-rbac user.
- A per-PC opt-out in `/etc/tk-agent.conf` (possible later; not asked for).

## Anti-goals

- A picture that outlives its purpose: no retained MQTT message, no file left on the PC or in the
  add-on, no copy in the database or statistics.
- A screenshot that silently fails: every press ends in a picture or a reason within ~15 s.
- Existing users losing features without being told: the CHANGELOG says plainly that remote links
  and session buttons are now off until switched on under Experimental.

## Constraints

- `tk-agent`: stdlib + paho-mqtt only, Python 3.10+; external programs are fine (as with
  `timekpra`, `loginctl`). The agent runs as root; the kid's desktop belongs to the kid's user.
- The MQTT bus (`tk_protocol.bus`) carries text payloads. HA's MQTT `image` entity accepts base64
  (`image_encoding: b64`), so the picture travels as base64 text.
- Screenshot without confirmation, by desktop:

  | Desktop | Works without confirmation | Tool |
  |---|---|---|
  | KDE Plasma, Wayland and X11 | yes (spectacle is authorised for KWin's screenshot interface) | `spectacle -b -n -f -o <file>` |
  | other X11 desktops | yes | `import -window root` (ImageMagick) |
  | wlroots (Sway, Hyprland) | yes | `grim` |
  | GNOME on Wayland | no | none: reported as unsupported |

  The human partner's kids use **Plasma**; that is the first target and the one verified on real
  hardware. The others are best effort.
- Ubuntu 22.04 ships ImageMagick 6 (`convert`), newer distributions ImageMagick 7 (`magick`).
- Placeholders only in the repo (`kid-a`, `pc1`, `<kid-user>`).

## Approaches

- **A – picture over MQTT into an HA image entity (picked).** The agent captures in the kid's
  session, scales it down, publishes base64 over the MQTT connection it already has; the add-on
  forwards it to an HA `image` entity. No new ports, credentials or storage.
- **B – picture over HTTP to the add-on.** The agent uploads to the add-on's link server, which
  stores and serves it. Allows a history, but needs a second authenticated channel and turns the
  unauthenticated LAN link server writable. Rejected: more attack surface for an experimental feature.
- **C – desktop portal (`xdg-desktop-portal` Screenshot).** Works on every desktop but always asks
  the user. Rejected: the human partner wants no confirmation.

## Design

### Add-on options

New nested option (shown by HA as its own section on the Configuration tab):

```yaml
experimental:
  remote_connect: false   # connect links in the Experimental card, /connect redirects
  end_sessions: false     # buttons "End inactive" and "Log out everywhere"
  screenshot: false       # screenshot on demand
  screenshot_notify_kid: true   # the kid gets a desktop notification after each screenshot
```

Schema: `experimental: {remote_connect: bool, end_sessions: bool, screenshot: bool,
screenshot_notify_kid: bool}`, with translations (en, de) for the section and each field. A missing
`experimental` key (old option sets) means all off, notify on.

Off means, per feature:

- `remote_connect` off: the presence sensor's `link` and `connect` are empty for every host; the link server
  answers 404 for `/connect/...`; no connect links in any card. Agents keep publishing `connect` (no
  agent change needed for this).
- `end_sessions` off: the buttons `end_inactive_sessions` and `logout` are not announced (their
  discovery topics are cleared with an empty retained payload, so HA removes them); a `cmd` with op
  `end_inactive` or `logout` is ignored and logged.
- `screenshot` off: the screenshot entities (below) are not announced / are cleared; screenshot
  requests are ignored.

### Parents-only device, named as if not experimental

"Experimental" is a stage, not part of any name the user or HA keeps: a feature may later become a
regular one, and then nothing in HA may need renaming. So:

- Entities the kid must not read (the two session buttons, the screenshot select, button, image and
  status sensor) belong to a separate HA device **"Screen time <kid> · Parents"** (identifier
  `tk_budget_<kid>_parents`), not to "Screen time <kid>". Reason: the README's ha-rbac steps grant
  the kid read access to the whole "Screen time <kid>" device; the kid must not open the screenshots
  or press the session buttons. The README's ha-rbac section says not to grant the parents' device.
- No entity id, unique id, entity name, device name or MQTT topic contains "experimental". Entity ids
  keep the existing scheme `<component>.tk_<kid>_<obj>`: the session buttons keep
  `button.tk_<kid>_end_inactive_sessions` and `button.tk_<kid>_logout` (same unique ids, only the
  device changes, so existing dashboards and automations keep working); new ones are
  `select.tk_<kid>_screenshot_host`, `button.tk_<kid>_screenshot`, `image.tk_<kid>_screenshot`,
  `sensor.tk_<kid>_screenshot_status`.
- "Experimental" appears only where the stage is meant: the add-on option section `experimental` and
  the dashboard card's title. Moving a feature to the regular ones later means moving its switch out
  of that section and its rows into the regular card; entities stay as they are.

### Screenshot flow

1. Parent picks the PC in select **Screenshot PC** (`select.tk_<kid>_screenshot_host`; options = the
   kid's hosts known to the add-on, most recently seen first; the add-on updates the options when a
   new host appears) and presses button **Take screenshot** (`button.tk_<kid>_screenshot`).
2. The add-on checks: feature on, host online and the kid has a graphical session there (from the
   presence data it already has), at most one screenshot per kid every 10 s. If a check fails, it
   sets the status (step 6) and stops.
3. The add-on publishes a request (not retained) to `timekpr/<host>/<kid>/screenshot/take`:
   `Screenshot{ts, notify}`, where `notify` is the notification text in the card language, or `""`
   when `screenshot_notify_kid` is off. Text: en "A parent took a screenshot of your screen.",
   de "Ein Elternteil hat ein Bildschirmfoto deines Bildschirms gemacht."
4. The agent on that host (ignores requests older than its existing `ACTION_MAX_AGE_S`, for kids not
   on this PC, or while one capture is running) captures the kid's primary graphical session (see
   Capture), scales to at most 1280 px wide, JPEG quality 70, and publishes (not retained) to
   `timekpr/<host>/<kid>/screenshot`: `ScreenshotResult{ts, ok, reason, image}` with `image` the
   base64 JPEG or `""`. `reason` is a short code: `no_session`, `locked`, `unsupported_desktop`,
   `tool_missing`, `failed`; a session that is switched away (`online`, not `active`) counts as
   `no_session` *(builder's call)*. Then, if `notify` is not empty and the capture succeeded, it shows the
   notification in the kid's session (`notify-send -a "Screen time"`); a failed notification is
   logged, not reported.
5. The add-on forwards a successful picture to `timekpr/<kid>/screenshot/image` (base64, not
   retained), which the HA `image` entity `image.tk_<kid>_screenshot` (`image_encoding: b64`,
   `content_type: image/jpeg`) reads.
6. Sensor **Screenshot** (`sensor.tk_<kid>_screenshot_status`, not retained beyond the add-on's
   memory) shows: "pc1 · 14:32" after a picture; "waiting for pc1 …" right after the press; a reason
   in the card language ("pc1: screen locked", "pc1: not possible on this desktop", "pc1: no
   answer") otherwise. "no answer" after 15 s without a result.

A picture is never written to disk by the add-on. HA keeps the last picture in memory until the
next one or a restart.

### Capture on the PC

Run as the kid's user in the kid's session, never as root on the kid's display:

- Find the kid's primary graphical session (`sessions.primary`, already used for presence). Locked
  session: report `locked` without capturing (the picture would only show the lock screen).
- Find the session's environment from one of the kid's processes in that session
  (`/proc/<pid>/environ`: `XDG_RUNTIME_DIR`, `DBUS_SESSION_BUS_ADDRESS`, `WAYLAND_DISPLAY`,
  `DISPLAY`, `XAUTHORITY`, `XDG_CURRENT_DESKTOP`).
- Choose the tool: `XDG_CURRENT_DESKTOP` contains KDE → spectacle (Wayland and X11); session type x11
  → `import -window root`; Wayland with `grim` installed and a wlroots desktop → grim; GNOME on
  Wayland or anything else → `unsupported_desktop`. Missing binary → `tool_missing`.
- Run it with `runuser -u <kid-user> --` and that environment, writing into a fresh 0700 directory
  owned by the kid under the agent's state dir; timeout 10 s; scale/convert with `magick` or
  `convert`; delete the directory in all cases.

**Risk to verify first on real hardware (spike):** spectacle started this way (root → runuser,
environment copied) is accepted by KWin's restricted screenshot interface on Plasma 6 Wayland
without a dialog, and `notify-send` reaches the kid's notification centre. The plan starts with a
probe script the human partner runs on a Plasma PC, as with the earlier spikes; if spectacle is
refused, the fallback to evaluate is `systemd-run --user --machine=<kid-user>@` (runs inside the
user's systemd instance).

### Cards

- Main parents' card (builtin and Mushroom): connect links and the sessions buttons are removed;
  presence rows stay (where the kid is, playing).
- New card per kid, appended after the kid's parents' card on the add-on's dashboard when at least one
  experimental switch is on; also written to `docs/cards/` by `scripts/gen-cards.py` (all switches
  on). Content, only the parts switched on:
  - remote connect: one line per host with a connect link (as today);
  - end sessions: the two buttons with their existing confirmations;
  - screenshot: the PC select, the button, the status sensor, and the image (picture-entity card for
    builtin, the same inside the Mushroom layout).
- Title: "Experimental · kid-a" / "Experimentell · kid-a".
- The kid's own card and the per-kid dashboard (`kid_dashboard`) never show any of it.
- The card generator gets the experimental switches as a parameter, so the add-on's dashboard and
  "Add to dashboard" follow the options after a restart.

### Protocol (`tk_protocol`, synced to the add-on's vendor copy)

- Topics: `screenshot_take(host, kid)`, `screenshot(host, kid)` with parse helpers, as the existing
  per-host topics.
- Payloads: `Screenshot(ts: str, notify: str = "")`, `ScreenshotResult(ts: str, ok: bool,
  reason: str = "", image: str = "")` with `reason` one of the codes above.

### Packaging

- `install.sh`: install ImageMagick and the notification tool on every distribution (Debian/Ubuntu
  `imagemagick libnotify-bin`, Fedora `ImageMagick libnotify`, Arch `imagemagick libnotify`); install
  `spectacle` (Debian/Ubuntu `kde-spectacle`) when Plasma is installed (`plasmashell` present) and
  `grim` when Sway or Hyprland is installed. `--no-deps` skips all of it as today. `--detect` prints
  which screenshot tool it would use.
- PKGBUILD: `depends` adds `imagemagick libnotify`; `optdepends` adds `spectacle: screenshots on
  Plasma` and `grim: screenshots on wlroots desktops`.
- Agent 0.6.0, add-on 0.19.0 (step 1) and 0.20.0 (step 2), CHANGELOG entries with the upgrade note (switch features on under
  Experimental; update the agent for screenshots).

### Documentation

README: a section "Experimental features" under Features in detail (what each switch does, the
desktop table, the notification, the privacy note: no history, nothing stored); the option table
gets the `experimental` row; the screenshots section gets the new card when it is regenerated.

## Delivery in two steps *(decided after the builder check)*

1. **Switches and card**, add-on 0.19.0 on its own: the `experimental` options, the parents-only
   device, moving links and session buttons into the Experimental card, refusing actions that are
   switched off, docs and CHANGELOG. Shippable without any agent change.
2. **Screenshot**, protocol + agent 0.6.0 + add-on 0.20.0: starts with the Plasma probe on real
   hardware. If both ways named under Capture fail on Plasma, the work stops there and comes back to
   the human partner before anything for other desktops is built.

## Left to the builder

- Entity and object ids beyond those named above, discovery details, card layout details within the
  card style already used.
- How the add-on learns the host list for the select (presence data it already keeps).
- Test doubles for the capture (runner injected like `loginctl`'s).
