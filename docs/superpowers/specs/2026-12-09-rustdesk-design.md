# RustDesk as the remote connector (experimental)

Approved 2026-12-09.

## Intent

Parents want to look at and control a kid's desktop from the "Experimental" card. x11vnc (X11) and
krdp (Plasma Wayland) work, but krdp needs manual setup in the kid's session. RustDesk's
unattended Wayland build (`rustdesk-unattended-wayland`, tested on Arch) works for X11 and
Wayland without anyone at the PC. It should be set up by `setup-kid-pc.sh` and be reached by the
card's link, directly in the home network.

## Goals

- `setup-kid-pc.sh` installs and configures RustDesk 1.5.3 (unattended Wayland build) on Arch,
  Debian/Ubuntu and Fedora (x86_64), with direct IP access and a fixed password.
- The card's remote link switches by itself: while RustDesk accepts direct connections on the PC,
  the link is `rustdesk://connect/<remote_host>:<port>` for any graphical session; otherwise RDP
  or VNC as today. No new protocol field.

## Non-goals / anti-goals

- No RustDesk ID/relay server (public or own); direct LAN access only.
- No password in the link (it would be readable in MQTT and on the dashboard); the RustDesk app
  remembers it after the first connection.
- No newer RustDesk versions (1.5.4 and 1.5.5 ship no unattended build), no other architectures.

## Approaches considered

1. Config entry `[remote] rustdesk = yes` written by the setup script; link in a new second field.
2. Agent detects RustDesk itself.
3. RustDesk replaces the RDP/VNC link.

Picked by the user: **3 with automatic detection (2)**: the link switches to RustDesk while it is
there and back when it is gone ("automatic switch ... charming"). Detection is a local TCP connect
to the direct-access port, because it checks exactly what the link needs.

## Decisions

### Agent (0.7.0)

- `[remote] rustdesk_port` (default 21118, 1..65535).
- Detection: TCP connect to `127.0.0.1:<rustdesk_port>`, timeout 0.5 s, result cached 60 s.
- `connect_url(cfg, kid, s, rustdesk)`: graphical session (x11 or wayland) and `rustdesk` true →
  `rustdesk://connect/<remote_host>:<rustdesk_port>`; otherwise as today. Empty without
  `remote_host` as today.

### Add-on (0.21.0)

- The link redirector (`links.py`) also allows the `rustdesk` scheme.

### Setup script

- After yes to "Prepare remote access ...?" it asks "Use RustDesk (X11 and Wayland, no one needed at
  the PC)? [Y/n]". Yes → RustDesk only; no → x11vnc/krdp as today. `--rustdesk` chooses RustDesk
  (implies remote access). x86_64 only; elsewhere a failure line and nothing installed.
- Install (skipped if `/usr/share/rustdesk/rustdesk` exists):
  - Arch: AUR `rustdesk-unattended-wayland`, through the AUR build helper that builds
    timekpr-next (generalised to any AUR package).
  - Debian/Ubuntu: download
    `https://github.com/rustdesk/rustdesk/releases/download/1.5.3/rustdesk-unattended-wayland-1.5.3-x86_64.deb`,
    check sha256 `708f390c46c357b72255ed6a1560da644c8381c51dd9b108cbf2a3ceca733e0d`,
    `apt-get install -y ./<file>` (its postinst installs and starts the service).
  - Fedora (best effort): same download and check; `dnf install` the runtime libraries
    (bsdtar, gtk3, libxcb, libXfixes, alsa-lib, libva, libdrm, mesa-libEGL, mesa-libGLES,
    gstreamer1-plugins-base, pipewire-gstreamer, xdotool, curl); unpack `data.tar.*` to `/` as the
    PKGBUILD does; install `/usr/share/rustdesk/files/systemd/rustdesk.service` to
    `/usr/lib/systemd/system/` with `ExecStop=/usr/bin/pkill`; link `/usr/bin/rustdesk`.
- Configure: `uinput` in `/etc/modules-load.d/uinput.conf` and `modprobe uinput`;
  `systemctl enable --now rustdesk`; `rustdesk --option direct-server Y`; password from
  `TK_RUSTDESK_PASSWORD` or asked (Enter keeps the current one on a re-run), set with
  `rustdesk --password`; firewalld/ufw: open 21118/tcp.
- Check: `rustdesk --option direct-server` must print `Y`; otherwise a failure line telling to
  switch on "Enable direct IP access" in RustDesk's security settings. The summary lists the
  RustDesk connection.

## Left to the builder

Waiting for the service to come up before `--option` (short retry loop), wording of messages,
test structure.

## Change 2026-12-09: release packages 1.5.5 instead of the unattended build

The partner pointed to rustdesk/rustdesk#17089: since 1.5.4 every Linux package (deb, rpm,
pkg.tar.zst) ships DRM capture behind the option `allow-drm-capture` (off by default), replacing
`rustdesk-unattended-wayland`. No distribution ships RustDesk, so the setup script installs the
1.5.5 release package for the family (`rustdesk-1.5.5-x86_64.deb`, `rustdesk-1.5.5-0.x86_64.rpm`,
`rustdesk-1.5.5-0-x86_64.pkg.tar.zst`, each with a pinned sha256) through apt-get/dnf/pacman, and
sets `allow-drm-capture Y` next to `direct-server Y`. This replaces the AUR build, the 1.5.3 deb and
the Fedora hand-unpacking above. An RustDesk already installed (for example the unattended build)
is kept and only configured. If no package script installed the service, the script copies
`/usr/share/rustdesk/files/rustdesk.service` to `/etc/systemd/system/`.

## Unverified (to check on real PCs)

`--option`/`--password` may need RustDesk's per-session server process; the hostname:port form of
the link; Fedora runtime libraries.
