#!/usr/bin/env bash
# Spike probe for screenshots on demand (throwaway, experimental features step 2).
#
# Usage (as root, on a Plasma PC where the kid is logged in and the screen is unlocked):
#   spike/probe-screenshot.sh <kid-user> [--keep]
#
# The kid WILL see two test notifications ("tk-probe ...") and the screen is captured twice.
# Tell the kid beforehand, or run it with a test user. Pictures are deleted at the end unless
# --keep is given (then their path is printed; look at them, then delete them).
#
# It answers: does spectacle, started by root for the kid's session, take a full screenshot without
# a dialog (a) via runuser with the session's environment and (b) via systemd-run in the kid's
# user manager; and does notify-send reach the kid's notification centre both ways.
#
# Replace real host and user names with <client-host> / <kid-user> before pasting the output.

set -u

if [[ $EUID -ne 0 ]]; then
    echo "probe-screenshot.sh: must run as root" >&2
    exit 1
fi
if [[ $# -lt 1 ]]; then
    echo "usage: $0 <kid-user> [--keep]" >&2
    exit 2
fi
KID="$1"
KEEP="${2:-}"
UID_KID="$(id -u "$KID" 2>/dev/null)" || { echo "no such user: $KID" >&2; exit 2; }

section() { printf '\n=== %s ===\n' "$1"; }

section "versions"
for b in spectacle plasmashell kwin_wayland notify-send magick identify convert runuser systemd-run; do
    if command -v "$b" >/dev/null; then
        printf '%-14s %s\n' "$b" "$("$b" --version 2>&1 | head -1)"
    else
        printf '%-14s MISSING\n' "$b"
    fi
done

section "sessions of $KID"
loginctl list-sessions --no-legend 2>&1 | awk -v u="$KID" '$3 == u'
for s in $(loginctl list-sessions --no-legend | awk -v u="$KID" '$3 == u {print $1}'); do
    loginctl show-session "$s" -p Id -p Type -p Class -p State -p Active -p LockedHint -p Remote -p Display -p Desktop
    echo
done

section "environment from the kid's plasmashell"
PID="$(pgrep -u "$UID_KID" -x plasmashell | head -1)"
if [[ -z "$PID" ]]; then
    echo "no plasmashell process of $KID: is the kid logged in to Plasma?"
    exit 1
fi
echo "plasmashell pid $PID"
declare -a ENVV=()
while IFS= read -r -d '' kv; do
    case "$kv" in
        XDG_RUNTIME_DIR=*|DBUS_SESSION_BUS_ADDRESS=*|WAYLAND_DISPLAY=*|DISPLAY=*|XAUTHORITY=*|XDG_CURRENT_DESKTOP=*|XDG_SESSION_TYPE=*)
            ENVV+=("$kv"); echo "$kv" ;;
    esac
done < "/proc/$PID/environ"

DIR="$(mktemp -d /tmp/tk-probe-shot.XXXXXX)"
chown "$KID" "$DIR"
chmod 700 "$DIR"

show_picture() {
    local f="$1"
    if [[ -s "$f" ]]; then
        printf 'file: %s bytes; ' "$(stat -c %s "$f")"
        if command -v magick >/dev/null; then magick identify "$f"; elif command -v identify >/dev/null; then identify "$f"; else echo; fi
    else
        echo "no picture written"
    fi
}

section "(a) spectacle via runuser + copied environment"
start=$(date +%s.%N)
timeout 15 runuser -u "$KID" -- env "${ENVV[@]}" spectacle -b -n -f -o "$DIR/a.png" 2>&1 | tail -5
echo "exit ${PIPESTATUS[0]}, $(echo "$(date +%s.%N) - $start" | bc 2>/dev/null || echo '?') s"
show_picture "$DIR/a.png"

section "(b) spectacle via systemd-run in the kid's user manager"
start=$(date +%s.%N)
timeout 15 systemd-run --user --machine="$KID@" --wait --pipe --quiet \
    spectacle -b -n -f -o "$DIR/b.png" 2>&1 | tail -5
echo "exit ${PIPESTATUS[0]}, $(echo "$(date +%s.%N) - $start" | bc 2>/dev/null || echo '?') s"
show_picture "$DIR/b.png"

section "(c) notification via runuser"
timeout 10 runuser -u "$KID" -- env "${ENVV[@]}" notify-send -a "Screen time" "tk-probe (a)" "test notification via runuser" 2>&1 | tail -3
echo "exit ${PIPESTATUS[0]} - did the kid's screen show 'tk-probe (a)'?"

section "(d) notification via systemd-run"
timeout 10 systemd-run --user --machine="$KID@" --wait --pipe --quiet \
    notify-send -a "Screen time" "tk-probe (b)" "test notification via systemd-run" 2>&1 | tail -3
echo "exit ${PIPESTATUS[0]} - did the kid's screen show 'tk-probe (b)'?"

section "scaling test"
SRC="$DIR/a.png"; [[ -s "$SRC" ]] || SRC="$DIR/b.png"
if [[ -s "$SRC" ]]; then
    IM="magick"; command -v magick >/dev/null || IM="convert"
    "$IM" "$SRC" -resize '1280x>' -quality 70 "$DIR/small.jpg" 2>&1 | tail -2
    show_picture "$DIR/small.jpg"
else
    echo "skipped: no picture"
fi

section "result"
if [[ "$KEEP" == "--keep" ]]; then
    echo "pictures kept in $DIR - look at them, then: rm -r $DIR"
else
    rm -rf "$DIR"
    echo "pictures deleted"
fi
echo "Please also say: did a dialog or a 'screenshot taken' popup appear on the kid's screen?"
