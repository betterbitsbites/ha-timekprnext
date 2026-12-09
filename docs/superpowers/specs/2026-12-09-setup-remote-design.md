# setup-kid-pc.sh: remote access (short design)

Approved by the human partner on 2026-12-09 ("ja, erst fernzugriff, dann screenshot").

## Intent

The experimental option **Remote connect links** (`remote_connect`) only works if the kid's PC runs a
remote-desktop server: the agent reports `vnc://<host>:<5900 + display>` for X11 sessions and
`rdp://<kid>@<host>:3389` for Wayland sessions, but installs nothing. The setup script should prepare
the PC so that the link opens the kid's desktop.

## Goals, non-goals

- Goal: an optional step "Remote access" in `setup-kid-pc.sh`; off by default (the feature is experimental).
  `--remote` switches it on, `--no-remote` stops the question; with `--yes` it is off unless `--remote`.
- Goal: X11 → x11vnc, ready to use. Plasma Wayland → krdp installed, plus the one manual step it needs.
- Non-goal: the screenshot (next step), firewall rules other than firewalld/ufw being active,
  VNC over the internet, RDP for X11 sessions.
- Anti-goal: a VNC server without a password (it would be open to the whole LAN).

## Approaches

1. **systemd template service `tk-x11vnc@<display>`** running `x11vnc -display :<n> -auth guess`
   as root on port `5900 + n`, enabled for display 0. Survives logouts and reboots, matches the agent's
   port rule. **Chosen.**
2. x11vnc started per user session (autostart file): only works while logged in, depends on the
   desktop's autostart, cannot be managed from root. Rejected.
3. Another VNC server (TigerVNC `x0vncserver`): also fine, but x11vnc is packaged everywhere
   (apt, dnf, pacman) and needs no per-user config. Rejected.

## Design

- **Detection:** X11 if `/usr/share/xsessions/*.desktop` exist; Plasma Wayland if
  `/usr/share/wayland-sessions/plasma*.desktop` exists. Both can apply; each gets its part.
- **x11vnc:** install the distribution package `x11vnc`; write `/etc/tk-x11vnc.passwd` (mode 600, the
  password only, written with a shell builtin, never on a command line); write
  `/etc/systemd/system/tk-x11vnc@.service`; `systemctl daemon-reload`, `enable --now tk-x11vnc@0`.
  Password from `TK_VNC_PASSWORD`, else asked (silent); Enter keeps an existing one. `--yes` without a
  password and without an existing file → `[FAIL]` (not essential), nothing installed for VNC.
  VNC uses only the first 8 characters of a password: say so.
- **Firewall:** if firewalld is active, open 5900–5909/tcp permanently; if ufw is active, `ufw allow
  5900:5909/tcp`. Say what was opened.
- **krdp:** install the package `krdp` (apt/dnf/pacman); its user and password live in the kid's
  KWallet, so the checklist says: log in as the kid once, System Settings → Remote Desktop → enable,
  add a user and password. Install failure is not essential.
- **Checklist:** a line "Experimental → Remote connect links on" and, for the parent's PC, "Remmina
  or KRDC opens the links".
- Remote failures never make the exit code 1.

## Left to the builder

Exact unit options beyond `-forever -shared -noxdamage`, message wording, test shape.
