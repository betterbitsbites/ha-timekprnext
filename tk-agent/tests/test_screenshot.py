import base64
import os
import socket
import subprocess

import pytest

from tk_agent.screenshot import CAPTURE_SH, MAX_JPEG_BYTES, Account, Capturer, choose_tool, compositor_desktop, kid_env
from tk_agent.sessions import Session

UID = os.getuid()
JPEG = b"\xff\xd8\xff\xe0JPEGDATA"


def sess(**kw):
    base = dict(id="3", cls="user", type="wayland", state="active", locked=False, remote=False, desktop="KDE")
    base.update(kw)
    return Session(**base)


def runtime(tmp_path, sockets=("wayland-0",), files=()):
    rt = tmp_path / "run" / str(UID)
    rt.mkdir(parents=True, exist_ok=True)
    keep = []
    for name in sockets:
        s = socket.socket(socket.AF_UNIX)
        s.bind(str(rt / name))
        keep.append(s)
    for name in files:
        (rt / name).write_text("x")
    return str(tmp_path / "run"), keep


# --- kid_env: built from logind and the kid's runtime dir, never from the kid's processes ------------

def test_kid_env_wayland(tmp_path):
    root, _keep = runtime(tmp_path, sockets=("wayland-1", "wayland-0"), files=("wayland-9",))
    env = kid_env(UID, sess(), root)
    rt = f"{root}/{UID}"
    assert env == {"XDG_RUNTIME_DIR": rt, "DBUS_SESSION_BUS_ADDRESS": f"unix:path={rt}/bus",
                   "XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "KDE", "WAYLAND_DISPLAY": "wayland-0"}


def test_kid_env_wayland_ignores_non_sockets_and_needs_one(tmp_path):
    root, _keep = runtime(tmp_path, sockets=(), files=("wayland-0",))
    assert kid_env(UID, sess(), root) is None
    assert kid_env(UID, sess(), str(tmp_path / "nowhere")) is None


def test_kid_env_x11_from_logind_display(tmp_path):
    root, _keep = runtime(tmp_path, sockets=(), files=("xauth_AbC",))
    env = kid_env(UID, sess(type="x11", display=":1", desktop=""), root)
    assert env["DISPLAY"] == ":1" and env["XAUTHORITY"] == f"{root}/{UID}/xauth_AbC"
    assert "WAYLAND_DISPLAY" not in env and "XDG_CURRENT_DESKTOP" not in env
    assert kid_env(UID, sess(type="x11", display=""), root) is None


# --- choose_tool --------------------------------------------------------------------------------------

def have(*names):
    return lambda b: f"/usr/bin/{b}" if b in names else None


@pytest.mark.parametrize("desk,typ,tools,want", [
    ("plasma", "wayland", ("spectacle",), "spectacle"),  # logind Desktop on CachyOS (plasma-login-manager)
    ("KDE", "wayland", ("spectacle",), "spectacle"),
    ("KDE", "x11", ("spectacle", "import"), "spectacle"),
    ("Openbox", "x11", ("import",), "import"),
    ("", "x11", ("import",), "import"),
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
        # -i: its own instance; without it a spectacle the kid has open takes over, closes and
        # writes the file too late (seen on Plasma 6)
        assert got == ["spectacle", "-b", "-i", "-n", "-f", "-o", "{out}"]
    if want == "import":
        assert got == ["import", "-window", "root", "{out}"]


# --- Capturer -----------------------------------------------------------------------------------------

class FakeRunner:
    def __init__(self, rc=0, out=JPEG):
        self.rc, self.out = rc, out
        self.argvs = []

    def __call__(self, argv, timeout):
        self.argvs.append((argv, timeout))
        return self.rc, self.out


ACCOUNT = Account(uid=UID, gid=4242, home="/home/kid-a")


def capturer(tmp_path, runner, tools=("spectacle", "magick", "notify-send")):
    root, keep = runtime(tmp_path)
    c = Capturer(runner=runner, which=have(*tools), account_of=lambda kid: ACCOUNT, runtime_root=root,
                 proc_root=str(tmp_path / "no-proc"))  # never the test machine's own processes
    c._keep = keep
    return c


def test_capture_success_runs_one_shell_as_the_kid_without_pam(tmp_path):
    r = FakeRunner()
    ok, reason, image = capturer(tmp_path, r).capture("kid-a", sess())
    assert (ok, reason) == (True, "") and base64.b64decode(image) == JPEG
    [(argv, timeout)] = r.argvs
    assert timeout <= 12  # below the add-on's 15 s "no answer"
    assert argv[:7] == ["setpriv", f"--reuid={UID}", "--regid=4242", "--init-groups", "env", "-i", "HOME=/home/kid-a"]
    assert "USER=kid-a" in argv and "WAYLAND_DISPLAY=wayland-0" in argv and "XDG_CURRENT_DESKTOP=KDE" in argv
    i = argv.index("sh")
    assert argv[i:] == ["sh", "-c", CAPTURE_SH, "tk-shot", "magick", "spectacle", "-b", "-i", "-n", "-f", "-o", "{out}"]


def test_capture_uses_convert_without_magick(tmp_path):
    r = FakeRunner()
    assert capturer(tmp_path, r, tools=("spectacle", "convert")).capture("kid-a", sess())[0]
    assert r.argvs[0][0][r.argvs[0][0].index("tk-shot") + 1] == "convert"


@pytest.mark.parametrize("s,want", [(None, "no_session"), (sess(locked=True), "locked"),
                                    (sess(state="online"), "no_session"), (sess(type="tty"), "no_session")])
def test_capture_refuses_without_running_anything(tmp_path, s, want):
    r = FakeRunner()
    assert capturer(tmp_path, r).capture("kid-a", s) == (False, want, "")
    assert r.argvs == []


def test_capture_unknown_user_or_no_display(tmp_path):
    def no_user(kid):
        raise KeyError(kid)
    c = Capturer(runner=FakeRunner(), which=have("spectacle", "magick"), account_of=no_user,
                 runtime_root=str(tmp_path))
    assert c.capture("kid-a", sess()) == (False, "no_session", "")
    c = Capturer(runner=FakeRunner(), which=have("spectacle", "magick"), account_of=lambda k: ACCOUNT,
                 runtime_root=str(tmp_path / "empty"))
    assert c.capture("kid-a", sess()) == (False, "no_session", "")


def test_capture_tool_and_converter_missing(tmp_path):
    assert capturer(tmp_path, FakeRunner(), tools=("magick",)).capture("kid-a", sess())[1] == "tool_missing"
    assert capturer(tmp_path / "b", FakeRunner(), tools=("spectacle",)).capture("kid-a", sess())[1] == "tool_missing"


@pytest.mark.parametrize("runner", [FakeRunner(rc=4), FakeRunner(out=b""), FakeRunner(out=b"PNG not jpeg"),
                                    FakeRunner(out=JPEG + b"x" * MAX_JPEG_BYTES)])
def test_capture_failed(tmp_path, runner):
    assert capturer(tmp_path, runner).capture("kid-a", sess()) == (False, "failed", "")


def test_notify(tmp_path):
    r = FakeRunner(out=b"")
    capturer(tmp_path, r).notify("kid-a", sess(), "A parent took a screenshot of your screen.")
    [(argv, _)] = r.argvs
    assert argv[0] == "setpriv" and "WAYLAND_DISPLAY=wayland-0" in argv
    assert argv[-5:] == ["notify-send", "-a", "Screen time", "Screen time",
                         "A parent took a screenshot of your screen."]


def test_notify_without_tool_does_nothing(tmp_path):
    r = FakeRunner()
    capturer(tmp_path, r, tools=("spectacle", "magick")).notify("kid-a", sess(), "x")
    assert r.argvs == []


# --- the capture shell itself (run for real with fake tools) ----------------------------------------

def fake_tools(tmp_path, shot_body):
    b = tmp_path / "bin"
    b.mkdir()
    (b / "spectacle").write_text(f"#!/bin/sh\nfor a; do out=$a; done\n{shot_body}\n")
    (b / "magick").write_text('#!/bin/sh\nprintf "\\377\\330JPEG:"; cat "$1"\n')
    for f in b.iterdir():
        f.chmod(0o755)
    rt = tmp_path / "rt"
    rt.mkdir()
    return {"PATH": f"{b}:/usr/bin:/bin", "XDG_RUNTIME_DIR": str(rt)}, rt


def run_sh(env):
    return subprocess.run(["sh", "-c", CAPTURE_SH, "tk-shot", "magick", "spectacle", "-b", "-i", "-n", "-f", "-o", "{out}"],
                          env=env, capture_output=True)


def test_capture_shell_success_and_cleanup(tmp_path):
    env, rt = fake_tools(tmp_path, 'printf PNGDATA > "$out"')
    p = run_sh(env)
    assert p.returncode == 0 and p.stdout == b"\xff\xd8JPEG:PNGDATA"
    assert list(rt.iterdir()) == []  # the kid's temp dir is gone


@pytest.mark.parametrize("body", ["exit 0", "exit 1", ': > "$out"'])
def test_capture_shell_failure_and_cleanup(tmp_path, body):
    env, rt = fake_tools(tmp_path, body)
    p = run_sh(env)
    assert p.returncode != 0 and p.stdout == b""
    assert list(rt.iterdir()) == []


@pytest.mark.parametrize("body", ["echo 'symbol lookup error: x' >&2; exit 127",
                                  "echo 'no screen' >&2; exit 0"])
def test_capture_shell_failure_passes_the_tool_error(tmp_path, body):
    env, rt = fake_tools(tmp_path, body)
    p = run_sh(env)
    assert p.returncode == 4
    assert p.stdout.strip() in (b"symbol lookup error: x", b"no screen")
    assert list(rt.iterdir()) == []


def test_capture_shell_failure_error_is_capped(tmp_path):
    env, _ = fake_tools(tmp_path, "head -c 5000 /dev/zero | tr '\\0' e >&2; exit 1")
    assert len(run_sh(env).stdout) <= 400


@pytest.mark.parametrize("rc,why", [(3, "cannot create a temp dir in the kid's runtime dir"),
                                    (4, "the capture tool wrote no picture")])
def test_capture_failure_reason_logged(tmp_path, caplog, rc, why):
    capturer(tmp_path, FakeRunner(rc=rc, out=b"")).capture("kid-a", sess())
    assert why in caplog.text


def test_capture_failure_logs_the_tool_error(tmp_path, caplog):
    err = b"spectacle: symbol lookup error: spectacle: undefined symbol: _ZN5QMenu\x1b[31m\nsecond line\n"
    ok = capturer(tmp_path, FakeRunner(rc=4, out=err)).capture("kid-a", sess())
    assert ok == (False, "failed", "")
    assert "the capture tool wrote no picture: spectacle: symbol lookup error" in caplog.text
    assert "\x1b" not in caplog.text and "second line" not in caplog.text


def test_capture_failure_error_is_shortened(tmp_path, caplog):
    capturer(tmp_path, FakeRunner(rc=4, out=b"e" * 400)).capture("kid-a", sess())
    assert "e" * 201 not in caplog.text and "e" * 200 in caplog.text


# --- compositor_desktop: only when logind has no Desktop (e.g. CachyOS's login manager) ---------------

def fake_proc(tmp_path, procs):
    """procs: (pid, comm, uid); a pid dir with comm and status as the kernel writes them."""
    root = tmp_path / "proc"
    root.mkdir(exist_ok=True)
    (root / "self").mkdir(exist_ok=True)  # not a pid: skipped
    for pid, comm, uid in procs:
        d = root / str(pid)
        d.mkdir()
        (d / "comm").write_text(comm + "\n")
        (d / "status").write_text(f"Name:\t{comm}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n")
    return str(root)


@pytest.mark.parametrize("comm,want", [("kwin_wayland", "KDE"), ("kwin_x11", "KDE"), ("sway", "sway"),
                                       ("Hyprland", "Hyprland"), ("labwc", "labwc"), ("gnome-shell", "GNOME"),
                                       ("bash", "")])
def test_compositor_desktop_from_the_kids_processes(tmp_path, comm, want):
    root = fake_proc(tmp_path, [(10, "kwin_wayland", UID + 1), (20, comm, UID)])
    assert compositor_desktop(UID, root) == want


def test_compositor_desktop_without_proc(tmp_path):
    assert compositor_desktop(UID, str(tmp_path / "nowhere")) == ""


def test_capture_without_logind_desktop_takes_the_compositor(tmp_path):
    r = FakeRunner()
    c = capturer(tmp_path, r)
    c._proc_root = fake_proc(tmp_path, [(42, "kwin_wayland", UID)])
    ok, reason, _ = c.capture("kid-a", sess(desktop=""))
    assert (ok, reason) == (True, "")
    argv = r.argvs[0][0]
    assert "XDG_CURRENT_DESKTOP=KDE" in argv and argv[argv.index("tk-shot") + 2] == "spectacle"


def test_capture_logind_desktop_wins_over_processes(tmp_path):
    r = FakeRunner()
    c = capturer(tmp_path, r, tools=("grim", "magick"))
    c._proc_root = fake_proc(tmp_path, [(42, "kwin_wayland", UID)])
    assert c.capture("kid-a", sess(desktop="sway"))[0]
    assert "XDG_CURRENT_DESKTOP=sway" in r.argvs[0][0]
