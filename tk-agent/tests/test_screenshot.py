import base64
import os

import pytest

from tk_agent.screenshot import Capturer, choose_tool, session_env
from tk_agent.sessions import Session

UID = os.getuid()


def proc(tmp_path, pid, env):
    d = tmp_path / "proc" / str(pid)
    d.mkdir(parents=True)
    (d / "environ").write_bytes(b"\0".join(f"{k}={v}".encode() for k, v in env.items()) + b"\0")
    return tmp_path / "proc"


PLASMA = {"XDG_SESSION_ID": "3", "WAYLAND_DISPLAY": "wayland-0", "XDG_RUNTIME_DIR": "/run/user/1001",
          "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1001/bus", "XDG_CURRENT_DESKTOP": "KDE",
          "XDG_SESSION_TYPE": "wayland", "HOME": "/home/kid-a", "SECRET": "x"}


def sess(**kw):
    base = dict(id="3", cls="user", type="wayland", state="active", locked=False, remote=False)
    base.update(kw)
    return Session(**base)


# --- session_env ----------------------------------------------------------------------------------

def test_session_env_picks_the_session_and_only_display_variables(tmp_path):
    proc(tmp_path, 10, {"XDG_SESSION_ID": "9", "DISPLAY": ":5"})
    root = proc(tmp_path, 11, PLASMA)
    (root / "self").mkdir()
    env = session_env(UID, "3", str(root))
    assert env == {k: PLASMA[k] for k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY",
                                          "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE")}


def test_session_env_falls_back_to_a_process_without_session_id(tmp_path):
    # Plasma 6 starts plasmashell from the user's systemd manager: no XDG_SESSION_ID in its environment
    env = {k: v for k, v in PLASMA.items() if k != "XDG_SESSION_ID"}
    root = proc(tmp_path, 12, env)
    proc(tmp_path, 13, {"PATH": "/usr/bin"})
    assert session_env(UID, "3", str(root))["WAYLAND_DISPLAY"] == "wayland-0"


def test_session_env_other_user_or_none(tmp_path):
    root = proc(tmp_path, 11, PLASMA)
    assert session_env(UID + 1, "3", str(root)) is None
    root = proc(tmp_path, 14, {"XDG_SESSION_ID": "3", "PATH": "/usr/bin"})
    assert session_env(UID, "7", str(root)) is None


# --- choose_tool ----------------------------------------------------------------------------------

def have(*names):
    return lambda b: f"/usr/bin/{b}" if b in names else None


@pytest.mark.parametrize("desk,typ,tools,want", [
    ("KDE", "wayland", ("spectacle",), "spectacle"),
    ("KDE", "x11", ("spectacle", "import"), "spectacle"),
    ("Openbox", "x11", ("import",), "import"),
    ("sway", "wayland", ("grim",), "grim"),
    ("Hyprland", "wayland", ("grim",), "grim"),
    ("GNOME", "wayland", ("grim", "import"), "unsupported_desktop"),
    ("KDE", "wayland", (), "tool_missing"),
    ("XFCE", "x11", (), "tool_missing"),
])
def test_choose_tool(desk, typ, tools, want):
    got = choose_tool({"XDG_CURRENT_DESKTOP": desk}, typ, have(*tools))
    assert (got if isinstance(got, str) else got[0]) == want
    if want == "spectacle":
        assert got == ["spectacle", "-b", "-n", "-f", "-o", "{out}"]
    if want == "import":
        assert got == ["import", "-window", "root", "{out}"]


# --- Capturer -------------------------------------------------------------------------------------

class FakeRunner:
    def __init__(self, shot=b"PNG", converted=b"JPEG", shot_rc=0, convert_rc=0):
        self.argvs = []
        self.shot, self.converted, self.shot_rc, self.convert_rc = shot, converted, shot_rc, convert_rc
        self.dirs = []

    def __call__(self, argv, timeout):
        self.argvs.append(argv)
        assert timeout <= 10
        if "magick" in argv or "convert" in argv:
            out = argv[-1]
            if self.converted is not None:
                open(out, "wb").write(self.converted)
            return self.convert_rc
        if "notify-send" in argv:
            return 0
        out = argv[-1]
        self.dirs.append(os.path.dirname(out))
        if self.shot is not None:
            open(out, "wb").write(self.shot)
        return self.shot_rc


def capturer(tmp_path, runner, tools=("spectacle", "magick", "notify-send"), env=PLASMA):
    root = proc(tmp_path, 11, env)
    return Capturer(runner=runner, which=have(*tools), uid_of=lambda kid: UID, proc_root=str(root),
                    chown=lambda path, uid, gid: None, tmp_dir=str(tmp_path))


def test_capture_success(tmp_path):
    r = FakeRunner()
    ok, reason, image = capturer(tmp_path, r).capture("kid-a", sess())
    assert (ok, reason) == (True, "") and base64.b64decode(image) == b"JPEG"
    shot, conv = r.argvs
    assert shot[:5] == ["runuser", "-u", "kid-a", "--", "env"]
    assert "WAYLAND_DISPLAY=wayland-0" in shot and "SECRET=x" not in shot
    assert shot[-6:-1] == ["spectacle", "-b", "-n", "-f", "-o"]
    assert conv[:4] == ["runuser", "-u", "kid-a", "--"]  # converted as the kid, not as root
    assert conv[4:] == ["magick", shot[-1], "-resize", "1280x>", "-quality", "70", conv[-1]]
    assert not os.path.exists(r.dirs[0])  # temp dir removed


def test_capture_uses_convert_without_magick(tmp_path):
    r = FakeRunner()
    ok, _, _ = capturer(tmp_path, r, tools=("spectacle", "convert")).capture("kid-a", sess())
    assert ok and r.argvs[1][4] == "convert"


@pytest.mark.parametrize("s,want", [(None, "no_session"), (sess(locked=True), "locked"),
                                    (sess(state="online"), "no_session"), (sess(type="tty"), "no_session")])
def test_capture_refuses_without_running_anything(tmp_path, s, want):
    r = FakeRunner()
    assert capturer(tmp_path, r).capture("kid-a", s) == (False, want, "")
    assert r.argvs == []


def test_capture_no_session_environment(tmp_path):
    r = FakeRunner()
    c = capturer(tmp_path, r, env={"PATH": "/usr/bin"})
    assert c.capture("kid-a", sess()) == (False, "no_session", "")


def test_capture_unknown_user(tmp_path):
    def no_user(kid):
        raise KeyError(kid)
    c = Capturer(runner=FakeRunner(), which=have("spectacle", "magick"), uid_of=no_user,
                 proc_root=str(proc(tmp_path, 11, PLASMA)), chown=lambda *a: None, tmp_dir=str(tmp_path))
    assert c.capture("kid-a", sess()) == (False, "no_session", "")


def test_capture_tool_and_converter_missing(tmp_path):
    assert capturer(tmp_path, FakeRunner(), tools=("magick",)).capture("kid-a", sess())[1] == "tool_missing"
    assert capturer(tmp_path / "b", FakeRunner(), tools=("spectacle",)).capture("kid-a", sess())[1] == "tool_missing"


@pytest.mark.parametrize("runner", [FakeRunner(shot=None), FakeRunner(shot=b""), FakeRunner(shot_rc=1),
                                    FakeRunner(converted=None), FakeRunner(convert_rc=1)])
def test_capture_failed_cleans_up(tmp_path, runner):
    assert capturer(tmp_path, runner).capture("kid-a", sess()) == (False, "failed", "")
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("tk-shot-")]


def test_capture_does_not_follow_a_symlinked_result(tmp_path):
    secret = tmp_path / "secret"
    secret.write_bytes(b"root only")

    class Sneaky(FakeRunner):
        def __call__(self, argv, timeout):
            if "magick" in argv:
                os.symlink(secret, argv[-1])
                return 0
            return super().__call__(argv, timeout)

    assert capturer(tmp_path, Sneaky()).capture("kid-a", sess()) == (False, "failed", "")


def test_notify(tmp_path):
    r = FakeRunner()
    capturer(tmp_path, r).notify("kid-a", sess(), "A parent took a screenshot of your screen.")
    [argv] = r.argvs
    assert argv[:5] == ["runuser", "-u", "kid-a", "--", "env"]
    assert argv[-5:] == ["notify-send", "-a", "Screen time", "Screen time",
                         "A parent took a screenshot of your screen."]


def test_notify_without_tool_does_nothing(tmp_path):
    r = FakeRunner()
    capturer(tmp_path, r, tools=("spectacle", "magick")).notify("kid-a", sess(), "x")
    assert r.argvs == []
