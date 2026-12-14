#!/usr/bin/env bash
# setup-kid-pc.sh: make a kid's PC ready for ha-timekprnext in one step.
#
#   curl -fsSL https://github.com/betterbitsbites/ha-timekprnext/raw/main/setup-kid-pc.sh -o setup.sh
#   sudo bash setup.sh
#
# Installs and enables Timekpr-nExT, picks (or creates) the kid accounts, opens timekpr's own limits
# for them (tk-budget sets the real time left), switches PlayTime on, optionally counts Minecraft as
# PlayTime, installs tk-agent (tk-agent/packaging/install.sh), writes /etc/tk-agent.conf, tests the
# connection to the MQTT broker and tk-budget, and lists what is left to do in Home Assistant.
# Run it again to add a kid or change the broker. See --help.
#
# TK_ROOT, TK_OS_RELEASE and TK_WAIT_S are for tests only.

SETUP_VERSION=1
GITHUB_REPO="betterbitsbites/ha-timekprnext"
README_URL="https://github.com/$GITHUB_REPO#readme"

ROOT="${TK_ROOT:-}"
OS_RELEASE="${TK_OS_RELEASE:-/etc/os-release}"
WAIT_S="${TK_WAIT_S:-120}"
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

KIDS=()
CREATE_KID=0
ALLOW_ADMIN=0
YES=0
REMOTE=ask
REMOTE_DONE=0
REMOTE_KRDP=0
RUSTDESK=ask
RUSTDESK_DONE=0
RUSTDESK_NO_PW=0  # RustDesk set up without a password: stays open in the checklist
RUSTDESK_ID=""
BROKER=""
PORT=""
MQTT_USER=""
MQTT_PASSWORD=""
REF=""
NO_TEST=0
SRC=""
FAILED=()
ESSENTIAL_FAILED=0
MQTT_OK=0
BUDGET_OK=0

# --- output -----------------------------------------------------------------------------------------

if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
    C_OK=$'\e[32m' C_SKIP=$'\e[33m' C_FAIL=$'\e[31m' C_HEAD=$'\e[1m' C_END=$'\e[0m'
else
    C_OK="" C_SKIP="" C_FAIL="" C_HEAD="" C_END=""
fi

head1() { printf '\n%s== %s ==%s\n' "$C_HEAD" "$*" "$C_END"; }
info() { printf '       %s\n' "$*"; }
ok() { printf '%s[ OK ]%s %s\n' "$C_OK" "$C_END" "$*"; }
skip() { printf '%s[SKIP]%s %s\n' "$C_SKIP" "$C_END" "$*"; }
# fail MESSAGE [essential]: an essential failure makes the exit code non-zero
fail() {
    printf '%s[FAIL]%s %s\n' "$C_FAIL" "$C_END" "$1"
    FAILED+=("$1")
    [[ "${2:-}" == essential ]] && ESSENTIAL_FAILED=1
    return 0
}
die() { printf 'setup-kid-pc: %s\n' "$*" >&2; exit 1; }

# ask_yn QUESTION DEFAULT(y|n): 0 for yes. With --yes the default is taken without asking.
ask_yn() {
    local q="$1" def="$2" a
    if [[ "$YES" == 1 ]]; then
        [[ "$def" == y ]]
        return
    fi
    if [[ "$def" == y ]]; then q="$q [Y/n] "; else q="$q [y/N] "; fi
    read -r -p "$q" a || a=""
    a="${a:-$def}"
    [[ "$a" == [yYjJ]* ]]
}

# ask VAR QUESTION DEFAULT: read a value with a shown default (--yes: the default)
ask() {
    local __var="$1" q="$2" def="$3" a=""
    if [[ "$YES" != 1 ]]; then
        read -r -p "$q [$def]: " a || a=""
    fi
    printf -v "$__var" '%s' "${a:-$def}"
}

usage() {
    cat <<EOF
setup-kid-pc.sh (version $SETUP_VERSION): set up a kid's PC for ha-timekprnext. Run as root.

  sudo bash setup-kid-pc.sh [options]

Without options it asks for everything, with a default for each question.

Options:
  --kid NAME          a Linux user to limit (repeatable); asked if not given
  --create-kid        create kid accounts that do not exist yet without asking
  --allow-admin-kid   accept an administrator account (wheel/sudo/admin, uid < 1000) as a kid
  --games LIST        count these game groups as PlayTime, no others (comma-separated):
                      minecraft, steam, wine, emulators, roblox, gamescope
  --no-games          do not ask about games; count none
  --minecraft         count Minecraft (Java launchers) as PlayTime for the kids
  --no-minecraft      do not count Minecraft
  --remote            prepare remote access for the experimental remote links (asks: RustDesk, or VNC
                      for X11 and krdp for Plasma)
  --rustdesk          remote access with RustDesk (X11 and Wayland; direct access in the home network)
  --no-remote         do not ask about remote access
  --broker HOST       MQTT broker (default: homeassistant.local, or the value in /etc/tk-agent.conf)
  --port N            MQTT port (default: 1883)
  --user NAME         MQTT user (default: tk-agent)
  --yes               no questions: take every default (needs --kid)
  --ref TAG           install tk-agent from this release tag or branch instead of the latest release
  --no-test           skip the connection test
  --help              this text

Secrets are never options (they would end up in the shell history):
  TK_MQTT_PASSWORD    MQTT password (default: tkagent, or the one in /etc/tk-agent.conf)
  TK_KID_PASSWORD     password for kid accounts this script creates
  TK_VNC_PASSWORD     VNC password for remote access (only the first 8 characters count)
  TK_RUSTDESK_PASSWORD  RustDesk password for remote access
EOF
}

parse_args() {
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --kid) [[ $# -ge 2 ]] || die "--kid needs a name"
                   valid_kid "$2" || die "'$2' is not a valid kid name (lower case letters, digits, - and _; starting with a letter or _)"
                   KIDS+=("$2"); shift ;;
            --create-kid) CREATE_KID=1 ;;
            --allow-admin-kid) ALLOW_ADMIN=1 ;;
            --games) [[ $# -ge 2 ]] || die "--games needs a list, e.g. steam,emulators"
                     games_option "$2"; shift ;;
            --no-games) set_games no ;;
            --minecraft) GAMES[minecraft]=yes ;;
            --no-minecraft) GAMES[minecraft]=no ;;
            --remote) REMOTE=yes ;;
            --no-remote) REMOTE=no ;;
            --rustdesk) REMOTE=yes; RUSTDESK=yes ;;
            --broker) [[ $# -ge 2 ]] || die "--broker needs a host"; BROKER="$2"; shift ;;
            --port) [[ $# -ge 2 ]] || die "--port needs a number"; PORT="$2"; shift ;;
            --user) [[ $# -ge 2 ]] || die "--user needs a name"; MQTT_USER="$2"; shift ;;
            --yes) YES=1 ;;
            --ref) [[ $# -ge 2 ]] || die "--ref needs a tag or branch"; REF="$2"; shift ;;
            --no-test) NO_TEST=1 ;;
            -h|--help) usage; exit 0 ;;
            *) die "unknown option: $1 (see --help)" ;;
        esac
        shift
    done
    if [[ "$YES" == 1 && ${#KIDS[@]} -eq 0 ]]; then
        die "--yes needs the kids: name them with --kid NAME"
    fi
    if [[ -n "$PORT" && ! "$PORT" =~ ^[0-9]+$ ]]; then
        die "--port must be a number"
    fi
}

# --- checks and source ------------------------------------------------------------------------------

family() {
    local ID="" ID_LIKE="" id
    # shellcheck disable=SC1090
    [[ -r "$OS_RELEASE" ]] && . "$OS_RELEASE"
    for id in $ID $ID_LIKE; do
        case "$id" in
            arch) echo arch; return ;;
            debian|ubuntu) echo debian; return ;;
            fedora) echo fedora; return ;;
        esac
    done
    echo unknown
}

check_system() {
    if [[ -z "$ROOT" ]]; then
        [[ $EUID -eq 0 ]] || die "run as root: sudo bash $0"
        [[ -d /run/systemd/system ]] || die "systemd is not running; tk-agent needs it"
    fi
    FAMILY="$(family)"
    ok "system: $FAMILY family, setup script version $SETUP_VERSION"
}

# download_progress URL FILE: like download, with a progress bar when stderr is a terminal
download_progress() {
    if [[ ! -t 2 ]]; then download "$1" "$2"
    elif command -v curl >/dev/null; then curl -fL --progress-bar "$1" -o "$2"
    elif command -v wget >/dev/null; then wget -q --show-progress "$1" -O "$2"
    else return 1; fi
}

download() {  # download URL FILE
    if command -v curl >/dev/null; then curl -fsSL "$1" -o "$2"
    elif command -v wget >/dev/null; then wget -q "$1" -O "$2"
    else return 1; fi
}

resolve_source() {
    if [[ -z "$REF" && -f "$SELF_DIR/tk-agent/packaging/install.sh" ]]; then
        SRC="$SELF_DIR"
        ok "tk-agent from this checkout: $SRC"
        return 0
    fi
    local tag="$REF" tmp
    if [[ -z "$tag" ]]; then
        tmp="$(mktemp)"
        if ! download "https://api.github.com/repos/$GITHUB_REPO/releases/latest" "$tmp"; then
            rm -f "$tmp"
            fail "cannot reach GitHub to find the latest release (network? curl or wget installed?)" essential
            return 1
        fi
        tag="$(sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' "$tmp" | head -1)"
        rm -f "$tmp"
        [[ -n "$tag" ]] || { fail "no release found on GitHub" essential; return 1; }
    fi
    WORK="$(mktemp -d)"
    trap 'rm -rf "$WORK"' EXIT
    if ! download "https://github.com/$GITHUB_REPO/archive/$tag.tar.gz" "$WORK/src.tar.gz" \
            || ! tar -xzf "$WORK/src.tar.gz" -C "$WORK"; then
        fail "cannot download ha-timekprnext $tag" essential
        return 1
    fi
    SRC="$(find "$WORK" -mindepth 1 -maxdepth 1 -type d | head -1)"
    if [[ ! -f "$SRC/tk-agent/packaging/install.sh" ]]; then
        fail "ha-timekprnext $tag has no tk-agent/packaging/install.sh; use --ref main" essential
        return 1
    fi
    ok "tk-agent from ha-timekprnext $tag"
}

# --- Timekpr-nExT -------------------------------------------------------------------------------------

# timekpra with English output: its texts are translated, and this script reads them
timekpra_c() { LANGUAGE=C LC_ALL=C.UTF-8 LANG=C.UTF-8 timekpra "$@"; }

# Build an AUR package as the parent who ran sudo (makepkg refuses root); root installs the build
# dependencies and the package, so nothing stops for a password. aur_install PKG [essential]
aur_install() {
    local pkg="$1" ess="${2:-}" u="${SUDO_USER:-}" dir deps file
    if [[ -z "$u" || "$u" == root ]] || ! id -u "$u" >/dev/null 2>&1; then
        fail "$pkg comes from the AUR and cannot be built as root: run with sudo from your normal account" "$ess"
        return 1
    fi
    pacman -S --needed --noconfirm base-devel git || { fail "pacman could not install base-devel git" "$ess"; return 1; }
    dir="$(mktemp -d)"
    chown "$u" "$dir"
    if ! runuser -u "$u" -- git clone --depth 1 "https://aur.archlinux.org/$pkg.git" "$dir/$pkg"; then
        fail "cannot clone $pkg from the AUR" "$ess"
        rm -rf "$dir"
        return 1
    fi
    deps="$(runuser -u "$u" -- bash -c "cd '$dir/$pkg' && makepkg --printsrcinfo" \
            | sed -n 's/^[[:space:]]*\(make\)\{0,1\}depends = \([^<>=]*\).*/\2/p' | tr '\n' ' ')"
    # shellcheck disable=SC2086
    if [[ -n "${deps// /}" ]] && ! pacman -S --needed --noconfirm $deps; then
        fail "pacman could not install the build dependencies: $deps" "$ess"
        rm -rf "$dir"
        return 1
    fi
    if ! runuser -u "$u" -- bash -c "cd '$dir/$pkg' && makepkg --noconfirm"; then
        fail "makepkg could not build $pkg" "$ess"
        rm -rf "$dir"
        return 1
    fi
    file="$(find "$dir/$pkg" -maxdepth 1 -name "$pkg-*.pkg.tar.*" ! -name '*-debug-*' | head -1)"
    if [[ -z "$file" ]] || ! pacman -U --noconfirm "$file"; then
        fail "cannot install the built $pkg package" "$ess"
        rm -rf "$dir"
        return 1
    fi
    rm -rf "$dir"
}

install_timekpr() {
    head1 "Timekpr-nExT"
    if command -v timekpra >/dev/null; then
        skip "Timekpr-nExT is installed"
    else
        case "$FAMILY" in
            debian)
                info "installing timekpr-next with apt"
                apt-get update && apt-get install -y timekpr-next \
                    || { fail "apt could not install timekpr-next" essential; return 1; } ;;
            fedora)
                info "Fedora has no timekpr-next package; the COPR johanh/timekpr-next is a third-party repository"
                if ! ask_yn "Enable the COPR johanh/timekpr-next and install timekpr-next?" y; then
                    fail "Timekpr-nExT not installed (COPR declined); see https://launchpad.net/timekpr-next" essential
                    return 1
                fi
                dnf install -y dnf-plugins-core && dnf copr enable -y johanh/timekpr-next \
                    && dnf install -y timekpr-next \
                    || { fail "dnf could not install timekpr-next" essential; return 1; } ;;
            arch)
                info "building timekpr-next from the AUR"
                aur_install timekpr-next essential || return 1 ;;
            *)
                fail "unknown distribution: install Timekpr-nExT yourself (https://launchpad.net/timekpr-next), then run again" essential
                return 1 ;;
        esac
        command -v timekpra >/dev/null || { fail "timekpra is still missing after the installation" essential; return 1; }
        ok "Timekpr-nExT installed"
    fi
    if systemctl enable --now timekpr; then
        ok "timekpr service enabled and running"
    else
        fail "cannot start the timekpr service (systemctl status timekpr)" essential
        return 1
    fi
}

# --- kids ---------------------------------------------------------------------------------------------

# The agent's rule for kid names (they become MQTT topic parts and entity ids).
valid_kid() { [[ "$1" =~ ^[a-z_][a-z0-9_-]*$ ]]; }

# An administrator (wheel/sudo/admin) or a system account (uid < 1000).
is_admin() {
    local uid g
    uid="$(id -u "$1" 2>/dev/null)" || return 1
    [[ "$uid" -lt 1000 ]] && return 0
    for g in $(id -nG "$1" 2>/dev/null); do
        [[ "$g" == wheel || "$g" == sudo || "$g" == admin ]] && return 0
    done
    return 1
}

timekpr_users() { command -v timekpra >/dev/null && timekpra_c --userlist 2>/dev/null | tail -n +2; }

list_candidates() {
    local tk name uid shell marks
    tk=" $(timekpr_users | tr '\n' ' ') "
    info "accounts on this PC ([admin] = administrator, [timekpr] = already known to timekpr):"
    while IFS=: read -r name _ uid _ _ _ shell; do
        [[ "$uid" =~ ^[0-9]+$ ]] || continue
        (( uid >= 1000 && uid < 60000 )) || continue
        [[ "$shell" == */nologin || "$shell" == */false ]] && continue
        marks=""
        is_admin "$name" && marks+=" [admin]"
        [[ "$tk" == *" $name "* ]] && marks+=" [timekpr]"
        info "  $name$marks"
    done < <(getent passwd)
}

# ensure_kid NAME: the account exists afterwards (created if allowed); 1 if not
ensure_kid() {
    local k="$1"
    if getent passwd "$k" >/dev/null; then
        return 0
    fi
    if [[ "$CREATE_KID" != 1 ]]; then
        if [[ "$YES" == 1 ]]; then
            fail "$k does not exist (add --create-kid to create it)" essential
            return 1
        fi
        ask_yn "The account $k does not exist. Create it?" y || { fail "$k does not exist" essential; return 1; }
    fi
    if ! useradd -m -s /bin/bash "$k"; then
        fail "cannot create the account $k" essential
        return 1
    fi
    if [[ -n "${TK_KID_PASSWORD:-}" ]]; then
        printf '%s:%s\n' "$k" "$TK_KID_PASSWORD" | chpasswd && ok "account $k created with the password from TK_KID_PASSWORD"
    elif [[ "$YES" != 1 ]]; then
        info "set a password for $k:"
        passwd "$k" || info "no password set; later: sudo passwd $k"
        ok "account $k created"
    else
        ok "account $k created without a password; set one: sudo passwd $k"
    fi
}

KIDS_FILE_REL="var/lib/tk-agent/setup-kids"

# The suggestion for "which accounts": the last choice (accounts that still exist), else the accounts
# timekpr already knows that are not administrators.
default_kids() {
    local f="$ROOT/$KIDS_FILE_REL" k out=()
    if [[ -s "$f" ]]; then
        for k in $(cat "$f"); do
            valid_kid "$k" && getent passwd "$k" >/dev/null && out+=("$k")
        done
    fi
    if [[ ${#out[@]} -eq 0 ]]; then
        for k in $(timekpr_users); do
            valid_kid "$k" && ! is_admin "$k" && out+=("$k")
        done
    fi
    echo "${out[*]}"
}

save_kids() {
    local f="$ROOT/$KIDS_FILE_REL"
    mkdir -p "$(dirname "$f")" && printf '%s\n' "${KIDS[*]}" > "$f"
}

choose_kids() {
    head1 "Kids"
    local wanted=() k picked=()
    if [[ ${#KIDS[@]} -eq 0 ]]; then
        list_candidates
        local line="" def
        def="$(default_kids)"
        printf 'Which accounts should timekpr limit (names separated by spaces)%s? ' "${def:+ [$def]}" >&2
        read -r line || line=""
        read -r -a wanted <<< "${line:-$def}"
    else
        wanted=("${KIDS[@]}")
    fi
    for k in "${wanted[@]}"; do
        if ! valid_kid "$k"; then
            fail "'$k' is not a valid kid name (lower case letters, digits, - and _; starting with a letter or _)" essential
            continue
        fi
        if getent passwd "$k" >/dev/null && is_admin "$k"; then
            if [[ "$ALLOW_ADMIN" == 1 ]]; then
                info "$k is an administrator; limited anyway (--allow-admin-kid)"
            elif [[ "$YES" == 1 ]]; then
                fail "$k is an administrator: not limited (use --allow-admin-kid if you really mean it)"
                continue
            elif ! ask_yn "$k is an administrator. Limit it anyway?" n; then
                skip "$k not limited"
                continue
            fi
        fi
        ensure_kid "$k" || continue
        picked+=("$k")
    done
    KIDS=("${picked[@]}")
    if [[ ${#KIDS[@]} -eq 0 ]]; then
        fail "no kid to set up" essential
        return 1
    fi
    ok "kids: ${KIDS[*]}"
    save_kids
    local others="" u
    for u in $(timekpr_users); do
        [[ " ${KIDS[*]} " == *" $u "* ]] || others+=" $u"
    done
    if [[ -n "$others" ]]; then
        info "timekpr also knows:$others (it adds everyone who logs in). They appear in Home Assistant as"
        info "\"Screen time <user>\" but stay unlimited as long as their limits are off there."
    fi
}

# --- timekpr settings ---------------------------------------------------------------------------------

# Game groups for PlayTime. timekpr matches each mask against the program's path (it anchors the mask
# with ^...$ and also tries "/mask" at the end of the path); the command line only with its enhanced
# activity monitor, which stays off. Masks must not contain [ ] (timekpr's description brackets) or ;.
GAME_GROUPS=(minecraft steam wine emulators roblox gamescope)
declare -A GAME_NAME=([minecraft]=Minecraft [steam]=Steam [wine]=Wine [emulators]=Emulator [roblox]=Roblox
                      [gamescope]=gamescope)
declare -A GAME_QUESTION=(
    [minecraft]="Minecraft (Java edition and its launchers; every Java program counts)"
    [steam]="Steam games (also Windows games through Proton; the Steam client itself does not count)"
    [wine]="Windows programs through Wine, e.g. games from Lutris, Heroic or Bottles (every Windows program counts)"
    [emulators]="console emulators (RetroArch, Dolphin, PCSX2, PPSSPP, Ryujinx, DuckStation, mGBA, melonDS, Cemu, RPCS3, xemu)"
    [roblox]="Roblox (Sober)"
    [gamescope]="everything started in gamescope"
)
declare -A GAME_DEFAULT=([minecraft]=y [steam]=y [wine]=n [emulators]=y [roblox]=y [gamescope]=y)
declare -A GAME_NOTE=([minecraft]="every Java program counts" [wine]="every Windows program counts")
# Minecraft: masks tested on a real kid's PC.
MINECRAFT_MASKS=(
    '.*java.*' '.*minecraft.*' '.*Minecraft.*' '.*(L|l)unar.*' '.*(B|b)adlion.*' '.*(N|n)o(R|r)isk.*'
    '.*(P|p)rism(L|l)auncher.*' '.*multimc.*' '.*MultiMC.*' '.*(P|p)oly(M|m)(C|c).*' '.*(F|f)eather.*'
    '.*(M|m)odrinth.*' '.*(G|g)(D|d)(L|l)auncher.*' '.*mcpelauncher.*' '.*(C|c)urse(F|f)orge.*'
)
# Steam starts every game (native or Proton) under its "reaper", which ends with the game.
STEAM_MASKS=('.*/ubuntu12_32/reaper')
WINE_MASKS=('.*/wine(64)?(-preloader)?')
EMULATORS_MASKS=(
    '.*/(retroarch|dolphin-emu|pcsx2-qt|PPSSPP(SDL|Qt)?|ppsspp|(R|r)yujinx|duckstation-qt|mgba-qt|melonDS|(C|c)emu|rpcs3|xemu)'
)
ROBLOX_MASKS=('.*/sober')
GAMESCOPE_MASKS=('.*/gamescope')

declare -A GAMES=()  # group -> yes/no; not set = ask

set_games() { local g; for g in "${GAME_GROUPS[@]}"; do GAMES[$g]="$1"; done; }

# games_option LIST: the listed groups yes, all others no
games_option() {
    local g list=()
    set_games no
    IFS=',' read -r -a list <<< "$1"
    for g in "${list[@]}"; do
        g="${g// /}"
        [[ -z "$g" ]] && continue
        [[ -n "${GAME_NAME[$g]:-}" ]] || die "unknown game group '$g' (known: ${GAME_GROUPS[*]})"
        GAMES[$g]=yes
    done
}

# choose_games: ask about each group not decided yet, once for all kids; with --yes, undecided = no
choose_games() {
    local g
    for g in "${GAME_GROUPS[@]}"; do
        [[ -n "${GAMES[$g]:-}" ]] && continue
        if [[ "$YES" != 1 ]] && ask_yn "Count ${GAME_QUESTION[$g]} as PlayTime?" "${GAME_DEFAULT[$g]}"; then
            GAMES[$g]=yes
        else
            GAMES[$g]=no
        fi
    done
}

# timekpr's own limits must never bind: tk-budget sets the real time left through the agent.
open_limits() {
    local k="$1" all='1;2;3;4;5;6;7' day='86400;86400;86400;86400;86400;86400;86400'
    timekpra_c --settimelimitweek "$k" 604800 >/dev/null \
        && timekpra_c --settimelimitmonth "$k" 2678400 >/dev/null \
        && timekpra_c --setalloweddays "$k" "$all" >/dev/null \
        && timekpra_c --settimelimits "$k" "$day" >/dev/null \
        && timekpra_c --setplaytimeenabled "$k" true >/dev/null \
        && timekpra_c --setplaytimealloweddays "$k" "$all" >/dev/null \
        && timekpra_c --setplaytimelimits "$k" "$day" >/dev/null
}

# timekpr_conf_set SECTION KEY VALUE: one line of timekpr's configuration file (backup first).
# Returns 0 if changed, 2 if it was already so, 1 if the file is missing. The only two settings this
# project edits there (timekpra has no option for them): PlayTime's global switch and the interval of
# the "time is up" notification.
timekpr_conf_set() {
    local f="$ROOT/etc/timekpr/timekpr.conf" s="$1" key="$2" v="$3"
    [[ -f "$f" ]] || return 1
    grep -Eq "^[[:space:]]*$key[[:space:]]*=[[:space:]]*$v[[:space:]]*\$" "$f" && return 2
    [[ -e "$f.bak" ]] || cp -p "$f" "$f.bak"
    if grep -Eq "^[[:space:]]*$key[[:space:]]*=" "$f"; then
        sed -i -E "s/^([[:space:]]*$key[[:space:]]*=).*/\\1 $v/" "$f"
    elif grep -q "^\\[$s\\]" "$f"; then
        sed -i "/^\\[$s\\]/a $key = $v" "$f"
    else
        printf '\n[%s]\n%s = %s\n' "$s" "$key" "$v" >> "$f"
    fi
}

# timekpr_conf_apply SECTION KEY VALUE DONE-TEXT: set it and restart timekpr if it changed.
timekpr_conf_apply() {
    local f="$ROOT/etc/timekpr/timekpr.conf" rc=0
    timekpr_conf_set "$1" "$2" "$3" || rc=$?
    case "$rc" in
        1) fail "$f is missing: is Timekpr-nExT installed?"; return 1 ;;
        2) skip "$4"; return 0 ;;
    esac
    if systemctl restart timekpr; then
        ok "$4 ($f, backup $f.bak)"
    else
        fail "$4 in $f, but timekpr did not restart (systemctl restart timekpr)"
    fi
}

# timekpr counts PlayTime only with its global switch on.
enable_playtime_globally() {
    timekpr_conf_apply PLAYTIME TIMEKPR_PLAYTIME_ENABLED True "PlayTime is switched on globally in timekpr"
}

# With the time-up action "lock" the session stays, and timekpr repeats its critical "0 seconds left"
# notification every TIMEKPR_FINAL_NOTIFICATION_TIME seconds (60 by default): every 10 min instead.
# Plasma keeps critical notifications open until clicked away, so they piled up. The value is also
# the lead time of this notification's first appearance; no other notification depends on it.
quiet_final_notification() {
    timekpr_conf_apply GENERAL TIMEKPR_FINAL_NOTIFICATION_TIME 600 \
        "timekpr repeats its \"time is up\" notification every 10 min, not every minute"
}

# add_games KID: append the masks of the chosen game groups the kid does not have yet; existing ones are kept.
add_games() {
    local k="$1" current entry mask m have g arr names="" note="" verb=count missing=() masks=() chosen=() notes=()
    choose_games
    for g in "${GAME_GROUPS[@]}"; do [[ "${GAMES[$g]}" == yes ]] && chosen+=("$g"); done
    [[ ${#chosen[@]} -eq 0 ]] && return 0
    [[ ${#chosen[@]} -eq 1 ]] && verb=counts
    current="$(timekpra_c --getuserinfo "$k" | sed -n 's/^PLAYTIME_ACTIVITIES:[[:space:]]*//p' | head -1)"
    current="${current%"${current##*[![:space:]]}"}"
    IFS=';' read -r -a entries <<< "$current"
    for entry in "${entries[@]}"; do
        [[ -z "$entry" ]] && continue
        mask="$(sed 's/\[[^]]*\]$//' <<< "$entry")"
        masks+=("$mask")
    done
    for g in "${chosen[@]}"; do
        names="${names:+$names, }${GAME_NAME[$g]}"
        [[ -n "${GAME_NOTE[$g]:-}" ]] && notes+=("${GAME_NOTE[$g]}")
        arr="${g^^}_MASKS[@]"
        for m in "${!arr}"; do
            have=0
            for mask in "${masks[@]}"; do [[ "$mask" == "$m" ]] && have=1 && break; done
            [[ "$have" == 0 ]] && missing+=("$m[${GAME_NAME[$g]}]")
        done
    done
    if [[ ${#missing[@]} -eq 0 ]]; then
        skip "$k: $names already $verb as PlayTime"
        return 0
    fi
    local value="$current"
    for entry in "${missing[@]}"; do value="${value:+$value;}$entry"; done
    for entry in "${notes[@]}"; do note="${note:+$note, }$entry"; done
    if timekpra_c --setplaytimeactivities "$k" "$value" >/dev/null; then
        ok "$k: $names $verb as PlayTime (${#missing[@]} process masks${note:+; note: $note})"
    else
        fail "$k: cannot set the PlayTime activities"
    fi
}

timekpr_knows() { [[ " $(timekpr_users | tr '\n' ' ') " == *" $1 "* ]]; }

# timekpr picks up new accounts by itself, but not at once: restart it once, then wait for them.
make_known_to_timekpr() {
    local k missing=() waited=0 limit="${TK_USER_WAIT_S:-60}"
    for k in "${KIDS[@]}"; do timekpr_knows "$k" || missing+=("$k"); done
    [[ ${#missing[@]} -eq 0 ]] && return 0
    info "timekpr does not know ${missing[*]} yet: restarting it and waiting up to $limit s"
    systemctl restart timekpr
    while (( waited < limit )); do
        local left=()
        for k in "${missing[@]}"; do timekpr_knows "$k" || left+=("$k"); done
        missing=("${left[@]}")
        [[ ${#missing[@]} -eq 0 ]] && return 0
        sleep 1
        waited=$((waited + 1))
    done
}

set_up_timekpr() {
    head1 "timekpr settings"
    local k
    make_known_to_timekpr
    for k in "${KIDS[@]}"; do
        if ! timekpr_knows "$k"; then
            fail "timekpr does not know $k (log in as $k once, or: sudo systemctl restart timekpr; then run this script again)" essential
            continue
        fi
        if open_limits "$k"; then
            ok "$k: timekpr's own limits opened, PlayTime on (tk-budget sets the real limits)"
        else
            fail "$k: timekpra could not set the limits" essential
            continue
        fi
        add_games "$k"
    done
    enable_playtime_globally
    quiet_final_notification
}

# --- tk-agent -----------------------------------------------------------------------------------------

install_agent() {
    head1 "tk-agent"
    if [[ "$FAMILY" == arch ]] && pacman -Q tk-agent >/dev/null 2>&1; then
        skip "tk-agent is installed as a pacman package; to update it: makepkg -si in tk-agent/packaging"
        return 0
    fi
    if sh "$SRC/tk-agent/packaging/install.sh"; then
        ok "tk-agent installed"
    else
        fail "tk-agent could not be installed (see the messages above)" essential
        return 1
    fi
}

AGENT_CONF_REL="etc/tk-agent.conf"

# conf_get KEY: a value from [broker] in /etc/tk-agent.conf; placeholders such as <ha-host> count as unset
conf_get() {
    TK_F="$ROOT/$AGENT_CONF_REL" TK_K="$1" python3 - <<'PY' 2>/dev/null
import configparser, os
cp = configparser.ConfigParser()
try:
    cp.read(os.environ["TK_F"])
    v = cp.get("broker", os.environ["TK_K"], fallback="").strip()
except configparser.Error:
    v = ""
print("" if v.startswith("<") and v.endswith(">") else v)
PY
}

ask_connection() {
    head1 "Connection to Home Assistant (MQTT)"
    local cur_host cur_port cur_user cur_pw a=""
    cur_host="$(conf_get host)" cur_port="$(conf_get port)" cur_user="$(conf_get username)"
    cur_pw="$(conf_get password)"
    [[ -n "$BROKER" ]] || ask BROKER "MQTT broker (the Home Assistant host)" "${cur_host:-homeassistant.local}"
    [[ -n "$PORT" ]] || ask PORT "MQTT port" "${cur_port:-1883}"
    [[ "$PORT" =~ ^[0-9]+$ ]] || PORT=1883
    [[ -n "$MQTT_USER" ]] || ask MQTT_USER "MQTT user (an HA user, not an administrator)" "${cur_user:-tk-agent}"
    if [[ -n "${TK_MQTT_PASSWORD:-}" ]]; then
        MQTT_PASSWORD="$TK_MQTT_PASSWORD"
        return 0
    fi
    if [[ "$YES" != 1 ]]; then
        if [[ -n "$cur_pw" ]]; then
            read -r -s -p "MQTT password (Enter = keep the current one): " a || a=""
        else
            read -r -s -p "MQTT password (Enter = default tkagent): " a || a=""
        fi
        echo
    fi
    MQTT_PASSWORD="${a:-${cur_pw:-tkagent}}"
}

# Set [broker] in /etc/tk-agent.conf; everything else in the file (comments, other sections) stays.
write_config() {
    local f="$ROOT/$AGENT_CONF_REL"
    mkdir -p "$(dirname "$f")"
    ( umask 077; touch "$f" )
    if TK_F="$f" TK_HOST="$BROKER" TK_PORT="$PORT" TK_USER="$MQTT_USER" TK_PW="$MQTT_PASSWORD" python3 - <<'PY'
import os, re
path = os.environ["TK_F"]
want = {"host": os.environ["TK_HOST"], "port": os.environ["TK_PORT"],
        "username": os.environ["TK_USER"], "password": os.environ["TK_PW"]}
# the agent reads the file with interpolation: a literal % must be written as %%
want = {k: v.replace("%", "%%") for k, v in want.items()}
lines = open(path, encoding="utf-8").read().splitlines()
out, section, done, start = [], None, set(), None
key_re = re.compile(r"^\s*([A-Za-z_]+)\s*[=:]")
for line in lines:
    m = re.match(r"^\s*\[([^\]]+)\]", line)
    if m:
        if section == "broker":
            out += [f"{k} = {v}" for k, v in want.items() if k not in done]
            done = set(want)
        section = m.group(1).strip()
        out.append(line)
        continue
    k = key_re.match(line)
    if section == "broker" and k and k.group(1) in want:
        if k.group(1) not in done:
            out.append(f"{k.group(1)} = {want[k.group(1)]}")
            done.add(k.group(1))
        continue
    out.append(line)
if section == "broker":
    out += [f"{k} = {v}" for k, v in want.items() if k not in done]
    done = set(want)
if not done:
    out = ["[broker]"] + [f"{k} = {v}" for k, v in want.items()] + ([""] if out else []) + out
open(path, "w", encoding="utf-8").write("\n".join(out) + "\n")
PY
    then
        chmod 600 "$f"
        ok "/etc/tk-agent.conf: broker $BROKER:$PORT, user $MQTT_USER"
    else
        fail "cannot write /etc/tk-agent.conf" essential
        return 1
    fi
}

# --- connection test ----------------------------------------------------------------------------------

# One small paho program for both checks (paho 1.5+ and 2.x). The password comes in the environment.
#   login        -> prints ok | not_found | refused | no_answer | auth | error <text>
#   wait KID...  -> prints "<kid> ok" or "<kid> timeout" once each kid's retained remaining arrived
read -r -d '' MQTT_PY <<'PY'
import os, socket, sys, time
import paho.mqtt.client as mqtt

host, port = os.environ["TK_HOST"], int(os.environ["TK_PORT"])
wait_s = float(os.environ.get("TK_WAIT_S", "120"))
state = {"rc": None, "got": set()}

def on_connect(client, userdata, flags, rc, *rest):
    state["rc"] = getattr(rc, "value", rc)

def on_message(client, userdata, msg):
    state["got"].add(msg.topic.split("/")[1])

try:
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"tk-setup-{os.getpid()}")
except AttributeError:  # paho 1.x
    c = mqtt.Client(client_id=f"tk-setup-{os.getpid()}")
c.username_pw_set(os.environ["TK_USER"], os.environ["TK_PW"])
c.on_connect, c.on_message = on_connect, on_message
try:
    c.connect(host, port, keepalive=30)
except socket.gaierror:
    print("not_found"); sys.exit(1)
except ConnectionRefusedError:
    print("refused"); sys.exit(1)
except (socket.timeout, TimeoutError):
    print("no_answer"); sys.exit(1)
except OSError as e:
    print(f"error {e}"); sys.exit(1)
c.loop_start()
end = time.time() + 15
while state["rc"] is None and time.time() < end:
    time.sleep(0.1)
if state["rc"] is None:
    print("no_answer"); sys.exit(1)
if state["rc"] != 0:
    print("auth" if state["rc"] in (4, 5, 134, 135) else f"error code {state['rc']}"); sys.exit(1)
if sys.argv[1] == "login":
    print("ok"); sys.exit(0)
kids = sys.argv[2:]
for k in kids:
    c.subscribe(f"timekpr/{k}/remaining")
end = time.time() + wait_s
while time.time() < end and not set(kids) <= state["got"]:
    time.sleep(0.5)
for k in kids:
    print(k, "ok" if k in state["got"] else "timeout")
sys.exit(0 if set(kids) <= state["got"] else 1)
PY

mqtt_run() {
    TK_HOST="$BROKER" TK_PORT="$PORT" TK_USER="$MQTT_USER" TK_PW="$MQTT_PASSWORD" TK_WAIT_S="$WAIT_S" \
        python3 -c "$MQTT_PY" "$@" 2>&1
}

mqtt_login() {
    local r
    r="$(mqtt_run login | tail -1)"
    case "$r" in
        ok) MQTT_OK=1; ok "MQTT login at $BROKER:$PORT as $MQTT_USER works" ;;
        not_found) fail "MQTT broker $BROKER not found (host name? try the IP address of Home Assistant)" essential ;;
        refused) fail "MQTT broker $BROKER:$PORT: connection refused (Mosquitto add-on running? port?)" essential ;;
        no_answer) fail "MQTT broker $BROKER:$PORT does not answer (firewall? port?)" essential ;;
        auth) fail "MQTT broker refused user $MQTT_USER: wrong user or password (HA user, Settings → People → Users)" essential ;;
        *) fail "MQTT test failed: $r" essential ;;
    esac
}

start_agent() {
    if systemctl is-active --quiet tk-agent; then
        systemctl restart tk-agent || { fail "tk-agent did not restart (journalctl -u tk-agent)" essential; return 1; }
    else
        systemctl enable --now tk-agent || { fail "tk-agent did not start (journalctl -u tk-agent)" essential; return 1; }
    fi
    ok "tk-agent enabled and running"
}

wait_for_budget() {
    info "waiting up to $WAIT_S s for tk-budget to answer for ${KIDS[*]} ..."
    local out line all=1
    out="$(mqtt_run wait "${KIDS[@]}")"
    while read -r line; do
        case "$line" in
            *" ok") ok "tk-budget answers for ${line% ok}" ;;
            *" timeout") all=0; fail "tk-budget did not answer for ${line% timeout} (add-on running? log: journalctl -u tk-agent)" ;;
        esac
    done <<< "$out"
    [[ "$all" == 1 && -n "$out" ]] && BUDGET_OK=1
    if [[ -z "$ROOT" ]]; then
        info "last lines of the agent's log (without timekpra's own lines):"
        # every timekpra call logs a few "timekpra-su" lines into the agent's unit: they would hide the agent's own
        journalctl -u tk-agent -n 500 --no-pager 2>/dev/null | grep -v ' timekpra-su\[' | tail -n 10 \
            | sed 's/^/         /'
    fi
}

test_connection() {
    head1 "Connection test"
    if [[ "$NO_TEST" == 1 ]]; then
        skip "connection test (--no-test)"
        start_agent
        return 0
    fi
    mqtt_login
    start_agent || return 1
    [[ "$MQTT_OK" == 1 ]] && wait_for_budget
}

# --- remote access (experimental remote links) --------------------------------------------------------

pkg_install() {
    case "$FAMILY" in
        debian) apt-get install -y "$@" ;;
        fedora) dnf install -y "$@" ;;
        arch) pacman -S --needed --noconfirm "$@" ;;
        *) return 1 ;;
    esac
}

has_sessions() { compgen -G "$ROOT/usr/share/$1" >/dev/null; }

VNC_PASSWD_REL="etc/tk-x11vnc.passwd"

# The agent reports vnc://<host>:<5900 + display> for X11 sessions: one x11vnc per display, as a
# template service; enabled for display 0, the first graphical login.
VNC_UNIT='[Unit]
Description=VNC server for X display :%i (ha-timekprnext remote links)
After=display-manager.service

[Service]
ExecStart=/usr/bin/x11vnc -display :%i -auth guess -forever -shared -noxdamage -rfbport 590%i -passwdfile /etc/tk-x11vnc.passwd
Restart=always
RestartSec=5

[Install]
WantedBy=graphical.target'

open_vnc_ports() {
    if command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
        firewall-cmd --permanent --add-port=5900-5909/tcp >/dev/null && firewall-cmd --reload >/dev/null \
            && ok "firewalld: ports 5900-5909/tcp opened for VNC"
    elif command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
        ufw allow 5900:5909/tcp >/dev/null && ok "ufw: ports 5900-5909/tcp opened for VNC"
    fi
}

set_up_vnc() {
    local pwf="$ROOT/$VNC_PASSWD_REL" pw="${TK_VNC_PASSWORD:-}"
    if [[ -z "$pw" && "$YES" != 1 ]]; then
        if [[ -s "$pwf" ]]; then
            read -r -s -p "VNC password for remote access (Enter = keep the current one): " pw || pw=""
        else
            read -r -s -p "VNC password for remote access (required): " pw || pw=""
        fi
        echo
    fi
    if [[ -z "$pw" && ! -s "$pwf" ]]; then
        fail "remote access: no VNC password (give one in TK_VNC_PASSWORD); VNC not set up"
        return 1
    fi
    [[ ${#pw} -gt 8 ]] && info "note: VNC uses only the first 8 characters of the password"
    if ! pkg_install x11vnc; then
        fail "remote access: x11vnc could not be installed"
        return 1
    fi
    mkdir -p "$(dirname "$pwf")" "$ROOT/etc/systemd/system"
    if [[ -n "$pw" ]]; then
        ( umask 077; printf '%s\n' "$pw" > "$pwf" )
        chmod 600 "$pwf"
    fi
    printf '%s\n' "$VNC_UNIT" > "$ROOT/etc/systemd/system/tk-x11vnc@.service"
    if systemctl daemon-reload && systemctl enable --now tk-x11vnc@0; then
        ok "remote access (X11): VNC on port 5900 for display :0 (service tk-x11vnc@0)"
    else
        fail "remote access: tk-x11vnc@0 did not start (journalctl -u tk-x11vnc@0)"
        return 1
    fi
    open_vnc_ports
}

set_up_krdp() {
    if pkg_install krdp; then
        REMOTE_KRDP=1
        ok "remote access (Plasma Wayland): krdp installed; enable it in the kid's session (see the checklist)"
    else
        fail "remote access: krdp could not be installed"
        return 1
    fi
}

# RustDesk from its release packages (no distribution ships it), pinned and checked. Since 1.5.4
# every Linux package captures the screen through DRM, so it works on X11 and Wayland with no one
# at the PC, once `allow-drm-capture` is on. Parents connect directly in the home network (direct
# IP access, no RustDesk server); the agent's link switches to rustdesk:// while the port answers.
RUSTDESK_VERSION=1.5.5
RUSTDESK_FILE_debian="rustdesk-$RUSTDESK_VERSION-x86_64.deb"
RUSTDESK_SHA256_debian=351ad84e10042e061170287ef5332c9fd8d2c8a41596441ea1fefbc452f4f26f
RUSTDESK_FILE_fedora="rustdesk-$RUSTDESK_VERSION-0.x86_64.rpm"
RUSTDESK_SHA256_fedora=0173b9749837c4a8cd6cf76de70788702d190189fbbb14b88cdcaf9ab3a5ca0e
RUSTDESK_FILE_arch="rustdesk-$RUSTDESK_VERSION-0-x86_64.pkg.tar.zst"
RUSTDESK_SHA256_arch=f77ae8e958b41cc395b74c5f64536761e961cb19c421642fae3fd443045a3501
RUSTDESK_PORT=21118
RUSTDESK_PW_CMD="sudo rustdesk --password '<new-password>'"

# version_lt A B: true if version A is older than B
version_lt() { [[ "$1" != "$2" && "$(printf '%s\n' "$1" "$2" | sort -V | head -n1)" == "$1" ]]; }

pkg_tool() { case "$FAMILY" in debian) echo apt-get ;; fedora) echo dnf ;; arch) echo pacman ;; esac; }
rustdesk_file() { local v="RUSTDESK_FILE_$FAMILY"; printf '%s' "${!v:-}"; }
rustdesk_url() {
    printf 'https://github.com/rustdesk/rustdesk/releases/download/%s/%s\n' "$RUSTDESK_VERSION" "$(rustdesk_file)"
}

install_rustdesk() {
    local file sha_var dir sum local_pkg="" c rc=0
    file="$(rustdesk_file)"
    if [[ -z "$file" ]]; then
        fail "RustDesk: unknown distribution; install RustDesk $RUSTDESK_VERSION yourself, then run again"
        return 1
    fi
    sha_var="RUSTDESK_SHA256_$FAMILY"
    dir="$(mktemp -d)"
    # a package copied next to this script or into the current folder saves the download
    for c in "$SELF_DIR/$file" "$PWD/$file"; do
        [[ -f "$c" ]] || continue
        if [[ "$(sha256sum "$c" | cut -d' ' -f1)" == "${!sha_var}" ]]; then
            local_pkg="$c"
            break
        fi
        info "ignoring $c: wrong checksum"
    done
    if [[ -n "$local_pkg" ]]; then
        info "using $local_pkg (no download)"
        cp "$local_pkg" "$dir/$file"
    else
        info "downloading $(rustdesk_url) (about 25 MB; to skip this, copy $file next to this script)"
        if ! download_progress "$(rustdesk_url)" "$dir/$file"; then
            fail "RustDesk: cannot download $(rustdesk_url)"
            rm -rf "$dir"
            return 1
        fi
    fi
    sum="$(sha256sum "$dir/$file" | cut -d' ' -f1)"
    if [[ "$sum" != "${!sha_var}" ]]; then
        fail "RustDesk: the download's checksum is wrong; nothing installed"
        rc=1
    else
        info "checksum ok; installing $file with $(pkg_tool) (it also fetches the libraries RustDesk needs)"
        if ! ( cd "$dir" && case "$FAMILY" in
                   debian) apt-get update -q; apt-get install -y "./$file" ;;
                   fedora) dnf install -y "./$file" ;;
                   arch) pacman -U --noconfirm "./$file" ;;
               esac ); then
            fail "RustDesk: the package manager could not install $file"
            rc=1
        fi
    fi
    rm -rf "$dir"
    return "$rc"
}

# rustdesk_option KEY: set KEY to Y, retrying while the service starts; 0 once it reads back Y
rustdesk_option() {
    local i v
    for i in 1 2 3 4 5 6 7 8 9 10; do
        rustdesk --option "$1" Y >/dev/null 2>&1
        v="$(rustdesk --option "$1" 2>/dev/null | tr -d '[:space:]')"
        [[ "$v" == Y ]] && return 0
        sleep 1
    done
    return 1
}

open_rustdesk_port() {
    if command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
        firewall-cmd --permanent --add-port=$RUSTDESK_PORT/tcp >/dev/null && firewall-cmd --reload >/dev/null \
            && ok "firewalld: port $RUSTDESK_PORT/tcp opened for RustDesk"
    elif command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
        ufw allow $RUSTDESK_PORT/tcp >/dev/null && ok "ufw: port $RUSTDESK_PORT/tcp opened for RustDesk"
    else
        info "neither firewalld nor ufw is active: if this PC has another firewall, open port $RUSTDESK_PORT/tcp in it"
    fi
}

set_up_rustdesk() {
    local installed=0 pw="${TK_RUSTDESK_PASSWORD:-}" f
    if [[ "$(uname -m)" != x86_64 ]]; then
        fail "RustDesk: set up here for x86_64 only; nothing installed"
        return 1
    fi
    if [[ -e "$ROOT/usr/share/rustdesk/rustdesk" ]]; then
        installed=1
        local have
        have="$(rustdesk --version 2>/dev/null | grep -oE '[0-9]+(\.[0-9]+)+' | head -n1)"
        if [[ -n "$have" ]] && version_lt "$have" 1.5.4; then
            info "RustDesk $have is installed: before 1.5.4 it shows no screen without someone at the PC;"
            info "updating to $RUSTDESK_VERSION (its settings and password stay)"
            install_rustdesk || return 1
        else
            skip "RustDesk ${have:+$have }is installed (kept as it is)"
        fi
    else
        info "installing RustDesk $RUSTDESK_VERSION from its release on GitHub"
        install_rustdesk || return 1
    fi
    if ! command -v rustdesk >/dev/null; then
        fail "RustDesk: the rustdesk command is missing after the installation"
        return 1
    fi
    # the packages install the service in their scripts; put it in place if one did not
    if [[ ! -e "$ROOT/etc/systemd/system/rustdesk.service" && ! -e "$ROOT/usr/lib/systemd/system/rustdesk.service" ]]; then
        for f in "$ROOT/usr/share/rustdesk/files/rustdesk.service" "$ROOT/usr/share/rustdesk/files/systemd/rustdesk.service"; do
            if [[ -f "$f" ]]; then
                mkdir -p "$ROOT/etc/systemd/system"
                sed 's|^ExecStop=pkill|ExecStop=/usr/bin/pkill|' "$f" > "$ROOT/etc/systemd/system/rustdesk.service"
                break
            fi
        done
    fi
    mkdir -p "$ROOT/etc/modules-load.d"
    printf 'uinput\n' > "$ROOT/etc/modules-load.d/uinput.conf"  # mouse and keyboard on Wayland
    modprobe uinput || info "uinput could not be loaded now; it is loaded at the next boot"
    info "(re)starting the service rustdesk, then switching on direct access and DRM capture (up to 10 s each)"
    # restart, not --now: after an install or update the old, deleted binary may still run, and
    # RustDesk then refuses the password ("Failed to canonicalize peer executable path ... (deleted)")
    if ! { systemctl daemon-reload && systemctl enable rustdesk && systemctl restart rustdesk; }; then
        fail "RustDesk: the service did not start (journalctl -u rustdesk)"
        return 1
    fi
    if rustdesk_option direct-server; then
        ok "RustDesk: direct access on port $RUSTDESK_PORT"
    else
        fail "RustDesk: direct access is not on; switch on \"Enable direct IP access\" in RustDesk's security settings"
    fi
    if rustdesk_option allow-drm-capture; then
        ok "RustDesk: screen capture without anyone at the PC (DRM) is on"
    else
        fail "RustDesk: DRM capture is not on; switch on \"Use DRM screen capture\" in RustDesk's general settings"
    fi
    if [[ -z "$pw" && "$YES" != 1 ]]; then
        if [[ "$installed" == 1 ]]; then
            read -r -s -p "RustDesk password for remote access (Enter = keep the current one): " pw || pw=""
        else
            read -r -s -p "RustDesk password for remote access (required): " pw || pw=""
        fi
        echo
    fi
    if [[ -n "$pw" ]]; then
        info "RustDesk takes the password only on its command line: while it is set, it is visible for a"
        info "moment in the process list (ps) of this PC. To change it later: $RUSTDESK_PW_CMD"
        # rustdesk exits 0 whether or not it took the password; only "Done!" means it did
        local said="" i
        for i in 1 2 3 4 5; do
            said="$(rustdesk --password "$pw" 2>&1 | tr -d '\r' | tail -1)"
            [[ "$said" == *Done!* ]] && break
            sleep 1
        done
        if [[ "$said" == *Done!* ]]; then
            ok "RustDesk: password set"
        else
            fail "RustDesk: the password was not taken (${said:-no answer}); run: $RUSTDESK_PW_CMD"
            [[ "$installed" == 0 ]] && RUSTDESK_NO_PW=1
        fi
    elif [[ "$installed" == 0 ]]; then
        fail "RustDesk: no password (give one in TK_RUSTDESK_PASSWORD, or run: $RUSTDESK_PW_CMD)"
        RUSTDESK_NO_PW=1
    fi
    open_rustdesk_port
    # the ID is for connections through RustDesk's servers; the card's link uses the host name
    RUSTDESK_ID="$(rustdesk --get-id 2>/dev/null | tr -d '[:space:]')"
    info "RustDesk ID: ${RUSTDESK_ID:-unknown (sudo rustdesk --get-id)}"
    RUSTDESK_DONE=1
}

set_up_remote() {
    if [[ "$REMOTE" == ask ]]; then
        if [[ "$YES" != 1 ]] && ask_yn "Prepare remote access for the experimental remote links (VNC/RDP into the kid's desktop)?" n; then
            REMOTE=yes
        else
            REMOTE=no
        fi
    fi
    [[ "$REMOTE" == yes ]] || return 0
    head1 "Remote access"
    if [[ "$RUSTDESK" == ask ]]; then
        if [[ "$YES" != 1 ]] \
                && ask_yn "Use RustDesk (X11 and Wayland, no one needed at the PC)? No: VNC for X11, krdp for Plasma" y; then
            RUSTDESK=yes
        else
            RUSTDESK=no
        fi
    fi
    if [[ "$RUSTDESK" == yes ]]; then
        set_up_rustdesk && REMOTE_DONE=1
        return 0
    fi
    local x11=0 plasma=0 done=0
    has_sessions 'xsessions/*.desktop' && x11=1
    has_sessions 'wayland-sessions/plasma*.desktop' && plasma=1
    if [[ "$x11" == 0 && "$plasma" == 0 ]]; then
        fail "remote access: no X11 or Plasma Wayland desktop found"
        return 0
    fi
    [[ "$x11" == 1 ]] && set_up_vnc && done=1
    [[ "$plasma" == 1 ]] && set_up_krdp && done=1
    [[ "$done" == 1 ]] && REMOTE_DONE=1
    return 0
}

# --- summary ------------------------------------------------------------------------------------------

summary() {
    local k box
    head1 "Summary"
    if [[ ${#FAILED[@]} -eq 0 ]]; then
        ok "everything on this PC is set up"
    else
        printf 'Problems:\n'
        for k in "${FAILED[@]}"; do printf '  - %s\n' "$k"; done
    fi
    box() { if [[ "$1" == 1 ]]; then printf '[x]'; else printf '[ ]'; fi; }
    cat <<EOF

To do in Home Assistant (skip what is done already; x = this script saw it working):
  $(box "$MQTT_OK") Mosquitto broker add-on and the MQTT integration; HA user "${MQTT_USER:-tk-agent}" (not an administrator)
  $(box "$BUDGET_OK") tk-budget add-on installed and running
EOF
    for k in "${KIDS[@]}"; do
        cat <<EOF
  [ ] $k: device "Screen time $k" exists in HA (Settings → Devices)
  [ ] $k: device "Screen time $k · Parents" → switch "On dashboard" on (the card appears on "Screen time")
  [ ] $k: on the dashboard "Screen time", turn on $k's limits and set the minutes (nothing is limited before)
EOF
    done
    if [[ "$RUSTDESK_DONE" == 1 ]]; then
        cat <<EOF
  [ ] remote access: tk-budget → Configuration → Experimental → "Remote connect links" (remote_connect) on;
      the parents' PC opens the links with the RustDesk app (direct access, port $RUSTDESK_PORT, the password set here;
      change it with: $RUSTDESK_PW_CMD); RustDesk ID ${RUSTDESK_ID:-unknown (sudo rustdesk --get-id)}
EOF
        if [[ "$RUSTDESK_NO_PW" == 1 ]]; then
            printf '  [ ] RustDesk password: %s (on this PC; without it nobody can connect)\n' "$RUSTDESK_PW_CMD"
        fi
    elif [[ "$REMOTE_DONE" == 1 ]]; then
        cat <<EOF
  [ ] remote access: tk-budget → Configuration → Experimental → "Remote connect links" (remote_connect) on;
      the parents' PC opens the links with Remmina or KRDC
EOF
    fi
    if [[ "$REMOTE_KRDP" == 1 ]]; then
        for k in "${KIDS[@]}"; do
            cat <<EOF
  [ ] $k: log in as $k once, System Settings → Remote Desktop: enable it, add a user and password
EOF
        done
    fi
    cat <<EOF
  Optional: Google Family Link (phone time), Telegram (the kid's requests), Experimental (remote links,
  ending sessions) — all in tk-budget → Configuration, explained in $README_URL
EOF
}

exit_code() { [[ "$ESSENTIAL_FAILED" == 0 ]] && echo 0 || echo 1; }

# --- main ---------------------------------------------------------------------------------------------

main() {
    parse_args "$@"
    check_system
    printf 'Setting up this PC for ha-timekprnext (%s).\n' "$README_URL"
    resolve_source || { summary; exit 1; }
    install_timekpr || { summary; exit 1; }
    choose_kids || { summary; exit 1; }
    set_up_timekpr
    install_agent || { summary; exit 1; }
    ask_connection
    write_config || { summary; exit 1; }
    test_connection
    set_up_remote
    summary
    exit "$(exit_code)"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
