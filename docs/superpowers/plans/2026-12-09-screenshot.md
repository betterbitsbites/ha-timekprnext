# Experimental features, step 2 (screenshot on demand) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A parent picks a PC and presses "Take screenshot" on the Experimental card; the agent on that PC captures the kid's desktop without a dialog, the picture appears in an HA image entity, the kid optionally gets a notification.

**Architecture:** Add-on (button press → checks → request on a per-host topic) → agent (capture as the kid via `runuser` with the session's environment, scale to JPEG, base64) → add-on (forwards to the image entity's topic, status sensor). Nothing is stored or retained.

**Tech Stack:** Python 3.10+ stdlib, paho-mqtt (via `tk_protocol.bus`), spectacle / ImageMagick `import` / grim, ImageMagick `magick`|`convert`, `notify-send`; HA MQTT discovery (`select`, `button`, `image`, `sensor`).

**Spec:** `docs/superpowers/specs/2026-12-09-experimental-design.md` (step 2 of "Delivery in two steps"). Probe result on a real Plasma 6 Wayland PC (2026-12-09): route (a) — spectacle via `runuser` with the environment copied from the kid's process — took a 1280×800 PNG in 0.46 s without a dialog; `notify-send` via runuser reached the kid's notification centre. Route (a) is used; `systemd-run` (b) also worked and is not needed.

**Changed after the final review:** the capture no longer copies the environment from the kid's processes (a kid could point it at a decoy display) and no longer uses `runuser` (PAM opens an extra logind session on Arch). The display comes from logind and the kid's runtime dir (`kid_env`), one shell runs as the kid via `setpriv` with its temp dir in `/run/user/<uid>`, and the JPEG comes back on stdout. Requests older than 15 s are dropped; the capture is limited to 12 s.

## Global Constraints

- tk-agent: stdlib + paho-mqtt only, Python 3.10+; external programs allowed. Agent runs as root; capture runs as the kid (`runuser -u <kid> --`), never as root on the kid's display.
- No entity id, unique id, name, device name or topic contains "experimental".
- New entities on the parents' device "Screen time <kid> · Parents": `select.tk_<kid>_screenshot_host`, `button.tk_<kid>_screenshot`, `image.tk_<kid>_screenshot`, `sensor.tk_<kid>_screenshot_status`.
- No retained message carries a picture or a request; no picture file outlives one capture (the temp dir is removed in all cases); the add-on never writes a picture to disk.
- Every press ends in a picture or a reason within ~15 s.
- At most 1280 px wide, JPEG quality 70.
- Notification text: en "A parent took a screenshot of your screen.", de "Ein Elternteil hat ein Bildschirmfoto deines Bildschirms gemacht."; app name "Screen time".
- Versions: protocol change synced with `scripts/sync-protocol.sh`; agent 0.6.0 (pyproject + PKGBUILD); add-on 0.20.0 (config.yaml + version test); CHANGELOG entries.
- Placeholders only (`kid-a`, `pc1`).

## Review Focus

1. Kid logged in on two PCs, parent picks the one where the kid is not logged in → status "pc1: not logged in" (no request sent), never a stale picture.
2. Two presses within 10 s → the second is refused with a status, not queued.
3. An agent that never answers (offline, old agent 0.5.x) → status "pc1: no answer" after 15 s.
4. Locked session → `locked` without a capture; screen switched to another user (`online`) → `no_session`.
5. Tool exits 0 but writes no file, or writes garbage → `failed`, temp dir removed.

---

### Task 1: Protocol

**Files:** Modify `protocol/tk_protocol/topics.py`, `protocol/tk_protocol/payloads.py`; test `protocol/tests/test_topics.py`, `protocol/tests/test_payloads.py`; run `scripts/sync-protocol.sh`.

**Interfaces — Produces:**
- `topics.screenshot_take(host, kid) -> "timekpr/<host>/<kid>/screenshot/take"`, `topics.screenshot(host, kid) -> "timekpr/<host>/<kid>/screenshot"`, `topics.parse_screenshot_topic(topic) -> (host, kid) | None` (only the result topic, 4 parts), `topics.screenshot_image(kid) -> "timekpr/<kid>/screenshot/image"`, `topics.screenshot_status(kid) -> "timekpr/<kid>/screenshot/status"`.
- `Screenshot(ts: str, notify: str = "")`; `ScreenshotResult(ts: str, ok: bool, reason: ScreenshotReason = "", image: str = "")`, `ScreenshotReason = Literal["", "no_session", "locked", "unsupported_desktop", "tool_missing", "failed"]`.
- `CmdOp` gains `"screenshot"`.

- [ ] Tests: topic strings; parse accepts `timekpr/pc1/kid-a/screenshot`, rejects `.../screenshot/take` and wrong prefix; round trips of both payloads; `ScreenshotResult` with `reason="bogus"` → ValueError; `Cmd(op="screenshot")` round trip. Run → FAIL.
- [ ] Implement (Literal with `""` needs `_check` to accept it: Literal check already compares membership). Run → PASS. Sync vendor copy; `tk-budget/tests/test_vendored_protocol.py` PASS.
- [ ] Commit `feat(protocol): screenshot topics and payloads`.

### Task 2: Agent capture module

**Files:** Create `tk-agent/tk_agent/screenshot.py`; test `tk-agent/tests/test_screenshot.py`.

**Interfaces — Produces:**
- `session_env(kid_uid: int, session_id: str, proc_root: str = "/proc") -> dict[str, str] | None`: the first process of the uid whose environ has `XDG_SESSION_ID == session_id` and `WAYLAND_DISPLAY` or `DISPLAY`; returns only `XDG_RUNTIME_DIR, DBUS_SESSION_BUS_ADDRESS, WAYLAND_DISPLAY, DISPLAY, XAUTHORITY, XDG_CURRENT_DESKTOP, XDG_SESSION_TYPE` (those present).
- `choose_tool(env, session_type, which=shutil.which) -> list[str] | str`: argv template with `{out}` for the file, or a reason. KDE in `XDG_CURRENT_DESKTOP` → `["spectacle", "-b", "-i", "-n", "-f", "-o", "{out}"]`; x11 → `["import", "-window", "root", "{out}"]`; wayland and `XDG_CURRENT_DESKTOP` in sway/Hyprland/wlroots → `["grim", "{out}"]`; else `"unsupported_desktop"`; binary missing → `"tool_missing"`.
- `class Capturer(runner, state_dir, which, uid_of)` with `capture(kid: str, session: Session | None) -> ScreenshotResult` (ts filled by caller → returns `(ok, reason, image_b64)` tuple; name it `capture(kid, session) -> tuple[bool, str, str]`) and `notify(kid, session, text) -> None`.
  - `session is None` or `session.type not in ("wayland","x11")` or `session.state not in ("active",)` and not locked → `no_session`; `session.locked` → `locked`.
  - temp dir `<state_dir>/shot-XXXX` (mkdtemp, chown kid, 0700), run `runuser -u <kid> -- env K=V... <tool>` with timeout 10 s, then `magick|convert <png> -resize 1280x> -quality 70 <jpg>` (as root on the file), read, base64; any non-zero exit, timeout or missing/empty output → `failed`; `shutil.rmtree` in `finally`.
  - `notify`: `runuser -u <kid> -- env ... notify-send -a "Screen time" "Screen time" <text>`; failures logged.
- `runner(argv, timeout) -> int` default via `subprocess.run(..., env={LANGUAGE: C...})`, output discarded.

- [ ] Tests with a fake `/proc` tree (environ files with NUL separators), a fake runner that writes the output file, `which` fakes: env selection by session id; tool choice per desktop (KDE wayland, KDE x11, openbox x11, sway, GNOME wayland → unsupported, spectacle missing → tool_missing); locked → `locked` and runner never called; online → `no_session`; runner writes nothing → `failed`; success → base64 of the converted file, temp dir gone; the tool argv starts with `runuser -u kid-a -- env` and contains `WAYLAND_DISPLAY=`; notify argv. Run → FAIL.
- [ ] Implement. Run → PASS.
- [ ] Commit `feat(agent): capture the kid's screen as the kid`.

### Task 3: Agent wiring, packaging, version

**Files:** Modify `tk-agent/tk_agent/agent.py`, `main.py`, `tk-agent/packaging/install.sh`, `PKGBUILD`, `pyproject.toml`; tests `test_agent.py`, `test_install.py`.

**Interfaces — Consumes:** Task 1 topics/payloads, Task 2 `Capturer`. **Produces:** `Agent(..., capturer=None)`; subscribes `topics.screenshot_take(host, "+")` with `retained=False` when a capturer is given.

- [ ] Tests (fake bus, fake capturer): request for a kid on this PC with fresh ts → result published to `topics.screenshot(host, kid)`, `retain=False`, same `ts`, image from capturer; notify called only when `notify != ""` and ok; stale ts (> `ACTION_MAX_AGE_S`) / kid not on this PC / malformed → nothing published; a second request while one runs → ignored. The capture runs on a worker thread (`threading.Thread(daemon=True)`), tests join it via an injectable `spawn`.
- [ ] install.sh: deps add Debian `imagemagick libnotify-bin`, Fedora `ImageMagick libnotify`, Arch `imagemagick libnotify`; plus `kde-spectacle` (Debian) / `spectacle` (Fedora, Arch) when `plasmashell` is on PATH; `grim` when `sway` or `Hyprland` is on PATH. Test via the existing install tests' logging package-manager stubs.
- [ ] PKGBUILD `depends` add `imagemagick libnotify`, `optdepends` `spectacle: screenshots on Plasma`, `grim: screenshots on wlroots desktops`; version 0.6.0 in pyproject and PKGBUILD.
- [ ] Run tk-agent suite → PASS. Commit `feat(agent): screenshots on request (0.6.0)`.

### Task 4: Add-on entities and flow

**Files:** Modify `tk-budget/tk_budget/discovery.py`, `service.py`; tests `test_service.py`.

**Interfaces — Produces:**
- `discovery.screenshot_entities(kid, hosts: list[str], lang) -> list[(topic, payload)]` on `_parents_device`: select `screenshot_host` (options = hosts, or `["—"]` if none; `command_topic=set_topic(kid,"screenshot_host")`, `state_topic=topics.screenshot_status(kid)` with `value_template="{{ value_json.host }}"`), button `screenshot` (`command_topic=topics.cmd(kid)`, payload `Cmd(op="screenshot")`), image `screenshot` (`image_topic=topics.screenshot_image(kid)`, `image_encoding: b64`, `content_type: image/jpeg`), sensor `screenshot_status` (`state_topic=topics.screenshot_status(kid)`, `value_template="{{ value_json.text }}"`). `discovery.screenshot_topics(kid)`.
- Service: `features["screenshot"]` on → announce (and re-announce when the kid's host set grows), off → clear topics and ignore `screenshot` cmds. Selected host kept in memory (default: most recently seen host). Status published (not retained) as JSON `{host, text}` to `topics.screenshot_status(kid)`.
- Press: checks in order — feature on; host chosen; host not offline and the kid's last sessions report there has `count > 0` and `kind in (wayland, x11)` (else text `"<host>: not logged in"`); last press < 10 s ago → `"<host>: please wait"`. Then status `"waiting for <host> …"`, publish `Screenshot(ts, notify)` to `screenshot_take(host, kid)` (`retain=False`), `notify` = the text in the add-on language or `""` when `screenshot_notify_kid` is off, start a 15 s timer (injectable `timer(seconds, fn)`, default `threading.Timer`) → if still waiting `"<host>: no answer"`.
- Result (subscribe `timekpr/+/+/screenshot`, retained=False): only for the pending ts; ok → publish image (`retain=False`) and status `"<host> · HH:MM"`; else status by reason: locked "screen locked", no_session "not logged in", unsupported_desktop "not possible on this desktop", tool_missing "screenshot tool missing", failed "failed". German texts for lang de ("Bildschirm gesperrt", "nicht angemeldet", "auf diesem Desktop nicht möglich", "Screenshot-Programm fehlt", "fehlgeschlagen", "warte auf <host> …", "bitte kurz warten", "keine Antwort").

- [ ] Tests for each line above (feature off → topics cleared and cmd ignored; select options; not logged in; rate limit; request payload and notify text en/de/off; timeout; result ok → image + status; result with other ts ignored; reason texts). Run → FAIL; implement; PASS.
- [ ] Commit `feat(budget): screenshot entities and flow`.

### Task 5: Card, docs, version

**Files:** Modify `tk-budget/tk_budget/cards.py` (`experimental_card`, `default_ids`, texts), `docs/cards/` via `scripts/gen-cards.py`, `tk-budget/config.yaml` (0.20.0), `tk-budget/tests/test_main.py`, translations if the screenshot field descriptions say "coming later", `README.md`, `CHANGELOG.md`; tests `test_cards.py`.

- [ ] Tests: with `screenshot` on and the four ids known, the card has the select, the button (confirmation-free), the status and a `picture-entity` of `image.tk_<kid>_screenshot` (builtin) / the same inside the Mushroom stack; `default_ids` contains the four objects; with only `screenshot` on the card is not None (replaces `test_screenshot_switch_alone_gives_no_card_in_step_1`). Run → FAIL; implement; PASS. Regenerate `docs/cards/`.
- [ ] README Experimental table: screenshot row describes the feature, the desktop table (Plasma verified; other X11 via ImageMagick; wlroots via grim; GNOME Wayland not possible), the notification switch, the privacy note (nothing stored, no history), "needs tk-agent 0.6.0". CHANGELOG: add-on 0.20.0 + tk-agent 0.6.0. Version bump + test. Link check.
- [ ] All three suites PASS. Commit `feat: screenshot on demand in the Experimental card (add-on 0.20.0)`.
