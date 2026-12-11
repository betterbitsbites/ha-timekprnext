import io
import os
import tarfile

import pytest

from tk_agent.update import ARCHIVE_URL, UNIT, Updater


def archive(files: dict[str, str], extra=None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            tf.addfile(info, io.BytesIO(data))
        for info in extra or []:
            tf.addfile(info)
    return buf.getvalue()


GOOD = {"ha-timekprnext-0.22.6/tk-agent/packaging/install.sh": "#!/bin/sh\n",
        "ha-timekprnext-0.22.6/tk-agent/tk_agent/__init__.py": "__version__ = '0.7.5'\n"}


class Runs:
    def __init__(self, rc=0):
        self.calls, self.rc = [], rc

    def __call__(self, argv):
        self.calls.append(argv)

        class R:
            returncode, stdout, stderr = self.rc, "", "unit exists" if self.rc else ""
        return R()


def updater(tmp_path, data=None, rc=0):
    fetched = []

    def fetch(url):
        fetched.append(url)
        return archive(GOOD) if data is None else data
    runs = Runs(rc)
    return Updater(str(tmp_path / "update"), fetch=fetch, run=runs), fetched, runs


def test_prepare_downloads_the_tag_and_finds_install_sh(tmp_path):
    u, fetched, _ = updater(tmp_path)
    path = u.prepare("v0.22.6")
    assert fetched == [ARCHIVE_URL.format(tag="v0.22.6")]
    assert fetched[0] == "https://github.com/betterbitsbites/ha-timekprnext/archive/refs/tags/v0.22.6.tar.gz"
    assert path.endswith("ha-timekprnext-0.22.6/tk-agent/packaging/install.sh") and os.path.isfile(path)
    assert path.startswith(str(tmp_path / "update"))


@pytest.mark.parametrize("name", ["../evil.sh", "/tmp/evil.sh", "a/../../evil.sh"])
def test_prepare_refuses_paths_outside(tmp_path, name):
    u, *_ = updater(tmp_path, data=archive({**GOOD, name: "x"}))
    with pytest.raises(ValueError):
        u.prepare("v0.22.6")
    assert not (tmp_path / "evil.sh").exists()


def test_prepare_skips_links(tmp_path):
    link = tarfile.TarInfo("ha-timekprnext-0.22.6/link")
    link.type, link.linkname = tarfile.SYMTYPE, "/etc/shadow"
    u, *_ = updater(tmp_path, data=archive(GOOD, [link]))
    u.prepare("v0.22.6")
    assert not os.path.lexists(tmp_path / "update" / "v0.22.6" / "ha-timekprnext-0.22.6" / "link")


def test_prepare_needs_install_sh(tmp_path):
    u, *_ = updater(tmp_path, data=archive({"x/README.md": "hi"}))
    with pytest.raises(ValueError, match="install.sh"):
        u.prepare("v0.22.6")


def test_prepare_replaces_an_older_download(tmp_path):
    u, *_ = updater(tmp_path)
    old = tmp_path / "update" / "v0.22.1"
    old.mkdir(parents=True)
    u.prepare("v0.22.6")
    assert not old.exists()


def test_launch_runs_install_sh_outside_the_agent(tmp_path):
    u, _, runs = updater(tmp_path)
    u.launch("/var/lib/tk-agent/update/v0.22.6/x/tk-agent/packaging/install.sh")
    assert runs.calls == [["systemd-run", "--unit", UNIT, "--collect", "--quiet", "--",
                           "/bin/sh", "/var/lib/tk-agent/update/v0.22.6/x/tk-agent/packaging/install.sh"]]


def test_launch_failure_raises(tmp_path):
    u, *_ = updater(tmp_path, rc=1)
    with pytest.raises(RuntimeError, match="unit exists"):
        u.launch("/x/install.sh")


def test_packaged_only_under_usr_lib(tmp_path):
    assert Updater(str(tmp_path), module_file="/usr/lib/tk-agent/tk_agent/update.py").packaged()
    assert not Updater(str(tmp_path), module_file="/usr/local/lib/tk-agent/tk_agent/update.py").packaged()
