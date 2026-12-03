import os

import pytest

from tk_agent.playing import ProcScanner, find_playing, parse_activities

KID_FIELD = (".*java.*;.*minecraft.*;.*(L|l)unar.*;.*wine.*;.*steam.*;.*BloonsTD6.*")


def test_parse_masks_and_descriptions():
    acts = parse_activities(".*steam.*[Steam];.*java.*;  ;.*[Mm]inecraft.*[Minecraft]")
    assert [(a.label, a.pattern.pattern) for a in acts] == [
        ("Steam", "^.*steam.*$"), ("", "^.*java.*$"), ("Minecraft", "^.*Mminecraft.*$")]


def test_parse_invalid_regex_is_escaped_like_timekpr():
    (a,) = parse_activities("game(1")
    assert a.pattern.match("game(1") and not a.pattern.match("game1")


def test_parse_empty_field():
    assert parse_activities("") == []


def test_find_by_executable_path_uses_description_or_name():
    acts = parse_activities(KID_FIELD + ";.*Factorio.*[Factorio]")
    procs = [("/usr/lib/jvm/java-21-openjdk/bin/java", "java -jar launcher.jar"),
             ("/usr/bin/bash", "bash"),
             ("/opt/games/Factorio/bin/factorio", "factorio"),
             ("/usr/lib/jvm/java-21-openjdk/bin/java", "java -Xmx2G")]
    assert find_playing(acts, procs) == ["Factorio", "java"]


def test_find_falls_back_to_command_line():
    """Enhanced monitor in timekpr: the pattern only matches the command line."""
    acts = parse_activities(KID_FIELD)
    procs = [("/usr/bin/python3.12", "python3 /home/kid/BloonsTD6/run.py"), ("/usr/bin/bash", "bash")]
    assert find_playing(acts, procs) == ["BloonsTD6"]


def test_find_nothing():
    assert find_playing(parse_activities(KID_FIELD), [("/usr/bin/bash", "bash")]) == []
    assert find_playing([], [("/usr/lib/jvm/bin/java", "java")]) == []


def _proc(root, pid, uid_owner_target, exe, cmdline):
    d = root / str(pid)
    d.mkdir()
    os.symlink(exe, d / "exe")
    (d / "cmdline").write_bytes(cmdline.encode().replace(b" ", b"\x00") + b"\x00")


def test_scanner_reads_exe_and_cmdline_of_the_users_processes(tmp_path):
    _proc(tmp_path, 101, None, "/usr/lib/jvm/bin/java", "java -jar mc.jar")
    (tmp_path / "self").mkdir()  # not a pid
    gone = tmp_path / "102"
    gone.mkdir()  # a process that vanished: no exe
    scanner = ProcScanner(str(tmp_path), uid_of=lambda user: os.getuid())
    assert scanner.processes("kid") == [("/usr/lib/jvm/bin/java", "java -jar mc.jar")]


def test_scanner_skips_other_users(tmp_path):
    _proc(tmp_path, 101, None, "/usr/lib/jvm/bin/java", "java")
    scanner = ProcScanner(str(tmp_path), uid_of=lambda user: os.getuid() + 1)
    assert scanner.processes("kid") == []


def test_scanner_unknown_user_raises(tmp_path):
    scanner = ProcScanner(str(tmp_path))
    with pytest.raises(KeyError):
        scanner.processes("no-such-user-xyz")
