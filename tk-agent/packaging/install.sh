#!/bin/sh
# Install tk-agent from this repository checkout on any systemd Linux:
# Arch and derivatives (Manjaro, EndeavourOS, CachyOS, ...), Debian/Ubuntu and derivatives, Fedora.
#
#   sudo sh tk-agent/packaging/install.sh              install or upgrade (keeps /etc/tk-agent.conf)
#   sudo sh tk-agent/packaging/install.sh --no-deps    skip the package manager (other distributions)
#   sudo sh tk-agent/packaging/install.sh --uninstall  remove code and unit (keeps config and state)
#
# On Arch-based systems the package (makepkg -si in this directory) is the alternative; use one of
# the two, not both. TK_ROOT and TK_OS_RELEASE are for tests only.
set -eu

ROOT="${TK_ROOT:-}"
OS_RELEASE="${TK_OS_RELEASE:-/etc/os-release}"
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
LIB="/usr/local/lib/tk-agent"
UNIT="/etc/systemd/system/tk-agent.service"
DOC="/usr/local/share/doc/tk-agent"
CONF="/etc/tk-agent.conf"

say() { printf 'tk-agent: %s\n' "$*"; }
die() { printf 'tk-agent: %s\n' "$*" >&2; exit 1; }

family() {
    ID="" ID_LIKE=""
    [ -r "$OS_RELEASE" ] && . "$OS_RELEASE"
    for id in $ID $ID_LIKE; do
        case "$id" in
            arch) echo arch; return ;;
            debian|ubuntu) echo debian; return ;;
            fedora) echo fedora; return ;;
        esac
    done
    echo unknown
}

timekpr_hint() {
    case "$1" in
        arch) echo "from the AUR: timekpr-next (e.g. yay -S timekpr-next or pamac build timekpr-next)" ;;
        debian) echo "sudo apt install timekpr-next (Ubuntu 26.04: its own package is broken, add the author's PPA first: sudo add-apt-repository ppa:mjasnik/ppa)" ;;
        fedora) echo "Fedora has no package; e.g. the COPR johanh/timekpr-next (sudo dnf copr enable johanh/timekpr-next && sudo dnf install timekpr-next), or upstream: https://launchpad.net/timekpr-next" ;;
        *) echo "see https://launchpad.net/timekpr-next" ;;
    esac
}

# screenshots on request: ImageMagick (scaling, X11 capture) and notify-send everywhere; the capture
# tool of the desktops that are installed (spectacle for Plasma, grim for wlroots compositors); xprop
# for the active window on X11 without Plasma (Plasma is read through KWin)
shot_pkgs() {
    case "$1" in
        arch) p="imagemagick libnotify" spec=spectacle xprop=xorg-xprop ;;
        debian) p="imagemagick libnotify-bin" spec=kde-spectacle xprop=x11-utils ;;
        fedora) p="ImageMagick libnotify" spec=spectacle xprop=xprop ;;
    esac
    if command -v plasmashell >/dev/null 2>&1; then p="$p $spec"
    elif command -v Xorg >/dev/null 2>&1; then p="$p $xprop"; fi
    if command -v sway >/dev/null 2>&1 || command -v Hyprland >/dev/null 2>&1; then p="$p grim"; fi
    echo "$p"
}

install_deps() {
    case "$1" in
        # shellcheck disable=SC2046  # word splitting of the package list is intended
        arch) pacman -S --needed --noconfirm python python-paho-mqtt $(shot_pkgs arch) ;;
        debian) apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-paho-mqtt $(shot_pkgs debian) ;;
        fedora) dnf install -y python3 python3-paho-mqtt $(shot_pkgs fedora) ;;
        *) die "unknown distribution: install python3 (3.10+) and paho-mqtt yourself, then run again with --no-deps" ;;
    esac
}

systemd_live() { [ -z "$ROOT" ] && [ -d /run/systemd/system ]; }

do_install() {
    deps="$1" fam="$(family)"
    if [ -z "$ROOT" ]; then
        [ "$(id -u)" = 0 ] || die "run as root (sudo)"
        if [ "$fam" = arch ] && pacman -Qq tk-agent >/dev/null 2>&1; then
            die "tk-agent is installed as a pacman package; upgrade it with makepkg -si instead"
        fi
    fi
    [ "$deps" = yes ] && install_deps "$fam"

    rm -rf "$ROOT$LIB"
    install -d "$ROOT$LIB/tk_agent" "$ROOT$LIB/tk_protocol"
    install -m644 "$REPO"/tk-agent/tk_agent/*.py "$ROOT$LIB/tk_agent/"
    install -m644 "$REPO"/protocol/tk_protocol/*.py "$ROOT$LIB/tk_protocol/"
    if command -v python3 >/dev/null 2>&1; then
        python3 -m compileall -q -d "$LIB" "$ROOT$LIB" >/dev/null || true
    fi
    install -Dm644 "$REPO/tk-agent/packaging/tk-agent.service" "$ROOT$UNIT"
    install -Dm644 "$REPO/tk-agent/packaging/tk-agent.conf.example" "$ROOT$DOC/tk-agent.conf.example"
    if [ -e "$ROOT$CONF" ]; then
        say "keeping $CONF"
    else
        install -Dm600 "$REPO/tk-agent/packaging/tk-agent.conf.example" "$ROOT$CONF"
        say "created $CONF from the example: fill in the MQTT broker and user"
    fi

    if ! command -v timekpra >/dev/null 2>&1 && [ -z "$ROOT" ]; then
        say "timekpr-next is not installed yet: $(timekpr_hint "$fam")"
    fi
    if systemd_live; then
        systemctl daemon-reload
        if systemctl is-active --quiet tk-agent; then
            systemctl restart tk-agent && say "restarted tk-agent"
        else
            say "next: edit $CONF, then: sudo systemctl enable --now tk-agent"
        fi
    fi
    say "installed to $LIB"
}

do_uninstall() {
    if [ -z "$ROOT" ]; then [ "$(id -u)" = 0 ] || die "run as root (sudo)"; fi
    if systemd_live; then systemctl disable --now tk-agent 2>/dev/null || true; fi
    rm -rf "$ROOT$LIB" "$ROOT$DOC"
    rm -f "$ROOT$UNIT"
    if systemd_live; then systemctl daemon-reload; fi
    say "removed; kept $CONF and /var/lib/tk-agent (delete them by hand if wanted)"
}

case "${1:-}" in
    "") do_install yes ;;
    --no-deps) do_install no ;;
    --uninstall) do_uninstall ;;
    --detect) family ;;
    *) die "usage: install.sh [--no-deps | --uninstall]" ;;
esac
