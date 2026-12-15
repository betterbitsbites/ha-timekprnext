import os
import socket

from tk_agent.screenshot import Account, Capturer
from tk_agent.sessions import Session
from tk_agent.window import KWIN_SH, XPROP_SH, clean, parse_kwin, parse_xprop

UID = os.getuid()


def runtime(tmp_path, sockets=("wayland-0",)):
    rt = tmp_path / "run" / str(UID)
    rt.mkdir(parents=True, exist_ok=True)
    keep = []
    for name in sockets:
        s = socket.socket(socket.AF_UNIX)
        s.bind(str(rt / name))
        keep.append(s)
    return str(tmp_path / "run"), keep


def sess(**kw):
    base = dict(id="3", cls="user", type="wayland", state="active", locked=False, remote=False, desktop="KDE")
    base.update(kw)
    return Session(**base)


# --- parsing ------------------------------------------------------------------------------------------

def test_clean_cuts_and_drops_control_characters():
    assert clean("  a\x1b[31mb\tc\n ") == "a [31mb c"
    assert clean("x" * 300) == "x" * 200


def test_parse_kwin_needs_the_token():
    text = ("js: TKWIN other {\"t\": \"fake\", \"a\": \"x\"}\n"
            "js: TKWIN tok123 {\"t\": \"Krunker.io \\u2013 Mozilla Firefox\", \"a\": \"firefox\"}\n")
    assert parse_kwin(text, "tok123") == ("Krunker.io – Mozilla Firefox", "firefox")
    assert parse_kwin(text, "missing") is None
    assert parse_kwin("js: TKWIN tok123 {}\n", "tok123") == ("", "")        # no active window
    assert parse_kwin("js: TKWIN tok123 not json\n", "tok123") is None


def test_parse_xprop():
    out = ('_NET_WM_NAME(UTF8_STRING) = "Krunker.io \\"best\\" \\342\\200\\223 Firefox"\n'
           'WM_NAME(STRING) = "old"\n'
           'WM_CLASS(STRING) = "Navigator", "firefox"\n')
    assert parse_xprop(out) == ('Krunker.io "best" – Firefox', "firefox")
    assert parse_xprop('WM_NAME(STRING) = "xterm"\nWM_CLASS(STRING) = "xterm", "XTerm"\n') == ("xterm", "XTerm")
    assert parse_xprop("_NET_WM_NAME:  not found.\n") == ("", "")


# --- Capturer.active_window ---------------------------------------------------------------------------

class Runner:
    def __init__(self, journal=b"", kid_out=b"", rc=0):
        self.calls = []
        self.journal, self.kid_out, self.rc = journal, kid_out, rc

    def __call__(self, argv, timeout):
        self.calls.append(argv)
        if argv[0] == "journalctl":
            return 0, self.journal(argv) if callable(self.journal) else self.journal
        return self.rc, self.kid_out


def make(tmp_path, runner, tools=("dbus-send", "xprop"), sockets=("wayland-0",)):
    root, keep = runtime(tmp_path, sockets=sockets)
    cap = Capturer(runner=runner, which=lambda b: f"/usr/bin/{b}" if b in tools else None,
                   account_of=lambda kid: Account(uid=UID, gid=os.getgid(), home="/home/kid"),
                   runtime_root=root, sleep=lambda s: None, now=lambda: 1000.0)
    return cap, keep


def test_kde_reads_the_line_with_its_own_token(tmp_path):
    def journal(argv):
        token = runner.calls[0][-1].split("TKWIN ")[1].split(" ")[0]   # the JS text holds the token
        return (f"js: TKWIN {token} " + '{"t": "Minecraft 1.21", "a": "java"}\n').encode()
    runner = Runner(journal=journal)
    cap, _keep = make(tmp_path, runner)
    assert cap.active_window("kid-a", sess()) == ("Minecraft 1.21", "java")
    kid_call, journal_call = runner.calls
    assert kid_call[0] == "setpriv" and kid_call[kid_call.index("-c") + 1] == KWIN_SH
    assert journal_call[:2] == ["journalctl", f"_UID={UID}"] and "--since=@998" in journal_call


def test_kde_without_the_line_retries_then_gives_up(tmp_path):
    runner = Runner(journal=b"js: TKWIN stale {\"t\": \"old\", \"a\": \"x\"}\n")
    cap, _keep = make(tmp_path, runner)
    assert cap.active_window("kid-a", sess()) == ("", "")
    assert sum(1 for c in runner.calls if c[0] == "journalctl") == 3


def test_x11_other_desktop_uses_xprop(tmp_path):
    runner = Runner(kid_out=b'_NET_WM_NAME(UTF8_STRING) = "Roblox"\nWM_CLASS(STRING) = "sober", "Sober"\n')
    cap, _keep = make(tmp_path, runner, sockets=())
    s = sess(type="x11", display=":0", desktop="XFCE")
    assert cap.active_window("kid-a", s) == ("Roblox", "Sober")
    assert runner.calls[0][runner.calls[0].index("-c") + 1] == XPROP_SH
    assert "LC_ALL=C.UTF-8" in runner.calls[0]


def test_nothing_read_when_not_possible(tmp_path):
    runner = Runner()
    cap, _keep = make(tmp_path, runner)
    assert cap.active_window("kid-a", sess(locked=True)) == ("", "")
    assert cap.active_window("kid-a", sess(state="online")) == ("", "")
    assert cap.active_window("kid-a", sess(type="tty")) == ("", "")
    assert cap.active_window("kid-a", sess(desktop="GNOME")) == ("", "")       # GNOME on Wayland
    assert runner.calls == []
    cap, _keep = make(tmp_path / "b", runner, tools=())
    assert cap.active_window("kid-a", sess()) == ("", "")                      # no dbus-send
    assert runner.calls == []


def test_failed_helper_gives_nothing(tmp_path):
    runner = Runner(rc=4)
    cap, _keep = make(tmp_path, runner)
    assert cap.active_window("kid-a", sess()) == ("", "")
    assert [c[0] for c in runner.calls] == ["setpriv"]


# --- Capturer.message (a parent's message) ------------------------------------------------------------

def test_message_is_a_critical_notification_as_the_kid(tmp_path):
    runner = Runner()
    cap, _keep = make(tmp_path, runner, tools=("notify-send",))
    cap.message("kid-a", sess(), "Message from your parents", "-n dinner")
    (argv,) = runner.calls
    assert argv[0] == "setpriv"
    tail = argv[argv.index("notify-send"):]
    assert tail[:3] == ["notify-send", "-u", "critical"]
    assert tail[-3:] == ["--", "Message from your parents", "-n dinner"]   # text never read as an option


def test_message_without_notify_send_or_display_does_nothing(tmp_path):
    runner = Runner()
    cap, _keep = make(tmp_path, runner, tools=())
    cap.message("kid-a", sess(), "t", "x")
    cap, _keep = make(tmp_path / "b", runner, tools=("notify-send",), sockets=())
    cap.message("kid-a", sess(), "t", "x")
    cap.message("kid-a", None, "t", "x")
    assert runner.calls == []
