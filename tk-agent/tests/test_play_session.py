"""Play time on demand (spec 2026-12-23-play-session-design.md): the placeholder and ending games."""
import os
import signal

from tk_agent.play_session import PlaySessions
from tk_agent.playing import parse_activities
from tk_agent.screenshot import Account

KID_UID = 1001
ACCT = Account(uid=KID_UID, gid=1001, home="/home/kid-a")


class FakeProc:
    def __init__(self, argv):
        self.argv = argv
        self.code = None
        self.signals = []

    def poll(self):
        return self.code

    def send_signal(self, sig):
        self.signals.append(sig)
        self.code = -sig


def make(tmp_path, **kw):
    src = tmp_path / "sleep"
    src.write_bytes(b"ELF sleep")
    started, kills = [], []

    def popen(argv):
        p = FakeProc(argv)
        started.append(p)
        return p

    proc_root = tmp_path / "proc"
    proc_root.mkdir()
    ps = PlaySessions(path=str(tmp_path / "lib/tk-agent/tk-playtime"), src=str(src), popen=popen,
                      account_of=lambda kid: ACCT, proc_root=str(proc_root),
                      kill=lambda pid, sig: kills.append((pid, sig)), sleep=lambda s: None, **kw)
    return ps, started, kills, proc_root


def fake_pid(proc_root, pid, exe, uid=KID_UID, start=100):
    d = proc_root / str(pid)
    d.mkdir()
    os.symlink(exe, d / "exe")
    os.lchown(d / "exe", uid, -1) if os.geteuid() == 0 else None
    (d / "stat").write_text(f"{pid} (x) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 {start} 0 0\n")


def test_install_copies_the_program_once(tmp_path):
    ps, *_ = make(tmp_path)
    ps.install()
    f = tmp_path / "lib/tk-agent/tk-playtime"
    assert f.read_bytes() == b"ELF sleep" and oct(f.stat().st_mode & 0o777) == "0o755"
    assert oct((tmp_path / "lib/tk-agent").stat().st_mode & 0o777) == "0o755"
    mtime = f.stat().st_mtime_ns
    ps.install()
    assert f.stat().st_mtime_ns == mtime


def test_start_runs_the_placeholder_as_the_kid_once(tmp_path):
    ps, started, *_ = make(tmp_path)
    assert ps.start("kid-a", 1800) is True
    argv = started[0].argv
    assert argv[:3] == ["setpriv", "--reuid=1001", "--regid=1001"]
    assert argv[-2:] == [str(tmp_path / "lib/tk-agent/tk-playtime"), "1800"]
    assert ps.running("kid-a")
    assert ps.start("kid-a", 900) is False and len(started) == 1


def test_stop_ends_the_placeholder(tmp_path):
    ps, started, *_ = make(tmp_path)
    ps.start("kid-a", 60)
    ps.stop("kid-a")
    assert started[0].signals == [signal.SIGTERM] and not ps.running("kid-a")
    ps.stop("kid-a")  # nothing running: no error


def test_placeholder_that_ended_is_not_running(tmp_path):
    ps, started, *_ = make(tmp_path)
    ps.start("kid-a", 60)
    started[0].code = 0
    assert not ps.running("kid-a")
    assert ps.start("kid-a", 60) is True


def test_kill_games_ends_matching_processes_of_the_kid(tmp_path):
    ps, _, kills, proc = make(tmp_path, uid_of_link=lambda p: KID_UID if "/9" not in p else 0)
    fake_pid(proc, 10, "/home/kid-a/.local/share/Steam/steamapps/common/CS2/cs2")
    fake_pid(proc, 11, "/usr/bin/kwrite")
    fake_pid(proc, 9, "/home/kid-a/.local/share/Steam/steamapps/common/Other/game")  # owned by root
    acts = parse_activities(".*/(ubuntu12_32/reaper|steamapps/common/.*)[Steam];.*/tk-agent/tk-playtime[Play time]")
    ended = ps.kill_games("kid-a", acts)
    assert ended == [10]
    assert kills == [(10, signal.SIGTERM), (10, signal.SIGKILL)]  # still there after the wait


def test_kill_games_spares_a_process_that_left(tmp_path):
    ps, _, kills, proc = make(tmp_path, uid_of_link=lambda p: KID_UID)
    fake_pid(proc, 10, "/opt/g/game")
    acts = parse_activities(".*/g/game[G]")
    ps._sleep = lambda s: (proc / "10" / "stat").write_text("10 (x) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 999 0 0\n")
    ps.kill_games("kid-a", acts)
    assert kills == [(10, signal.SIGTERM)]  # pid reused by another process: no SIGKILL
