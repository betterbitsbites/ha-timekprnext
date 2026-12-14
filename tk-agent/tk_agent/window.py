"""The kid's active window: title and program, read as the kid in the kid's session.

KDE Plasma (Wayland and X11): a tiny KWin script is loaded over the session bus; it prints the active
window as `TKWIN <token> {"t": title, "a": app}`, which lands in the journal under the kid's uid, where
the agent (root) reads it back. The token is random per read, so a line from an earlier read never
counts. Other X11 desktops: xprop. Elsewhere (GNOME on Wayland, wlroots) nothing is read.

The title is whatever the kid's desktop says: it is shown to parents, never acted on."""

from __future__ import annotations

import codecs
import json
import re

MAX_LEN = 200
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_QUOTED_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')

# The KWin script; %s is the token. KWin 6 has workspace.activeWindow, KWin 5 workspace.activeClient.
KWIN_JS = ('var w = workspace.activeWindow || workspace.activeClient;\n'
           'print("TKWIN %s " + JSON.stringify(w ? {t: "" + w.caption, a: "" + w.resourceClass} : {}));\n')

# Runs as the kid: $1 = the KWin script. The file lives in the kid's runtime dir (KWin runs as the
# kid); script and file go on every exit.
KWIN_SH = r"""d=$(mktemp -d "$XDG_RUNTIME_DIR/tk-win-XXXXXX") || exit 3
n=${d##*/}
k() { dbus-send --session --print-reply --dest=org.kde.KWin /Scripting "org.kde.kwin.Scripting.$@" >/dev/null 2>&1; }
trap 'k unloadScript string:"$n"; rm -rf "$d"' EXIT
printf '%s' "$1" >"$d/w.js" || exit 3
k loadScript string:"$d/w.js" string:"$n" || exit 4
k start || exit 4"""

# Runs as the kid on an X11 display: the active window's name and class.
XPROP_SH = r"""id=$(xprop -root _NET_ACTIVE_WINDOW 2>/dev/null) || exit 4
id=${id##* }
case $id in 0x*) ;; *) exit 0 ;; esac
[ "$id" = 0x0 ] && exit 0
xprop -id "$id" _NET_WM_NAME WM_NAME WM_CLASS 2>/dev/null"""


def clean(text: str) -> str:
    """One line, no control characters, at most MAX_LEN characters."""
    return _CONTROL_RE.sub(" ", text).strip()[:MAX_LEN]


def parse_kwin(journal: str, token: str) -> tuple[str, str] | None:
    """(title, app) from the line with `token`; ("", "") if KWin had no active window; None if the
    line is missing or broken."""
    mark = f"TKWIN {token} "
    for line in journal.splitlines():
        at = line.find(mark)
        if at < 0:
            continue
        try:
            data = json.loads(line[at + len(mark):])
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        return clean(str(data.get("t", ""))), clean(str(data.get("a", "")))
    return None


def _unquote(raw: str) -> str:
    """xprop's escapes (\\", \\\\, octal bytes) back to text."""
    try:
        return codecs.escape_decode(raw.encode("utf-8"))[0].decode("utf-8", "replace")
    except ValueError:
        return raw


def parse_xprop(out: str) -> tuple[str, str]:
    props: dict[str, list[str]] = {}
    for line in out.splitlines():
        name, sep, rest = line.partition("(")
        if sep and " = " in rest:
            props[name.strip()] = [_unquote(v) for v in _QUOTED_RE.findall(rest.split(" = ", 1)[1])]
    title = (props.get("_NET_WM_NAME") or props.get("WM_NAME") or [""])[0]
    app = (props.get("WM_CLASS") or [""])[-1]
    return clean(title), clean(app)
