import os
import shutil

from tk_agent.gamelike import GameDetector

TCK = 100  # clock ticks per second in the fake /proc


def fake_proc(root, pid, exe, cmdline, utime=0, stime=0, start=1000, fdinfo=None):
    """A /proc/<pid> with exe link, cmdline, stat and fdinfo; called again it updates the counters."""
    d = root / str(pid)
    d.mkdir(parents=True, exist_ok=True)
    link = d / "exe"
    if not link.is_symlink():
        os.symlink(exe, link)
    (d / "cmdline").write_bytes(b"\x00".join(a.encode() for a in cmdline) + b"\x00")
    rest = ["S", "1"] + ["0"] * 9 + [str(utime), str(stime)] + ["0"] * 6 + [str(start)] + ["0"] * 10
    (d / "stat").write_text(f"{pid} ({os.path.basename(exe)[:15]}) " + " ".join(rest) + "\n")
    fd = d / "fdinfo"
    if fd.exists():
        shutil.rmtree(fd)
    fd.mkdir()
    for name, text in (fdinfo or {}).items():
        (fd / name).write_text(text)


def detector(root):
    return GameDetector(proc_root=str(root), uid_of=lambda u: os.getuid(), clk_tck=TCK)


def run(det, root, steps, pid=10, exe="/opt/g/game", cmd=("/opt/g/game",), share=0.3, step_s=45):
    """Observe at t = 0, 45, ...; the process uses `share` of a core between observations."""
    out = []
    for i in range(steps):
        t = i * step_s
        fake_proc(root, pid, exe, list(cmd), utime=int(t * share * TCK))
        out.append(det.observe("kid-a", float(t)))
    return out


def test_cpu_sign_needs_180_s(tmp_path):
    out = run(detector(tmp_path), tmp_path, 6)
    assert out[:5] == [[], [], [], [], []]  # t=0 has no delta; 45..180 s of signs since t=45
    assert out[5] == [("/opt/g/game", "game")]  # t=225: 180 s since the first sign


def test_low_cpu_is_no_sign(tmp_path):
    assert run(detector(tmp_path), tmp_path, 10, share=0.1)[-1] == []


def test_gpu_sign_counts_without_cpu(tmp_path):
    det = detector(tmp_path)
    out = []
    for i in range(6):
        info = {"5": f"drm-client-id:\t7\ndrm-engine-gfx:\t{i * 10**9} ns\n"}
        fake_proc(tmp_path, 10, "/opt/g/game", ["game"], fdinfo=info)
        out.append(det.observe("kid-a", i * 45.0))
    assert out[4] == [] and out[5] == [("/opt/g/game", "game")]


def test_gpu_client_counted_once(tmp_path):
    det = detector(tmp_path)
    same = "drm-client-id:\t7\ndrm-engine-render:\t{} ns\n"
    for i in range(6):
        # the second fd repeats the same client: its constant value must not hide that the engine time grows
        info = {"5": same.format(i * 10**9), "6": same.format(i * 10**9)}
        fake_proc(tmp_path, 10, "/opt/g/game", ["game"], fdinfo=info)
        last = det.observe("kid-a", i * 45.0)
    assert last == [("/opt/g/game", "game")]


def test_flat_gpu_is_no_sign(tmp_path):
    det = detector(tmp_path)
    for i in range(8):
        fake_proc(tmp_path, 10, "/opt/g/game", ["game"], fdinfo={"5": "drm-client-id:\t7\ndrm-engine-gfx:\t5 ns\n"})
        last = det.observe("kid-a", i * 45.0)
    assert last == []


def test_gap_resets(tmp_path):
    det = detector(tmp_path)
    cpu = 0
    seen = {}
    for i in range(12):
        t = i * 45
        if t != 135:  # no CPU growth between 90 and 135
            cpu += int(45 * 0.3 * TCK)
        fake_proc(tmp_path, 10, "/opt/g/game", ["game"], utime=cpu)
        seen[t] = det.observe("kid-a", float(t))
    assert seen[315] == [] and seen[360] == [("/opt/g/game", "game")]  # signs again from 180, 180 s later


def test_restart_starts_over(tmp_path):
    det = detector(tmp_path)
    for i in range(3):  # t = 0, 45, 90
        fake_proc(tmp_path, 10, "/opt/g/game", ["game"], utime=int(i * 45 * 0.3 * TCK))
        det.observe("kid-a", i * 45.0)
    shutil.rmtree(tmp_path / "10")
    for i in range(3, 6):  # a new process of the same game from t = 135
        fake_proc(tmp_path, 11, "/opt/g/game", ["game"], utime=int((i - 3) * 45 * 0.3 * TCK), start=5000)
        last = det.observe("kid-a", i * 45.0)
    assert last == []  # t=225: only 45 s of signs for the new process


def test_reused_pid_is_a_new_process(tmp_path):
    det = detector(tmp_path)
    for i in range(3):
        fake_proc(tmp_path, 10, "/opt/g/game", ["game"], utime=int(i * 45 * 0.3 * TCK))
        det.observe("kid-a", i * 45.0)
    for i in range(3, 6):  # same pid, other start time
        fake_proc(tmp_path, 10, "/opt/g/game", ["game"], utime=int((i - 3) * 45 * 0.3 * TCK), start=9000)
        last = det.observe("kid-a", i * 45.0)
    assert last == []


def test_not_games_left_out(tmp_path):
    assert run(detector(tmp_path), tmp_path, 8, exe="/usr/lib/firefox/firefox", cmd=("firefox",), share=0.9)[-1] == []


def test_other_users_left_out(tmp_path):
    det = GameDetector(proc_root=str(tmp_path), uid_of=lambda u: os.getuid() + 1, clk_tck=TCK)
    assert run(det, tmp_path, 8)[-1] == []


def test_one_entry_per_exe(tmp_path):
    det = detector(tmp_path)
    for i in range(6):
        for pid in (10, 11):
            fake_proc(tmp_path, pid, "/opt/g/game", ["game"], utime=int(i * 45 * 0.3 * TCK), start=pid)
        last = det.observe("kid-a", i * 45.0)
    assert last == [("/opt/g/game", "game")]


def test_names(tmp_path):
    cases = [
        ("/usr/bin/wine64-preloader", ("Z:\\Games\\HK\\Hollow Knight.exe", "-x"), "Hollow Knight.exe"),
        ("/usr/lib/jvm/bin/java", ("java", "-Xmx2G", "-jar", "/x/launcher.jar"), "launcher.jar"),
        ("/usr/lib/jvm/bin/java", ("java", "net.Main"), "java"),
        ("/home/k/.local/share/Steam/ubuntu12_32/reaper", ("reaper", "SteamLaunch", "AppId=730", "--"), "Steam app 730"),
        ("/opt/g/game.x86_64", ("./game.x86_64",), "game.x86_64"),
    ]
    for pid, (exe, cmd, name) in enumerate(cases, start=20):
        det = detector(tmp_path)
        out = run(det, tmp_path, 6, pid=pid, exe=exe, cmd=cmd)
        assert out[-1] == [(exe, name)]
        shutil.rmtree(tmp_path / str(pid))


def test_vanished_process_is_skipped(tmp_path):
    det = detector(tmp_path)
    fake_proc(tmp_path, 10, "/opt/g/game", ["game"])
    det.observe("kid-a", 0.0)
    (tmp_path / "10" / "stat").unlink()
    assert det.observe("kid-a", 45.0) == []


def test_reset_forgets(tmp_path):
    det = detector(tmp_path)
    run(det, tmp_path, 5)  # t = 0..180, not yet a candidate
    det.reset("kid-a")
    fake_proc(tmp_path, 10, "/opt/g/game", ["/opt/g/game"], utime=int(225 * 0.3 * TCK))
    assert det.observe("kid-a", 225.0) == []  # no delta after a reset


# --- final review fixes ----------------------------------------------------------------------------

def test_deleted_exe_is_reported_without_suffix(tmp_path):
    out = run(detector(tmp_path), tmp_path, 6, exe="/opt/g/game (deleted)", cmd=("/opt/g/game",))
    assert out[-1] == [("/opt/g/game", "game")]


def test_deleted_not_game_left_out(tmp_path):
    out = run(detector(tmp_path), tmp_path, 8, exe="/usr/lib/firefox/firefox (deleted)", cmd=("firefox",), share=0.9)
    assert out[-1] == []


def test_tiny_gpu_growth_is_no_sign(tmp_path):
    det = detector(tmp_path)
    for i in range(8):  # 2.5 ms of engine time per 45 s, like an idle browser GPU process
        fake_proc(tmp_path, 10, "/opt/g/game", ["game"], fdinfo={"5": f"drm-client-id:\t7\ndrm-engine-gfx:\t{i * 2_500_000} ns\n"})
        last = det.observe("kid-a", i * 45.0)
    assert last == []


def test_compositors_players_and_case(tmp_path):
    for pid, exe in enumerate(("/usr/bin/sway", "/usr/lib/Xorg", "/usr/bin/mpv", "/app/discord/Discord", "/usr/bin/kitty"), start=30):
        assert run(detector(tmp_path), tmp_path, 8, pid=pid, exe=exe, cmd=(exe,), share=0.9)[-1] == [], exe
        shutil.rmtree(tmp_path / str(pid))
