# Active window on the parents' dashboard (design)

Approved 2026-12-14: "2. (App Titel Erkennung, aktuelles Titel im Eltern dashboard anzeigen)", then "go on with 2" after the proposal "first only show it, as an experimental option".

## Intent

Parents see which window a kid has in front: the window title (e.g. "Krunker.io – Mozilla Firefox") and the program. This first step only shows it. Counting matching titles as PlayTime is a later step, once parents see which titles actually come up.

## Decisions

- **Experimental option `window_title`**, off by default. Window titles can show private things, so like screenshots it is off unless a parent turns it on. When it is off, no entity and nothing on the dashboard, and the agents read nothing.
- **Transport.**
  - `Settings.window_title` (bool) tells the agents to read.
  - `Sessions.window` / `Sessions.window_app` carry the title and program of the kid's active window on that PC, "" if unknown.
  - Old agents and add-ons ignore the fields.
- **Reading, as the kid in the kid's graphical session.** The agent reads only while the session is active and unlocked, on every tick (45 s). It uses the same environment and `setpriv` as screenshots.
  - **KDE Plasma (Wayland and X11):** a two-line KWin script, loaded over the session bus with `dbus-send`, prints `TKWIN <random token> {"t": title, "a": app}`. The agent (root) reads that line from the journal, matched on the kid's uid and KWin's process name. The token is random per read, so the kid cannot fake the line. KWin 6 has `workspace.activeWindow`; KWin 5 has `activeClient`.
  - **Other X11 desktops:** `xprop` for `_NET_ACTIVE_WINDOW`, then `_NET_WM_NAME` and `WM_CLASS`.
  - **Elsewhere** (GNOME on Wayland, wlroots): nothing; the sensor shows no window.
  - Titles are cut to 200 characters, and control characters are removed.
- **Add-on.**
  - A sensor "Active window" per kid on the parents' device. Its state is the title of the first PC (by name) where the kid's session reports one, or `none`. Its attributes are `app`, `host` and `by_host` (title and app per PC).
  - The experimental card gets a row with it.
  - Each `where` entry of "Presence" gets `window` and `window_app`.

## Non-goals

- Counting titles as PlayTime (next step).
- GNOME on Wayland, which offers no way to read the active window without an extension.
- Keeping a history of titles.
