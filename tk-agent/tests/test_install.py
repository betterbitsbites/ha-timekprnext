"""packaging/install.sh: distribution detection and a file-level install into a scratch root."""
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[1] / "packaging"
SCRIPT = PKG / "install.sh"

OS_RELEASE = {
    "arch": 'ID=arch\n',
    "manjaro": 'ID=manjaro\nID_LIKE=arch\n',
    "endeavouros": 'ID="endeavouros"\nID_LIKE="arch"\n',
    "cachyos": 'ID=cachyos\nID_LIKE=arch\n',
    "debian": 'ID=debian\n',
    "ubuntu": 'ID=ubuntu\nID_LIKE=debian\n',
    "linuxmint": 'ID=linuxmint\nID_LIKE="ubuntu debian"\n',
    "pop": 'ID=pop\nID_LIKE="ubuntu debian"\n',
    "fedora": 'ID=fedora\n',
    "nobara": 'ID=nobara\nID_LIKE="rhel centos fedora"\n',
    "opensuse": 'ID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"\n',
}
FAMILY = {"arch": "arch", "manjaro": "arch", "endeavouros": "arch", "cachyos": "arch",
          "debian": "debian", "ubuntu": "debian", "linuxmint": "debian", "pop": "debian",
          "fedora": "fedora", "nobara": "fedora", "opensuse": "unknown"}


def run(tmp_path, *args, os_release="ID=debian\n", check=True):
    rel = tmp_path / "os-release"
    rel.write_text(os_release)
    env = {**os.environ, "TK_ROOT": str(tmp_path / "root"), "TK_OS_RELEASE": str(rel)}
    p = subprocess.run(["sh", str(SCRIPT), *args], env=env, capture_output=True, text=True)
    if check:
        assert p.returncode == 0, p.stdout + p.stderr
    return p


@pytest.mark.parametrize("distro", sorted(OS_RELEASE))
def test_detects_the_distribution_family(tmp_path, distro):
    assert run(tmp_path, "--detect", os_release=OS_RELEASE[distro]).stdout.strip() == FAMILY[distro]


def test_unknown_distribution_needs_no_deps(tmp_path):
    p = run(tmp_path, os_release=OS_RELEASE["opensuse"], check=False)
    assert p.returncode != 0
    assert "--no-deps" in p.stderr


def test_install_into_root(tmp_path):
    run(tmp_path, "--no-deps")
    root = tmp_path / "root"
    lib = root / "usr/local/lib/tk-agent"
    assert (lib / "tk_agent/main.py").is_file() and (lib / "tk_protocol/bus.py").is_file()
    unit = (root / "etc/systemd/system/tk-agent.service").read_text()
    assert "PYTHONPATH=/usr/lib/tk-agent:/usr/local/lib/tk-agent" in unit
    conf = root / "etc/tk-agent.conf"
    assert stat.S_IMODE(conf.stat().st_mode) == 0o600
    assert (root / "usr/local/share/doc/tk-agent/tk-agent.conf.example").is_file()
    # the installed code imports with nothing but the path the unit sets
    subprocess.run([sys.executable, "-c", "import tk_agent.main, tk_protocol.bus"],
                   env={"PYTHONPATH": str(lib), "PATH": os.environ["PATH"]}, check=True)


def test_reinstall_keeps_the_config_and_replaces_the_code(tmp_path):
    run(tmp_path, "--no-deps")
    root = tmp_path / "root"
    conf = root / "etc/tk-agent.conf"
    conf.write_text("[mqtt]\nhost = mine\n")
    stale = root / "usr/local/lib/tk-agent/tk_agent/gone.py"
    stale.write_text("")
    run(tmp_path, "--no-deps")
    assert conf.read_text() == "[mqtt]\nhost = mine\n"
    assert not stale.exists()


def test_uninstall_removes_code_and_unit_but_keeps_the_config(tmp_path):
    run(tmp_path, "--no-deps")
    run(tmp_path, "--uninstall")
    root = tmp_path / "root"
    assert not (root / "usr/local/lib/tk-agent").exists()
    assert not (root / "etc/systemd/system/tk-agent.service").exists()
    assert (root / "etc/tk-agent.conf").is_file()


def test_pkgbuild_uses_the_private_library_dir():
    text = (PKG / "PKGBUILD").read_text()
    assert "/usr/lib/tk-agent" in text and "purelib" not in text
