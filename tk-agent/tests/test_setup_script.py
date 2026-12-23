"""setup-kid-pc.sh: run with a scratch root (TK_ROOT) and stub commands that log their arguments."""
import hashlib
import os
import subprocess
from pathlib import Path

import pytest

from test_install import FAMILY, OS_RELEASE

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "setup-kid-pc.sh"


def stub(tmp_path, name, body=""):
    """A command in tmp_path/bin that logs `name args` to calls.log, then runs `body` (bash)."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    f = bindir / name
    f.write_text(f'#!/bin/bash\necho "{name} $*" >> "{tmp_path}/calls.log"\n{body}\n')
    f.chmod(0o755)


def calls(tmp_path):
    log = tmp_path / "calls.log"
    return log.read_text().splitlines() if log.exists() else []


# real tools the script may use; everything else (timekpra, package managers, systemctl, user tools)
# is absent unless a test stubs it, so the host's own installation does not leak into the tests
SYSTEM_TOOLS = ("bash", "sh", "env", "cat", "cp", "mv", "rm", "mkdir", "chmod", "ln", "ls", "touch",
                "sed", "grep", "awk", "head", "tail", "cut", "tr", "sort", "uniq", "wc", "find", "mktemp",
                "dirname", "basename", "readlink", "stat", "tar", "gzip", "date", "sleep", "python3",
                "install", "cmp", "diff", "printf", "true", "false", "tee", "uname", "sha256sum")


def _sysbin(tmp_path):
    d = tmp_path / "sysbin"
    if not d.exists():
        d.mkdir()
        for name in SYSTEM_TOOLS:
            for p in os.environ["PATH"].split(":"):
                src = Path(p) / name
                if src.is_file() and os.access(src, os.X_OK):
                    if name == "python3":  # a wrapper keeps a virtualenv's packages (paho) visible
                        (d / name).write_text(f'#!/bin/sh\nexec "{src}" "$@"\n')
                        (d / name).chmod(0o755)
                    else:
                        (d / name).symlink_to(src)
                    break
    return d


def _env(tmp_path, os_release, extra):
    rel = tmp_path / "os-release"
    rel.write_text(os_release)
    (tmp_path / "root").mkdir(exist_ok=True)
    (tmp_path / "bin").mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TK_", "SUDO_"))}
    env.update(TK_ROOT=str(tmp_path / "root"), TK_OS_RELEASE=str(rel),
               PATH=f"{tmp_path / 'bin'}:{_sysbin(tmp_path)}", NO_COLOR="1")
    env.update(extra or {})
    return env


def run(tmp_path, *args, os_release="ID=debian\n", env=None, stdin="", root=True):
    e = _env(tmp_path, os_release, env)
    if not root:
        e.pop("TK_ROOT")
    return subprocess.run(["bash", str(SCRIPT), *args], env=e, input=stdin, capture_output=True, text=True)


def call(tmp_path, code, os_release="ID=debian\n", env=None, stdin=""):
    """Source the script (main does not run) and run `code` in the same shell."""
    e = _env(tmp_path, os_release, env)
    return subprocess.run(["bash", "-c", f'source "{SCRIPT}"\n{code}'], env=e, input=stdin,
                          capture_output=True, text=True)


# --- Task 1: skeleton ---------------------------------------------------------------------------

def test_help_lists_options(tmp_path):
    p = run(tmp_path, "--help")
    assert p.returncode == 0
    for opt in ("--kid", "--create-kid", "--allow-admin-kid", "--minecraft", "--no-minecraft", "--games",
                "--no-games", "--broker",
                "--port", "--user", "--yes", "--ref", "--no-test", "TK_MQTT_PASSWORD", "TK_KID_PASSWORD"):
        assert opt in p.stdout, opt


def test_yes_without_kid_fails(tmp_path):
    p = run(tmp_path, "--yes")
    assert p.returncode != 0 and "--kid" in p.stderr


def test_password_options_do_not_exist(tmp_path):
    p = run(tmp_path, "--password", "secret")
    assert p.returncode != 0 and "unknown option" in p.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="needs a non-root user")
def test_refuses_without_root(tmp_path):
    p = run(tmp_path, "--yes", "--kid", "kid-a", root=False)
    assert p.returncode != 0 and "root" in p.stderr


@pytest.mark.parametrize("distro", sorted(OS_RELEASE))
def test_family(tmp_path, distro):
    assert call(tmp_path, "family", os_release=OS_RELEASE[distro]).stdout.strip() == FAMILY[distro]


def test_source_is_checkout(tmp_path):
    p = call(tmp_path, "resolve_source; echo \"$SRC\"")
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip().splitlines()[-1] == str(REPO)


def test_parse_args_collects_kids(tmp_path):
    p = call(tmp_path, 'parse_args --kid kid-a --kid kid_b --broker ha.lan --port 1884 --user u --yes '
                       '--minecraft --create-kid --allow-admin-kid --no-test --ref v1\n'
                       'echo "${KIDS[*]}|$BROKER|$PORT|$MQTT_USER|$YES|$CREATE_KID|$ALLOW_ADMIN|$NO_TEST|$REF"')
    assert p.stdout.strip().splitlines()[-1] == "kid-a kid_b|ha.lan|1884|u|1|1|1|1|v1"


# --- Task 2: Timekpr-nExT -------------------------------------------------------------------------

def make_timekpra(tmp_path):
    """The package manager 'installs' timekpra: a stub that answers --userlist."""
    return f'cat > "{tmp_path}/bin/timekpra" <<\'X\'\n#!/bin/bash\necho "timekpra $*" >> "{tmp_path}/calls.log"\n' \
           f'[[ "$1" == --help ]] && echo "  --getuserinfort"\necho "0 users in total:"\nX\nchmod +x "{tmp_path}/bin/timekpra"'


def install_timekpr(tmp_path, os_release, env=None, yes=True):
    stub(tmp_path, "systemctl")
    return call(tmp_path, f"YES={1 if yes else 0}; FAMILY=$(family); install_timekpr; echo \"rc=$ESSENTIAL_FAILED\"",
                os_release=os_release, env=env)


def test_timekpr_present_is_skipped(tmp_path):
    stub(tmp_path, "timekpra", 'echo "  --getuserinfort"')
    p = install_timekpr(tmp_path, "ID=debian\n")
    assert "[SKIP]" in p.stdout and "rc=0" in p.stdout
    assert not [c for c in calls(tmp_path) if c.startswith("apt-get")]
    assert "systemctl enable --now timekpr" in calls(tmp_path)


def test_timekpr_debian(tmp_path):
    stub(tmp_path, "apt-get", make_timekpra(tmp_path))
    p = install_timekpr(tmp_path, OS_RELEASE["ubuntu"])
    assert "rc=0" in p.stdout, p.stdout + p.stderr
    log = calls(tmp_path)
    assert log[:2] == ["apt-get update", "apt-get install -y timekpr-next"]
    assert "systemctl enable --now timekpr" in log


BROKEN_TIMEKPRA = 'cat > "{t}/bin/timekpra" <<\'X\'\n#!/bin/bash\necho "timekpra $*" >> "{t}/calls.log"\nX\nchmod +x "{t}/bin/timekpra"'


def test_timekpr_broken_package_on_ubuntu_uses_the_ppa(tmp_path):
    """Ubuntu 26.04's archive timekpr-next does not work: the author's PPA is added."""
    stub(tmp_path, "apt-get", f'[[ "$*" == "install -y timekpr-next" ]] && {{ [[ -f "{tmp_path}/ppa" ]] && {{ {make_timekpra(tmp_path)}; }} || {{ {BROKEN_TIMEKPRA.format(t=tmp_path)}; }}; }}; true')
    stub(tmp_path, "add-apt-repository", f'touch "{tmp_path}/ppa"')
    p = install_timekpr(tmp_path, OS_RELEASE["ubuntu"])
    assert "rc=0" in p.stdout, p.stdout + p.stderr
    log = calls(tmp_path)
    assert "add-apt-repository -y ppa:mjasnik/ppa" in log
    assert log.count("apt-get install -y timekpr-next") == 2


def test_timekpr_broken_package_on_debian_fails(tmp_path):
    """No PPA on plain Debian: a broken timekpr is reported, not called OK."""
    stub(tmp_path, "apt-get", f'[[ "$*" == "install -y timekpr-next" ]] && {{ {BROKEN_TIMEKPRA.format(t=tmp_path)}; }}; true')
    p = install_timekpr(tmp_path, "ID=debian\n")
    assert "rc=1" in p.stdout, p.stdout + p.stderr
    assert "does not work" in p.stdout
    assert not [c for c in calls(tmp_path) if c.startswith("add-apt-repository")]


def test_timekpr_service_that_dies_fails(tmp_path):
    stub(tmp_path, "timekpra", 'echo "  --getuserinfort"')
    stub(tmp_path, "systemctl", '[[ "$1" == is-active ]] && exit 3; true')
    p = call(tmp_path, 'YES=1; FAMILY=debian; install_timekpr; echo "rc=$ESSENTIAL_FAILED"')
    assert "rc=1" in p.stdout and "stopped right after the start" in p.stdout, p.stdout + p.stderr


def test_timekpr_fedora_enables_the_copr(tmp_path):
    stub(tmp_path, "dnf", f'[[ "$*" == "install -y timekpr-next" ]] && {{ {make_timekpra(tmp_path)}; }}; true')
    p = install_timekpr(tmp_path, OS_RELEASE["fedora"])
    assert "rc=0" in p.stdout, p.stdout + p.stderr
    log = calls(tmp_path)
    assert log[:3] == ["dnf install -y dnf-plugins-core", "dnf copr enable -y johanh/timekpr-next",
                       "dnf install -y timekpr-next"]
    assert "johanh/timekpr-next" in p.stdout  # says it is a third-party COPR


ARCH_RUNUSER = r'''
if [[ "$*" == *printsrcinfo* ]]; then printf 'pkgbase = timekpr-next\n\tmakedepends = python-setuptools\n\tdepends = python-dbus>=1.2\n\tdepends = gtk3\n'; fi
if [[ "$*" == *"makepkg --noconfirm"* ]]; then d=$(sed -n "s/.*cd '\([^']*\)'.*/\1/p" <<< "$*"); mkdir -p "$d"; touch "$d/timekpr-next-1-1-any.pkg.tar.zst"; fi
true
'''


def test_timekpr_arch_built_as_the_sudo_user(tmp_path):
    stub(tmp_path, "pacman", f'[[ "$1" == -U ]] && {{ {make_timekpra(tmp_path)}; }}; [[ "$1" == -Q ]] && exit 1; true')
    stub(tmp_path, "runuser", ARCH_RUNUSER)
    stub(tmp_path, "chown")
    stub(tmp_path, "id", 'echo 1000')
    p = install_timekpr(tmp_path, OS_RELEASE["manjaro"], env={"SUDO_USER": "parent"})
    assert "rc=0" in p.stdout, p.stdout + p.stderr
    log = calls(tmp_path)
    assert "pacman -S --needed --noconfirm base-devel git" in log
    assert any(c.startswith("runuser -u parent -- git clone --depth 1 https://aur.archlinux.org/timekpr-next.git")
               for c in log)
    assert "pacman -S --needed --noconfirm python-setuptools python-dbus gtk3" in log
    assert any(c.startswith("runuser -u parent -- bash -c cd '") and c.endswith("makepkg --noconfirm") for c in log)
    assert any(c.startswith("pacman -U --noconfirm ") and c.endswith(".pkg.tar.zst") for c in log)
    assert not any(c.startswith(("makepkg", "git ")) for c in log)  # never as root


def test_timekpr_arch_without_sudo_user_fails(tmp_path):
    stub(tmp_path, "pacman", '[[ "$1" == -Q ]] && exit 1; true')
    p = install_timekpr(tmp_path, OS_RELEASE["arch"])
    assert "rc=1" in p.stdout and "run with sudo from your normal account" in p.stdout
    assert not any(c.startswith("pacman -S") for c in calls(tmp_path))


AUR_RUNUSER = r'''
if [[ "$*" == *"makepkg --noconfirm"* ]]; then d=$(sed -n "s/.*cd '\([^']*\)'.*/\1/p" <<< "$*"); mkdir -p "$d"; touch "$d/$(basename "$d")-1.5.3-1-x86_64.pkg.tar.zst" "$d/$(basename "$d")-debug-1.5.3-1-x86_64.pkg.tar.zst"; fi
true
'''


def test_aur_install_any_package(tmp_path):
    stub(tmp_path, "pacman")
    stub(tmp_path, "runuser", AUR_RUNUSER)
    stub(tmp_path, "chown")
    stub(tmp_path, "id", 'echo 1000')
    p = call(tmp_path, 'aur_install rustdesk-unattended-wayland; echo "rc=$? ess=$ESSENTIAL_FAILED"',
             os_release=OS_RELEASE["arch"], env={"SUDO_USER": "parent"})
    assert "rc=0 ess=0" in p.stdout, p.stdout + p.stderr
    log = calls(tmp_path)
    assert any(c.startswith("runuser -u parent -- git clone --depth 1 "
                            "https://aur.archlinux.org/rustdesk-unattended-wayland.git") for c in log)
    u = [c for c in log if c.startswith("pacman -U --noconfirm ")]
    assert len(u) == 1 and u[0].endswith("/rustdesk-unattended-wayland-1.5.3-1-x86_64.pkg.tar.zst")


def test_aur_install_failure_not_essential(tmp_path):
    p = call(tmp_path, 'aur_install rustdesk-unattended-wayland; echo "rc=$? ess=$ESSENTIAL_FAILED"',
             os_release=OS_RELEASE["arch"])
    assert "rc=1 ess=0" in p.stdout and "[FAIL]" in p.stdout


def test_timekpr_unknown_distribution_fails(tmp_path):
    p = install_timekpr(tmp_path, OS_RELEASE["opensuse"])
    assert "rc=1" in p.stdout and "launchpad.net/timekpr-next" in p.stdout


# --- Task 3: kids ---------------------------------------------------------------------------------

def users(tmp_path, passwd_lines, admins=()):
    """Stub getent/id for a set of accounts: passwd lines `name:x:uid:gid::/home/name:/bin/bash`."""
    table = "\\n".join(passwd_lines)
    stub(tmp_path, "getent", f'printf "{table}\\n" | if [[ -n "$2" ]]; then grep "^$2:"; else cat; fi')
    admin_case = " ".join(admins) or "__none__"
    stub(tmp_path, "id", f'''
name="${{@: -1}}"
line=$(printf "{table}\\n" | grep "^$name:") || exit 1
case "$1" in
  -u) echo "$line" | cut -d: -f3 ;;
  -nG) for a in {admin_case}; do [[ "$a" == "$name" ]] && {{ echo "$name wheel"; exit 0; }}; done; echo "$name" ;;
esac''')


KID_LINE = "kid-a:x:1001:1001::/home/kid-a:/bin/bash"
PARENT_LINE = "parent:x:1000:1000::/home/parent:/bin/bash"


@pytest.mark.parametrize("name,good", [("kid-a", True), ("kid_b", True), ("_k9", True), ("Kid", False),
                                       ("kid a", False), ("-x", False), ("", False), ("9kid", False)])
def test_valid_kid(tmp_path, name, good):
    assert (call(tmp_path, f'valid_kid "{name}"').returncode == 0) == good


def test_existing_kid_is_taken(tmp_path):
    users(tmp_path, [KID_LINE, PARENT_LINE])
    p = call(tmp_path, 'YES=1; KIDS=(kid-a); choose_kids; echo "kids=${KIDS[*]} rc=$ESSENTIAL_FAILED"')
    assert "kids=kid-a rc=0" in p.stdout, p.stdout + p.stderr


def test_invalid_kid_rejected_before_any_change(tmp_path):
    users(tmp_path, [KID_LINE])
    stub(tmp_path, "useradd")
    p = call(tmp_path, 'YES=1; CREATE_KID=1; KIDS=("Kid A"); choose_kids; echo "kids=${KIDS[*]} rc=$ESSENTIAL_FAILED"')
    assert "kids= rc=1" in p.stdout and "not a valid" in p.stdout
    assert not [c for c in calls(tmp_path) if c.startswith("useradd")]


def test_admin_refused_with_yes(tmp_path):
    users(tmp_path, [KID_LINE, PARENT_LINE], admins=["parent"])
    p = call(tmp_path, 'YES=1; KIDS=(parent kid-a); choose_kids; echo "kids=${KIDS[*]}"')
    assert "kids=kid-a" in p.stdout and "administrator" in p.stdout and "--allow-admin-kid" in p.stdout


def test_admin_allowed_with_flag(tmp_path):
    users(tmp_path, [PARENT_LINE], admins=["parent"])
    p = call(tmp_path, 'YES=1; ALLOW_ADMIN=1; KIDS=(parent); choose_kids; echo "kids=${KIDS[*]}"')
    assert "kids=parent" in p.stdout


def test_admin_asked_interactively(tmp_path):
    users(tmp_path, [PARENT_LINE], admins=["parent"])
    p = call(tmp_path, 'KIDS=(parent); choose_kids; echo "kids=${KIDS[*]}"', stdin="\n")
    assert "kids=" in p.stdout and "kids=parent" not in p.stdout  # default is no


def test_missing_kid_created_with_create_kid(tmp_path):
    users(tmp_path, [PARENT_LINE])
    stub(tmp_path, "useradd")
    stub(tmp_path, "chpasswd", f'cat >> "{tmp_path}/chpasswd.in"')
    p = call(tmp_path, 'YES=1; CREATE_KID=1; KIDS=(kid-a); choose_kids; echo "kids=${KIDS[*]}"',
             env={"TK_KID_PASSWORD": "s3cret"})
    assert "kids=kid-a" in p.stdout, p.stdout + p.stderr
    assert "useradd -m -s /bin/bash kid-a" in calls(tmp_path)
    assert (tmp_path / "chpasswd.in").read_text() == "kid-a:s3cret\n"
    assert "s3cret" not in "\n".join(calls(tmp_path)) + p.stdout + p.stderr


def test_missing_kid_without_create_kid_fails_in_yes_mode(tmp_path):
    users(tmp_path, [PARENT_LINE])
    stub(tmp_path, "useradd")
    p = call(tmp_path, 'YES=1; KIDS=(kid-a); choose_kids; echo "kids=${KIDS[*]} rc=$ESSENTIAL_FAILED"')
    assert "kids= rc=1" in p.stdout and "--create-kid" in p.stdout
    assert not [c for c in calls(tmp_path) if c.startswith("useradd")]


def test_interactive_lists_candidates_and_reads_names(tmp_path):
    users(tmp_path, [PARENT_LINE, KID_LINE, "daemon:x:2:2::/:/usr/sbin/nologin",
                     "nobody:x:65534:65534::/:/usr/sbin/nologin"], admins=["parent"])
    stub(tmp_path, "timekpra", 'echo "1 users in total:"; echo parent')
    p = call(tmp_path, 'choose_kids; echo "kids=${KIDS[*]}"', stdin="kid-a\n")
    assert "kids=kid-a" in p.stdout, p.stdout + p.stderr
    listing = p.stdout.split("kids=")[0]
    assert "parent" in listing and "[admin]" in listing and "[timekpr]" in listing and "kid-a" in listing
    assert "daemon" not in listing and "nobody" not in listing


# --- Task 4: timekpr settings, global PlayTime, Minecraft -------------------------------------------

OPEN_LIMITS = [
    "timekpra --settimelimitweek kid-a 604800",
    "timekpra --settimelimitmonth kid-a 2678400",
    "timekpra --setalloweddays kid-a 1;2;3;4;5;6;7",
    "timekpra --settimelimits kid-a 86400;86400;86400;86400;86400;86400;86400",
    "timekpra --setplaytimeenabled kid-a true",
    "timekpra --setplaytimealloweddays kid-a 1;2;3;4;5;6;7",
    "timekpra --setplaytimelimits kid-a 86400;86400;86400;86400;86400;86400;86400",
]
TK_CONF = """[DOCUMENTATION]
#### doc

[GENERAL]
TIMEKPR_LOGLEVEL = 2

[PLAYTIME]
# whether PlayTime is enabled globally
TIMEKPR_PLAYTIME_ENABLED = False
TIMEKPR_PLAYTIME_ENHANCED_ACTIVITY_MONITOR_ENABLED = False
"""


def tk_conf(tmp_path, text=TK_CONF):
    f = tmp_path / "root/etc/timekpr/timekpr.conf"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)
    return f


def test_open_limits_exact_calls_in_english(tmp_path):
    stub(tmp_path, "timekpra", f'echo "LANG=$LANGUAGE" >> "{tmp_path}/lang.log"')
    p = call(tmp_path, "open_limits kid-a")
    assert p.returncode == 0, p.stderr
    assert calls(tmp_path) == OPEN_LIMITS
    assert set((tmp_path / "lang.log").read_text().split()) == {"LANG=C"}


def test_global_playtime_set_and_backup(tmp_path):
    f = tk_conf(tmp_path)
    stub(tmp_path, "systemctl")
    p = call(tmp_path, "enable_playtime_globally")
    assert p.returncode == 0, p.stderr
    assert f.read_text() == TK_CONF.replace("TIMEKPR_PLAYTIME_ENABLED = False", "TIMEKPR_PLAYTIME_ENABLED = True")
    assert (f.parent / "timekpr.conf.bak").read_text() == TK_CONF
    assert "systemctl restart timekpr" in calls(tmp_path)


def test_global_playtime_added_when_missing(tmp_path):
    f = tk_conf(tmp_path, TK_CONF.replace("TIMEKPR_PLAYTIME_ENABLED = False\n", ""))
    stub(tmp_path, "systemctl")
    call(tmp_path, "enable_playtime_globally")
    lines = f.read_text().splitlines()
    assert lines[lines.index("[PLAYTIME]") + 1] == "TIMEKPR_PLAYTIME_ENABLED = True"


def test_global_playtime_section_added_when_missing(tmp_path):
    f = tk_conf(tmp_path, "[GENERAL]\nTIMEKPR_LOGLEVEL = 2\n")
    stub(tmp_path, "systemctl")
    call(tmp_path, "enable_playtime_globally")
    assert f.read_text().endswith("[PLAYTIME]\nTIMEKPR_PLAYTIME_ENABLED = True\n")


def test_global_playtime_true_is_skipped(tmp_path):
    on = TK_CONF.replace("= False\nTIMEKPR_PLAYTIME_ENHANCED", "= True\nTIMEKPR_PLAYTIME_ENHANCED")
    f = tk_conf(tmp_path, on)
    stub(tmp_path, "systemctl")
    p = call(tmp_path, "enable_playtime_globally")
    assert "[SKIP]" in p.stdout and f.read_text() == on
    assert not (f.parent / "timekpr.conf.bak").exists() and calls(tmp_path) == []


def test_global_playtime_keeps_the_first_backup(tmp_path):
    f = tk_conf(tmp_path)
    (f.parent / "timekpr.conf.bak").write_text("ORIGINAL")
    stub(tmp_path, "systemctl")
    call(tmp_path, "enable_playtime_globally")
    assert (f.parent / "timekpr.conf.bak").read_text() == "ORIGINAL"


def test_final_notification_every_10_min(tmp_path):
    f = tk_conf(tmp_path, TK_CONF.replace("TIMEKPR_LOGLEVEL = 2\n",
                                          "TIMEKPR_LOGLEVEL = 2\nTIMEKPR_FINAL_NOTIFICATION_TIME = 60\n"))
    stub(tmp_path, "systemctl")
    p = call(tmp_path, "quiet_final_notification")
    assert p.returncode == 0, p.stderr
    assert "TIMEKPR_FINAL_NOTIFICATION_TIME = 600\n" in f.read_text()
    assert "TIMEKPR_FINAL_NOTIFICATION_TIME = 60\n" not in f.read_text()
    assert "systemctl restart timekpr" in calls(tmp_path) and "[ OK ]" in p.stdout


def test_final_notification_added_to_general_when_missing(tmp_path):
    f = tk_conf(tmp_path)
    stub(tmp_path, "systemctl")
    call(tmp_path, "quiet_final_notification")
    lines = f.read_text().splitlines()
    assert lines[lines.index("[GENERAL]") + 1] == "TIMEKPR_FINAL_NOTIFICATION_TIME = 600"


def test_final_notification_already_set_is_skipped(tmp_path):
    text = TK_CONF.replace("TIMEKPR_LOGLEVEL = 2\n", "TIMEKPR_LOGLEVEL = 2\nTIMEKPR_FINAL_NOTIFICATION_TIME = 600\n")
    f = tk_conf(tmp_path, text)
    stub(tmp_path, "systemctl")
    p = call(tmp_path, "quiet_final_notification")
    assert "[SKIP]" in p.stdout and f.read_text() == text and calls(tmp_path) == []


def test_old_game_options_are_ignored(tmp_path):
    p = call(tmp_path, 'parse_args --minecraft --games steam,wine --no-games --no-minecraft --kid kid-a; '
                       'echo "${KIDS[*]}"')
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip().splitlines()[-1] == "kid-a"
    assert p.stdout.count("is ignored") == 4 and "Home Assistant" in p.stdout


# --- Task 5: agent install and configuration ----------------------------------------------------------

EXAMPLE_CONF = (REPO / "tk-agent/packaging/tk-agent.conf.example").read_text()


def conf_file(tmp_path, text=None):
    f = tmp_path / "root/etc/tk-agent.conf"
    if text is not None:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    return f


def read_ini(f):
    import configparser
    cp = configparser.ConfigParser()
    cp.read_string(f.read_text())
    return cp


def test_write_config_into_the_installed_example(tmp_path):
    f = conf_file(tmp_path, EXAMPLE_CONF)
    p = call(tmp_path, "YES=1; ask_connection; write_config")
    assert p.returncode == 0, p.stderr
    b = read_ini(f)["broker"]
    assert (b["host"], b["port"], b["username"], b["password"]) == ("homeassistant.local", "1883", "tk-agent", "tkagent")
    assert "# Poll/report interval" in f.read_text()  # comments kept
    assert oct(f.stat().st_mode & 0o777) == "0o600"


def test_write_config_new_file(tmp_path):
    f = conf_file(tmp_path)
    call(tmp_path, "YES=1; BROKER=ha.lan; PORT=1884; MQTT_USER=pcs; ask_connection; write_config")
    b = read_ini(f)["broker"]
    assert (b["host"], b["port"], b["username"]) == ("ha.lan", "1884", "pcs")
    assert oct(f.stat().st_mode & 0o777) == "0o600"


def test_existing_config_gives_defaults_and_keeps_password(tmp_path):
    f = conf_file(tmp_path, "[broker]\nhost = mqtt.lan\nport = 1885\nusername = pc\npassword = old-secret\n\n"
                            "[agent]\ninterval_s = 30\n\n[remote]\nhost = pc1.lan\n")
    p = call(tmp_path, "YES=1; ask_connection; write_config")
    cp = read_ini(f)
    assert dict(cp["broker"]) == {"host": "mqtt.lan", "port": "1885", "username": "pc", "password": "old-secret"}
    assert cp["agent"]["interval_s"] == "30" and cp["remote"]["host"] == "pc1.lan"
    assert "old-secret" not in p.stdout + p.stderr


def test_password_from_env_not_echoed(tmp_path):
    f = conf_file(tmp_path, EXAMPLE_CONF)
    p = call(tmp_path, "YES=1; ask_connection; write_config", env={"TK_MQTT_PASSWORD": "n3w-pw"})
    assert read_ini(f)["broker"]["password"] == "n3w-pw"
    assert "n3w-pw" not in p.stdout + p.stderr + "\n".join(calls(tmp_path))


def test_interactive_answers(tmp_path):
    f = conf_file(tmp_path, EXAMPLE_CONF)
    p = call(tmp_path, "ask_connection; write_config", stdin="ha.lan\n\nkids-pcs\nsecret2\n")
    b = read_ini(f)["broker"]
    assert (b["host"], b["port"], b["username"], b["password"]) == ("ha.lan", "1883", "kids-pcs", "secret2")
    assert "secret2" not in p.stdout + p.stderr


def test_install_agent_runs_install_sh(tmp_path):
    stub(tmp_path, "apt-get")
    p = call(tmp_path, f'SRC="{REPO}"; FAMILY=debian; install_agent; echo "rc=$ESSENTIAL_FAILED"')
    assert "rc=0" in p.stdout, p.stdout + p.stderr
    assert (tmp_path / "root/usr/local/lib/tk-agent/tk_agent/main.py").is_file()


def test_install_agent_skips_pacman_package(tmp_path):
    stub(tmp_path, "pacman", '[[ "$1" == -Q ]] && exit 0; true')
    p = call(tmp_path, f'SRC="{REPO}"; FAMILY=arch; install_agent; echo "rc=$ESSENTIAL_FAILED"',
             os_release="ID=arch\n")
    assert "[SKIP]" in p.stdout and "makepkg -si" in p.stdout and "rc=0" in p.stdout
    assert not (tmp_path / "root/usr/local/lib/tk-agent").exists()


# --- Task 6: connection test, summary --------------------------------------------------------------

def has_paho():
    return subprocess.run(["python3", "-c", "import paho.mqtt.client"], capture_output=True).returncode == 0


needs_paho = pytest.mark.skipif(not has_paho(), reason="paho-mqtt not installed")


@needs_paho
def test_mqtt_login_refused(tmp_path):
    p = call(tmp_path, 'BROKER=127.0.0.1; PORT=1; MQTT_USER=u; MQTT_PASSWORD=p; mqtt_login; echo "mqtt=$MQTT_OK"')
    # some sandboxes turn a refused local connection into a timeout; both must fail with a reason
    assert ("connection refused" in p.stdout or "does not answer" in p.stdout) and "mqtt=0" in p.stdout, \
        p.stdout + p.stderr


@needs_paho
def test_mqtt_login_host_not_found(tmp_path):
    p = call(tmp_path, 'BROKER=no-such-host.invalid; PORT=1883; MQTT_USER=u; MQTT_PASSWORD=p; mqtt_login; echo "mqtt=$MQTT_OK"')
    assert "not found" in p.stdout and "mqtt=0" in p.stdout, p.stdout + p.stderr


def test_start_agent(tmp_path):
    stub(tmp_path, "systemctl", '[[ "$1" == is-active ]] && exit 1; true')
    p = call(tmp_path, 'start_agent; echo "rc=$ESSENTIAL_FAILED"')
    assert "rc=0" in p.stdout and "systemctl enable --now tk-agent" in calls(tmp_path)


def test_start_agent_restarts_a_running_agent(tmp_path):
    stub(tmp_path, "systemctl")
    call(tmp_path, "start_agent")
    assert "systemctl restart tk-agent" in calls(tmp_path)


def test_checklist_names_kids_and_options(tmp_path):
    p = call(tmp_path, "KIDS=(kid-a kid_b); MQTT_USER=tk-agent; summary")
    out = p.stdout
    for s in ("On dashboard", "Screen time kid-a · Parents", "kid-a", "kid_b", "Experimental", "Family Link", "Telegram",
              "https://github.com/betterbitsbites/ha-timekprnext#readme", "Screen time kid-a", "tk-agent"):
        assert s in out, s


def test_checklist_marks_done(tmp_path):
    out = call(tmp_path, "KIDS=(kid-a); MQTT_USER=tk-agent; MQTT_OK=1; BUDGET_OK=1; summary").stdout
    done = [l for l in out.splitlines() if "[x]" in l]
    assert any("Mosquitto" in l for l in done) and any("tk-budget" in l for l in done)
    out = call(tmp_path, "KIDS=(kid-a); MQTT_USER=tk-agent; summary").stdout
    assert not [l for l in out.splitlines() if "[x]" in l]


def test_full_run_with_stubs(tmp_path):
    users(tmp_path, [PARENT_LINE], admins=["parent"])
    tk = (f'cat > "{tmp_path}/bin/timekpra" <<\'X\'\n#!/bin/bash\necho "timekpra $*" >> "{tmp_path}/calls.log"\n'
          'case "$1" in --userlist) echo "1 users in total:"; echo parent; '
          f'grep -q "^useradd .*kid-a" "{tmp_path}/calls.log" && echo kid-a ;; '
          '--getuserinfo) echo "PLAYTIME_ACTIVITIES: " ;; --help) echo "  --getuserinfort" ;; esac\nX\n'
          f'chmod +x "{tmp_path}/bin/timekpra"')
    stub(tmp_path, "apt-get", f'[[ "$*" == "install -y timekpr-next" ]] && {{ {tk}; }}; true')
    stub(tmp_path, "systemctl", '[[ "$1" == is-active && "$*" != *" timekpr" ]] && exit 1; true')
    stub(tmp_path, "useradd")
    stub(tmp_path, "chpasswd", "cat > /dev/null")
    tk_conf(tmp_path)
    p = run(tmp_path, "--yes", "--kid", "kid-a", "--create-kid", "--minecraft", "--no-test",
            env={"TK_KID_PASSWORD": "kidpw", "TK_MQTT_PASSWORD": "mqttpw"})
    assert p.returncode == 0, p.stdout + p.stderr
    log = calls(tmp_path)

    def at(entry):
        return next(i for i, c in enumerate(log) if c.startswith(entry))

    assert at("apt-get install -y timekpr-next") < at("systemctl enable --now timekpr") \
        < at("useradd -m -s /bin/bash kid-a") < at("timekpra --settimelimitweek kid-a 604800") \
        < at("systemctl restart timekpr") \
        < at("apt-get install -y python3") < at("systemctl enable --now tk-agent")
    assert read_ini(conf_file(tmp_path))["broker"]["password"] == "mqttpw"
    assert not any(c.startswith("timekpra --setplaytimeactivities") for c in log)  # set from HA now
    assert "TIMEKPR_PLAYTIME_ENABLED = True" in (tmp_path / "root/etc/timekpr/timekpr.conf").read_text()
    assert (tmp_path / "root/usr/local/lib/tk-agent/tk_agent/main.py").is_file()
    assert "Summary" in p.stdout and "On dashboard" in p.stdout
    assert "kidpw" not in p.stdout + p.stderr and "mqttpw" not in p.stdout + p.stderr


# --- final review fixes -----------------------------------------------------------------------------

def test_percent_in_password_survives_the_agents_configparser_and_a_rerun(tmp_path):
    import configparser
    f = conf_file(tmp_path, EXAMPLE_CONF)
    call(tmp_path, "YES=1; ask_connection; write_config", env={"TK_MQTT_PASSWORD": "ab%cd"})
    cp = configparser.ConfigParser()  # with interpolation, like tk_agent/config.py
    cp.read(f)
    assert cp.get("broker", "password") == "ab%cd"
    call(tmp_path, "YES=1; ask_connection; write_config")  # re-run without a password: keep it
    cp = configparser.ConfigParser()
    cp.read(f)
    assert cp.get("broker", "password") == "ab%cd"


def test_invalid_kid_option_rejected_before_any_install(tmp_path):
    stub(tmp_path, "apt-get")
    p = run(tmp_path, "--yes", "--kid", "Kid A")
    assert p.returncode != 0 and "not a valid" in p.stdout + p.stderr
    assert calls(tmp_path) == []


def known_after_restart(tmp_path):
    stub(tmp_path, "systemctl", f'[[ "$1" == restart ]] && touch "{tmp_path}/restarted"; true')
    stub(tmp_path, "timekpra", f'[[ "$1" == --userlist ]] && {{ echo "1 users in total:"; '
                               f'[[ -e "{tmp_path}/restarted" ]] && echo kid-a; }}; true')


def test_new_kid_made_known_to_timekpr_before_its_limits(tmp_path):
    known_after_restart(tmp_path)
    p = call(tmp_path, 'KIDS=(kid-a); set_up_timekpr; echo "rc=$ESSENTIAL_FAILED"',
             env={"TK_USER_WAIT_S": "2"})
    assert "rc=0" in p.stdout, p.stdout + p.stderr
    log = calls(tmp_path)
    assert log.index("systemctl restart timekpr") < log.index("timekpra --settimelimitweek kid-a 604800")


def test_kid_unknown_to_timekpr_fails(tmp_path):
    stub(tmp_path, "systemctl")
    stub(tmp_path, "timekpra", '[[ "$1" == --userlist ]] && echo "0 users in total:"; true')
    p = call(tmp_path, 'KIDS=(kid-a); set_up_timekpr; echo "rc=$ESSENTIAL_FAILED"',
             env={"TK_USER_WAIT_S": "1"})
    assert "rc=1" in p.stdout and "timekpr does not know kid-a" in p.stdout
    assert not [c for c in calls(tmp_path) if c.startswith("timekpra --settimelimitweek")]


# --- remote access ------------------------------------------------------------------------------------

def sessions(tmp_path, x11=True, plasma=False):
    root = tmp_path / "root/usr/share"
    if x11:
        (root / "xsessions").mkdir(parents=True, exist_ok=True)
        (root / "xsessions/openbox.desktop").write_text("[Desktop Entry]\n")
    if plasma:
        (root / "wayland-sessions").mkdir(parents=True, exist_ok=True)
        (root / "wayland-sessions/plasma.desktop").write_text("[Desktop Entry]\n")


def remote(tmp_path, code="REMOTE=yes; RUSTDESK=no; set_up_remote", **kw):
    stub(tmp_path, "apt-get")
    stub(tmp_path, "systemctl")
    return call(tmp_path, f'FAMILY=debian; {code}; echo "rc=$ESSENTIAL_FAILED remote=$REMOTE_DONE"', **kw)


def test_remote_options(tmp_path):
    p = call(tmp_path, 'parse_args --remote; echo "r=$REMOTE"; REMOTE=ask; parse_args --no-remote; echo "r=$REMOTE"')
    assert "r=yes" in p.stdout and "r=no" in p.stdout


def test_remote_off_with_yes(tmp_path):
    sessions(tmp_path)
    p = remote(tmp_path, "YES=1; set_up_remote")
    assert calls(tmp_path) == [] and "remote=0" in p.stdout


def test_remote_asked_default_no(tmp_path):
    sessions(tmp_path)
    remote(tmp_path, "set_up_remote", stdin="\n")
    assert calls(tmp_path) == []


def test_remote_x11_vnc_service(tmp_path):
    sessions(tmp_path)
    p = remote(tmp_path, env={"TK_VNC_PASSWORD": "vncpw123"})
    assert "rc=0 remote=1" in p.stdout, p.stdout + p.stderr
    log = calls(tmp_path)
    assert "apt-get install -y x11vnc" in log
    assert log.index("systemctl daemon-reload") < log.index("systemctl enable --now tk-x11vnc@0")
    pw = tmp_path / "root/etc/tk-x11vnc.passwd"
    assert pw.read_text() == "vncpw123\n" and oct(pw.stat().st_mode & 0o777) == "0o600"
    unit = (tmp_path / "root/etc/systemd/system/tk-x11vnc@.service").read_text()
    for s in ("-display :%i", "-auth guess", "-rfbport 590%i", "-passwdfile /etc/tk-x11vnc.passwd", "-forever",
              "Restart=always", "WantedBy=graphical.target"):
        assert s in unit, s
    assert "vncpw123" not in p.stdout + p.stderr + "\n".join(log)


def test_remote_x11_yes_without_password_fails_softly(tmp_path):
    sessions(tmp_path)
    p = remote(tmp_path, "YES=1; REMOTE=yes; set_up_remote")
    assert "[FAIL]" in p.stdout and "TK_VNC_PASSWORD" in p.stdout and "rc=0 remote=0" in p.stdout
    assert not [c for c in calls(tmp_path) if "x11vnc" in c]


def test_remote_x11_keeps_existing_password(tmp_path):
    sessions(tmp_path)
    pw = tmp_path / "root/etc/tk-x11vnc.passwd"
    pw.parent.mkdir(parents=True, exist_ok=True)
    pw.write_text("old\n")
    p = remote(tmp_path, stdin="\n")
    assert pw.read_text() == "old\n" and "remote=1" in p.stdout


def test_remote_x11_long_password_warned(tmp_path):
    sessions(tmp_path)
    p = remote(tmp_path, env={"TK_VNC_PASSWORD": "longer-than-eight"})
    assert "8 characters" in p.stdout


def test_remote_opens_firewalld(tmp_path):
    sessions(tmp_path)
    stub(tmp_path, "firewall-cmd")
    remote(tmp_path, env={"TK_VNC_PASSWORD": "vncpw123"})
    log = calls(tmp_path)
    assert "firewall-cmd --permanent --add-port=5900-5909/tcp" in log and "firewall-cmd --reload" in log


def test_remote_opens_ufw(tmp_path):
    sessions(tmp_path)
    stub(tmp_path, "ufw", '[[ "$1" == status ]] && echo "Status: active"; true')
    remote(tmp_path, env={"TK_VNC_PASSWORD": "vncpw123"})
    assert "ufw allow 5900:5909/tcp" in calls(tmp_path)


def test_remote_plasma_installs_krdp(tmp_path):
    sessions(tmp_path, x11=False, plasma=True)
    p = remote(tmp_path)
    assert "apt-get install -y krdp" in calls(tmp_path) and "remote=1" in p.stdout
    assert not [c for c in calls(tmp_path) if "x11vnc" in c]
    out = call(tmp_path, "KIDS=(kid-a); REMOTE_DONE=1; REMOTE_KRDP=1; summary").stdout
    assert "Remote Desktop" in out and "kid-a" in out


def test_checklist_remote(tmp_path):
    out = call(tmp_path, "KIDS=(kid-a); REMOTE_DONE=1; summary").stdout
    assert "remote_connect" in out and "Remmina" in out
    out = call(tmp_path, "KIDS=(kid-a); summary").stdout
    assert "remote_connect" not in out


# --- RustDesk ------------------------------------------------------------------------------------------

RD_FILES = {"debian": "rustdesk-1.5.5-x86_64.deb", "fedora": "rustdesk-1.5.5-0.x86_64.rpm",
            "arch": "rustdesk-1.5.5-0-x86_64.pkg.tar.zst"}
PKG_BYTES = "pkg-bytes"
PKG_SHA = hashlib.sha256(PKG_BYTES.encode()).hexdigest()


def rd(tmp_path, code="REMOTE=yes; RUSTDESK=yes; set_up_remote", family="debian", direct="Y", sha=PKG_SHA,
       unit=True, password_says="Done!", version="1.5.5", stubs=None, **kw):
    for name in ("apt-get", "dnf", "pacman", "systemctl", "modprobe", "sleep"):
        stub(tmp_path, name)
    for name, body in (stubs or {}).items():
        stub(tmp_path, name, body)
    stub(tmp_path, "curl", f'printf {PKG_BYTES} > "${{@: -1}}"')
    stub(tmp_path, "rustdesk", f'[[ $# -eq 2 && "$1" == --option ]] && echo {direct}; '
                               f'[[ "$1" == --password ]] && echo "{password_says}"; '
                               f'[[ "$1" == --get-id ]] && echo 123456789; '
                               f'[[ "$1" == --version ]] && echo {version}; true')
    if unit:
        (tmp_path / "root/etc/systemd/system").mkdir(parents=True, exist_ok=True)
        (tmp_path / "root/etc/systemd/system/rustdesk.service").write_text("[Service]\n")
    return call(tmp_path, f'FAMILY={family}; RUSTDESK_SHA256_{family}={sha}; {code}; '
                          'echo "rc=$ESSENTIAL_FAILED remote=$REMOTE_DONE rd=$RUSTDESK_DONE"', **kw)


def test_rustdesk_option(tmp_path):
    p = call(tmp_path, 'parse_args --rustdesk; echo "r=$REMOTE d=$RUSTDESK"')
    assert "r=yes d=yes" in p.stdout
    out = run(tmp_path, "--help").stdout
    assert "--rustdesk" in out and "TK_RUSTDESK_PASSWORD" in out


def test_rustdesk_release_pinned(tmp_path):
    p = call(tmp_path, 'for f in debian fedora arch; do FAMILY=$f; rustdesk_url; done')
    base = "https://github.com/rustdesk/rustdesk/releases/download/1.5.5/"
    assert p.stdout.split() == [base + RD_FILES[f] for f in ("debian", "fedora", "arch")]


def test_remote_asks_rustdesk_default_yes(tmp_path):
    sessions(tmp_path)
    rd(tmp_path, "REMOTE=yes; set_up_remote", stdin="\n")
    log = calls(tmp_path)
    assert "rustdesk --option direct-server Y" in log
    assert not [c for c in log if "x11vnc" in c]


@pytest.mark.parametrize("family,install", [
    ("debian", "apt-get install -y ./rustdesk-1.5.5-x86_64.deb"),
    ("fedora", "dnf install -y ./rustdesk-1.5.5-0.x86_64.rpm"),
    ("arch", "pacman -U --noconfirm ./rustdesk-1.5.5-0-x86_64.pkg.tar.zst"),
])
def test_rustdesk_installs_the_release_package_and_configures(tmp_path, family, install):
    p = rd(tmp_path, family=family, env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    assert "rc=0 remote=1 rd=1" in p.stdout, p.stdout + p.stderr
    log = calls(tmp_path)
    assert install in log
    assert "modprobe uinput" in log
    assert log.index("systemctl enable rustdesk") < log.index("systemctl restart rustdesk") \
        < log.index("rustdesk --option direct-server Y")  # restart: a replaced binary must not keep running
    assert "rustdesk --option allow-drm-capture Y" in log
    assert "rustdesk --password rdpw1234" in log
    assert (tmp_path / "root/etc/modules-load.d/uinput.conf").read_text() == "uinput\n"
    assert "rdpw1234" not in p.stdout + p.stderr
    assert "[FAIL]" not in p.stdout


def test_rustdesk_install_says_each_step(tmp_path):
    p = rd(tmp_path, family="fedora", env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    out = p.stdout
    assert "downloading https://github.com/rustdesk/rustdesk/releases/download/1.5.5/rustdesk-1.5.5-0.x86_64.rpm" in out
    assert "checksum ok" in out and "installing rustdesk-1.5.5-0.x86_64.rpm with dnf" in out
    assert out.index("downloading") < out.index("checksum ok") < out.index("installing rustdesk-")


@pytest.mark.parametrize("where", ["SELF_DIR", "cwd"])
def test_rustdesk_takes_a_package_next_to_the_script(tmp_path, where):
    here = tmp_path / "here"
    here.mkdir()
    (here / RD_FILES["debian"]).write_text(PKG_BYTES)
    go = f'SELF_DIR="{here}"' if where == "SELF_DIR" else f'cd "{here}"'
    p = rd(tmp_path, code=f"{go}; REMOTE=yes; RUSTDESK=yes; set_up_remote",
           env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    assert "rd=1" in p.stdout, p.stdout + p.stderr
    assert f"using {here / RD_FILES['debian']}" in p.stdout
    log = calls(tmp_path)
    assert not [c for c in log if c.startswith("curl")]
    assert f"apt-get install -y ./{RD_FILES['debian']}" in log


def test_rustdesk_ignores_a_local_package_with_a_wrong_checksum(tmp_path):
    here = tmp_path / "here"
    here.mkdir()
    (here / RD_FILES["debian"]).write_text("broken")
    p = rd(tmp_path, code=f'SELF_DIR="{here}"; REMOTE=yes; RUSTDESK=yes; set_up_remote',
           env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    assert "rd=1" in p.stdout and "wrong checksum" in p.stdout, p.stdout
    assert [c for c in calls(tmp_path) if c.startswith("curl")]


def test_rustdesk_unit_installed_when_the_package_did_not(tmp_path):
    files = tmp_path / "root/usr/share/rustdesk/files"
    files.mkdir(parents=True)
    (files / "rustdesk.service").write_text("[Service]\nExecStop=pkill -f \"rustdesk --\"\n")
    p = rd(tmp_path, unit=False, env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    unit = (tmp_path / "root/etc/systemd/system/rustdesk.service").read_text()
    assert "ExecStop=/usr/bin/pkill" in unit, p.stdout
    log = calls(tmp_path)
    assert log.index("systemctl daemon-reload") < log.index("systemctl restart rustdesk")


def test_rustdesk_bad_checksum_installs_nothing(tmp_path):
    p = rd(tmp_path, sha="0" * 64, env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    assert "[FAIL]" in p.stdout and "rc=0 remote=0 rd=0" in p.stdout
    assert not [c for c in calls(tmp_path) if c.startswith(("apt-get", "systemctl", "rustdesk"))]


def test_rustdesk_unknown_distribution_fails_softly(tmp_path):
    p = rd(tmp_path, family="unknown", env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    assert "[FAIL]" in p.stdout and "rc=0 remote=0" in p.stdout
    assert not [c for c in calls(tmp_path) if c.startswith("curl")]


def test_rustdesk_not_x86_64_fails_softly(tmp_path):
    stub(tmp_path, "uname", "echo aarch64")
    p = rd(tmp_path, env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    assert "[FAIL]" in p.stdout and "x86_64" in p.stdout and "rc=0 remote=0" in p.stdout
    assert not [c for c in calls(tmp_path) if c.startswith(("curl", "apt-get", "systemctl"))]


def test_rustdesk_options_not_confirmed(tmp_path):
    p = rd(tmp_path, direct="N", env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    assert "[FAIL]" in p.stdout and "Enable direct IP access" in p.stdout and "Use DRM screen capture" in p.stdout
    assert "rc=0" in p.stdout


def test_rustdesk_rerun_keeps_package_and_password(tmp_path):
    (tmp_path / "root/usr/share/rustdesk").mkdir(parents=True)
    (tmp_path / "root/usr/share/rustdesk/rustdesk").touch()
    p = rd(tmp_path, stdin="\n")
    assert "rd=1" in p.stdout and "[FAIL]" not in p.stdout, p.stdout
    log = calls(tmp_path)
    assert not [c for c in log if "--password" in c]
    assert not [c for c in log if c.startswith(("curl", "apt-get install"))]
    assert "rustdesk --option allow-drm-capture Y" in log


def installed_rustdesk(tmp_path):
    (tmp_path / "root/usr/share/rustdesk").mkdir(parents=True)
    (tmp_path / "root/usr/share/rustdesk/rustdesk").touch()


@pytest.mark.parametrize("version", ["1.5.2", "1.5.3"])
def test_rustdesk_rerun_updates_a_version_before_unattended_access(tmp_path, version):
    """Before 1.5.4 RustDesk shows no screen without someone at the PC: the pinned release replaces it."""
    installed_rustdesk(tmp_path)
    p = rd(tmp_path, version=version, stdin="\n")
    assert "apt-get install -y ./rustdesk-1.5.5-x86_64.deb" in calls(tmp_path)
    assert f"RustDesk {version} is installed" in p.stdout and "rd=1" in p.stdout


@pytest.mark.parametrize("version", ["1.5.4", "1.6.0", ""])
def test_rustdesk_rerun_keeps_1_5_4_or_later_and_an_unknown_version(tmp_path, version):
    installed_rustdesk(tmp_path)
    rd(tmp_path, version=version, stdin="\n")
    assert not [c for c in calls(tmp_path) if c.startswith(("curl", "apt-get install"))]


# --- RustDesk from the distribution's package sources when they have it (2026-12-16) ---------------

REPO_STUBS = {
    "arch": ("pacman", 'case "$1" in -Si) echo "Version         : 1:{v}-1";; -Qo) exit 1;; esac'),
    "debian": ("apt-cache", 'echo "  rustdesk | {v} | http://<mirror>/repo stable/main amd64 Packages"'),
    "fedora": ("dnf", '[[ "$*" == *repoquery* ]] && echo {v}; true'),
}
REPO_INSTALL = {"arch": "pacman -S --needed --noconfirm rustdesk", "debian": "apt-get install -y rustdesk",
                "fedora": "dnf install -y rustdesk"}


def _rd_with_repo(tmp_path, family, v, code="REMOTE=yes; RUSTDESK=yes; set_up_remote", **kw):
    """rd() with the package source answering version `v` (stubbed after rd's own stubs)."""
    name, body = REPO_STUBS[family]
    for n in ("apt-get", "dnf", "pacman", "systemctl", "modprobe", "sleep"):
        stub(tmp_path, n)
    stub(tmp_path, name, body.format(v=v))
    stub(tmp_path, "curl", f'printf {PKG_BYTES} > "${{@: -1}}"')
    stub(tmp_path, "rustdesk", '[[ $# -eq 2 && "$1" == --option ]] && echo Y; '
                               '[[ "$1" == --password ]] && echo "Done!"; [[ "$1" == --get-id ]] && echo 1; true')
    (tmp_path / "root/etc/systemd/system").mkdir(parents=True, exist_ok=True)
    (tmp_path / "root/etc/systemd/system/rustdesk.service").write_text("[Service]\n")
    return call(tmp_path, f'FAMILY={family}; RUSTDESK_SHA256_{family}={PKG_SHA}; {code}; '
                          'echo "rc=$ESSENTIAL_FAILED remote=$REMOTE_DONE rd=$RUSTDESK_DONE"',
                env={"TK_RUSTDESK_PASSWORD": "rdpw1234"}, **kw)


@pytest.mark.parametrize("family", ["arch", "debian", "fedora"])
def test_rustdesk_from_the_package_sources_when_they_have_it(tmp_path, family):
    p = _rd_with_repo(tmp_path, family, "1.5.4")
    assert "rd=1" in p.stdout, p.stdout + p.stderr
    log = calls(tmp_path)
    assert REPO_INSTALL[family] in log
    assert not [c for c in log if c.startswith("curl")]
    assert "installing RustDesk 1.5.4 from the distribution's package sources" in p.stdout


@pytest.mark.parametrize("family,v", [("arch", "1.4.1"), ("debian", "1.5.3"), ("fedora", "1.5.3")])
def test_rustdesk_too_old_in_the_sources_takes_the_release(tmp_path, family, v):
    p = _rd_with_repo(tmp_path, family, v)
    assert "rd=1" in p.stdout, p.stdout + p.stderr
    log = calls(tmp_path)
    assert [c for c in log if c.startswith("curl")] and REPO_INSTALL[family] not in log


def test_rustdesk_arch_rerun_moves_a_release_install_to_the_sources(tmp_path):
    """The release package's install script copies desktop files and the unit outside pacman; a
    newer package from the sources then fails with "conflicting files"."""
    installed_rustdesk(tmp_path)
    apps = tmp_path / "root/usr/share/applications"
    apps.mkdir(parents=True)
    for f in ("rustdesk.desktop", "rustdesk-link.desktop"):
        (apps / f).write_text("[Desktop Entry]\n")
    lib = tmp_path / "root/usr/lib/systemd/system"
    lib.mkdir(parents=True)
    (lib / "rustdesk.service").write_text("[Service]\n")    # the package from the sources has its unit
    p = _rd_with_repo(tmp_path, "arch", "1.5.6", stdin="\n")
    assert "rd=1" in p.stdout, p.stdout + p.stderr
    assert not (apps / "rustdesk.desktop").exists() and not (apps / "rustdesk-link.desktop").exists()
    assert not (tmp_path / "root/etc/systemd/system/rustdesk.service").exists()
    log = calls(tmp_path)
    assert "pacman -S --needed --noconfirm rustdesk" in log
    assert log.index("pacman -S --needed --noconfirm rustdesk") < log.index("systemctl daemon-reload")
    assert "moving RustDesk to the package from the distribution's sources" in p.stdout


def test_rustdesk_arch_rerun_keeps_files_pacman_owns(tmp_path):
    installed_rustdesk(tmp_path)
    apps = tmp_path / "root/usr/share/applications"
    apps.mkdir(parents=True)
    (apps / "rustdesk.desktop").write_text("[Desktop Entry]\n")
    for n in ("apt-get", "dnf", "systemctl", "modprobe", "sleep"):
        stub(tmp_path, n)
    stub(tmp_path, "pacman", 'case "$1" in -Si) echo "Version : 1.5.6-1";; -Qo) exit 0;; esac')
    stub(tmp_path, "rustdesk", '[[ $# -eq 2 && "$1" == --option ]] && echo Y; true')
    p = call(tmp_path, 'FAMILY=arch; REMOTE=yes; RUSTDESK=yes; set_up_remote', stdin="\n")
    assert (apps / "rustdesk.desktop").exists()
    assert "pacman -S --needed --noconfirm rustdesk" not in calls(tmp_path), p.stdout


@pytest.mark.parametrize("family,owner", [("arch", "pacman"), ("debian", "dpkg"), ("fedora", "rpm")])
def test_rustdesk_rerun_drops_a_stale_unit_copy_over_the_package_unit(tmp_path, family, owner):
    """Installed from the sources already: the old copy in /etc still overrides the package's unit."""
    installed_rustdesk(tmp_path)
    lib = tmp_path / "root/usr/lib/systemd/system"
    lib.mkdir(parents=True)
    (lib / "rustdesk.service").write_text("[Service]\n")
    # nobody owns the copy in /etc; the sources offer nothing newer
    p = rd(tmp_path, family=family, stdin="\n", stubs={owner: "exit 1"})
    assert "rd=1" in p.stdout, p.stdout + p.stderr
    assert not (tmp_path / "root/etc/systemd/system/rustdesk.service").exists()
    assert "removing the old copy /etc/systemd/system/rustdesk.service" in p.stdout
    log = calls(tmp_path)
    assert log.index("systemctl daemon-reload") < log.index("systemctl restart rustdesk")


def test_rustdesk_keeps_a_unit_in_etc_a_package_owns(tmp_path):
    installed_rustdesk(tmp_path)
    lib = tmp_path / "root/usr/lib/systemd/system"
    lib.mkdir(parents=True)
    (lib / "rustdesk.service").write_text("[Service]\n")
    rd(tmp_path, family="debian", stdin="\n",
       stubs={"dpkg": "echo 'rustdesk: /etc/systemd/system/rustdesk.service'"})
    assert (tmp_path / "root/etc/systemd/system/rustdesk.service").exists()


def test_rustdesk_from_the_sources_counts_as_installed(tmp_path):
    """Arch's own package has /usr/bin/rustdesk and /usr/lib/rustdesk/, no /usr/share/rustdesk/rustdesk."""
    (tmp_path / "root/usr/bin").mkdir(parents=True)
    (tmp_path / "root/usr/bin/rustdesk").touch()
    p = rd(tmp_path, family="arch", stdin="\n")
    assert "RustDesk 1.5.5 is installed (kept as it is)" in p.stdout, p.stdout
    assert "[FAIL]" not in p.stdout and "rd=1" in p.stdout
    assert not [c for c in calls(tmp_path) if c.startswith(("curl", "pacman -S", "pacman -U"))]


def test_rustdesk_without_password_stays_open_in_the_checklist(tmp_path):
    p = rd(tmp_path, code="YES=1; REMOTE=yes; RUSTDESK=yes; set_up_remote; KIDS=(kid-a); summary")
    summ = p.stdout.split("Summary")[1]
    assert "[ ] RustDesk password: sudo rustdesk --password '<new-password>'" in summ
    p = rd(tmp_path, code="REMOTE=yes; RUSTDESK=yes; set_up_remote; KIDS=(kid-a); summary",
           env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    assert "[ ] RustDesk password" not in p.stdout


def test_rustdesk_without_known_firewall_names_the_port(tmp_path):
    p = rd(tmp_path, env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    assert "neither firewalld nor ufw is active" in p.stdout and "21118/tcp" in p.stdout


def test_rustdesk_debian_updates_the_package_lists_first(tmp_path):
    rd(tmp_path, env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    log = calls(tmp_path)
    assert log.index("apt-get update -q") < log.index("apt-get install -y ./rustdesk-1.5.5-x86_64.deb")


def test_rustdesk_password_warns_and_shows_the_change_command(tmp_path):
    p = rd(tmp_path, env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    out = p.stdout.split("Summary")[0]
    assert "process list" in out and "sudo rustdesk --password '<new-password>'" in out
    out = call(tmp_path, "KIDS=(kid-a); REMOTE_DONE=1; RUSTDESK_DONE=1; summary").stdout
    assert "sudo rustdesk --password '<new-password>'" in out


def test_rustdesk_password_not_confirmed_fails(tmp_path):
    p = rd(tmp_path, password_says="Installation and administrative privileges required!",
           env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    assert "password set" not in p.stdout
    assert "[FAIL]" in p.stdout and "administrative privileges required" in p.stdout and "rc=0" in p.stdout
    assert "rdpw1234" not in p.stdout + p.stderr


def test_rustdesk_fresh_without_password_fails_softly(tmp_path):
    p = rd(tmp_path, code="YES=1; REMOTE=yes; RUSTDESK=yes; set_up_remote")
    assert "[FAIL]" in p.stdout and "TK_RUSTDESK_PASSWORD" in p.stdout and "rc=0" in p.stdout


def test_rustdesk_opens_firewall(tmp_path):
    stub(tmp_path, "firewall-cmd")
    rd(tmp_path, env={"TK_RUSTDESK_PASSWORD": "rdpw1234"})
    log = calls(tmp_path)
    assert "firewall-cmd --permanent --add-port=21118/tcp" in log and "firewall-cmd --reload" in log


def test_rustdesk_id_shown_in_the_step_and_the_summary(tmp_path):
    (tmp_path / "root/usr/share/rustdesk").mkdir(parents=True)
    (tmp_path / "root/usr/share/rustdesk/rustdesk").touch()  # a re-run shows it too
    p = rd(tmp_path, code="REMOTE=yes; RUSTDESK=yes; set_up_remote; KIDS=(kid-a); summary", stdin="\n")
    step, summ = p.stdout.split("Summary")
    assert "RustDesk ID: 123456789" in step and "RustDesk ID 123456789" in summ


def test_checklist_rustdesk(tmp_path):
    out = call(tmp_path, "KIDS=(kid-a); REMOTE_DONE=1; RUSTDESK_DONE=1; summary").stdout
    assert "remote_connect" in out and "RustDesk" in out and "21118" in out


def test_summary_repeats_failures_and_exit_code(tmp_path):
    p = call(tmp_path, 'KIDS=(kid-a); fail "broken thing" essential; summary; echo "code=$(exit_code)"')
    tail = p.stdout.split("Summary")[-1]
    assert "broken thing" in tail and "code=1" in p.stdout
    p = call(tmp_path, 'KIDS=(kid-a); fail "minor thing"; summary; echo "code=$(exit_code)"')
    assert "code=0" in p.stdout


# --- screenshot dependencies via install.sh ----------------------------------------------------------

@pytest.mark.parametrize("fam,os_rel,desktop,want", [
    ("debian", "ID=debian\n", "plasmashell", "apt-get install -y python3 python3-paho-mqtt imagemagick libnotify-bin kde-spectacle"),
    ("debian", "ID=debian\n", None, "apt-get install -y python3 python3-paho-mqtt imagemagick libnotify-bin"),
    ("fedora", "ID=fedora\n", "plasmashell", "dnf install -y python3 python3-paho-mqtt ImageMagick libnotify spectacle"),
    ("arch", "ID=arch\n", "sway", "pacman -S --needed --noconfirm python python-paho-mqtt imagemagick libnotify grim"),
    # X11 without Plasma: xprop reads the active window (Plasma reads it through KWin)
    ("arch", "ID=arch\n", "Xorg", "pacman -S --needed --noconfirm python python-paho-mqtt imagemagick libnotify xorg-xprop"),
    ("debian", "ID=debian\n", "Xorg", "apt-get install -y python3 python3-paho-mqtt imagemagick libnotify-bin x11-utils"),
    ("fedora", "ID=fedora\n", "Xorg", "dnf install -y python3 python3-paho-mqtt ImageMagick libnotify xprop"),
])
def test_install_sh_adds_screenshot_tools(tmp_path, fam, os_rel, desktop, want):
    for pm in ("apt-get", "dnf"):
        stub(tmp_path, pm)
    stub(tmp_path, "pacman", '[[ "$1" == -Q* ]] && exit 1; true')
    if desktop:
        stub(tmp_path, desktop)
    p = call(tmp_path, f'SRC="{REPO}"; FAMILY={fam}; install_agent; echo "rc=$ESSENTIAL_FAILED"', os_release=os_rel)
    assert "rc=0" in p.stdout, p.stdout + p.stderr
    assert want in calls(tmp_path)


def test_agent_unit_reaches_the_kids_session():
    unit = (REPO / "tk-agent/packaging/tk-agent.service").read_text()
    # ProtectHome makes /run/user read-only or hides it, also for a kid's runtime dir mounted at a later
    # login (seen on Plasma 6: mktemp in /run/user/<uid> failed); PrivateTmp hides /tmp/.X11-unix
    assert "ProtectHome=" not in unit and "PrivateTmp=" not in unit


def test_agent_unit_not_ordered_after_timekpr():
    """Some timekpr units are ordered after multi-user.target; ours is before it (WantedBy), so
    After=timekpr.service made a cycle and systemd dropped a job (seen: the agent stopped, never
    started again). The agent copes with timekpr not running yet: it retries each tick."""
    unit = (REPO / "tk-agent/packaging/tk-agent.service").read_text()
    assert "timekpr.service" not in unit


# --- last choice of kids as the default ---------------------------------------------------------------

def kids_file(tmp_path):
    return tmp_path / "root/var/lib/tk-agent/setup-kids"


def two_accounts(tmp_path):
    users(tmp_path, [PARENT_LINE, KID_LINE, "kid_b:x:1002:1002::/home/kid_b:/bin/bash"], admins=["parent"])
    stub(tmp_path, "timekpra", 'echo "2 users in total:"; echo parent; echo kid-a')


def test_enter_takes_the_last_choice_and_it_is_saved(tmp_path):
    two_accounts(tmp_path)
    f = kids_file(tmp_path)
    f.parent.mkdir(parents=True)
    f.write_text("kid_b kid-a\n")
    p = call(tmp_path, 'choose_kids; echo "kids=${KIDS[*]}"', stdin="\n")
    assert "kids=kid_b kid-a" in p.stdout, p.stdout + p.stderr
    assert "[kid_b kid-a]" in p.stderr  # shown in the question


def test_first_run_suggests_timekpr_users_that_are_not_admins(tmp_path):
    two_accounts(tmp_path)
    p = call(tmp_path, 'choose_kids; echo "kids=${KIDS[*]}"', stdin="\n")
    assert "kids=kid-a" in p.stdout and "[kid-a]" in p.stderr
    assert kids_file(tmp_path).read_text() == "kid-a\n"


def test_typed_names_override_and_are_saved(tmp_path):
    two_accounts(tmp_path)
    kids_file(tmp_path).parent.mkdir(parents=True)
    kids_file(tmp_path).write_text("kid-a\n")
    p = call(tmp_path, 'choose_kids; echo "kids=${KIDS[*]}"', stdin="kid_b\n")
    assert "kids=kid_b" in p.stdout
    assert kids_file(tmp_path).read_text() == "kid_b\n"


def test_saved_names_that_are_gone_are_not_suggested(tmp_path):
    two_accounts(tmp_path)
    kids_file(tmp_path).parent.mkdir(parents=True)
    kids_file(tmp_path).write_text("old-kid kid-a\n")
    p = call(tmp_path, 'choose_kids; echo "kids=${KIDS[*]}"', stdin="\n")
    assert "kids=kid-a" in p.stdout and "[kid-a]" in p.stderr and "old-kid" not in p.stderr


# --- package management (--packages) ---------------------------------------------------------------

RULES = "root/etc/polkit-1/rules.d/40-tk-pkg.rules"
HOOK = "root/etc/pacman.d/hooks/00-tk-protect.hook"


def packages(tmp_path, code="set_up_packages", family="arch", **kw):
    stub(tmp_path, "getent", "exit 2")          # group tk-pkg does not exist yet
    stub(tmp_path, "groupadd")
    return call(tmp_path, f'FAMILY={family}; SRC="{REPO}"; {code}; echo "done=$PACKAGES_DONE"', **kw)


def test_packages_options(tmp_path):
    p = call(tmp_path, 'parse_args --packages; echo "p=$PACKAGES"; PACKAGES=ask; parse_args --no-packages; echo "p=$PACKAGES"')
    assert "p=yes" in p.stdout and "p=no" in p.stdout
    h = run(tmp_path, "--help").stdout
    assert "--packages" in h and "--no-packages" in h


def test_packages_arch_installs_rule_hook_and_group(tmp_path):
    p = packages(tmp_path, "PACKAGES=yes; set_up_packages")
    assert "done=1" in p.stdout, p.stdout + p.stderr
    assert "groupadd -r tk-pkg" in calls(tmp_path)
    rules = (tmp_path / RULES).read_text()
    for action in ("install", "remove", "upgrade", "mark-dependencies"):
        assert f'"org.cachyos.cachyos-pi.{action}"' in rules
    for refused in ("install-built", "replace", "rate-mirrors"):
        assert f'"org.cachyos.cachyos-pi.{refused}"' not in rules
    assert 'isInGroup("tk-pkg")' in rules and "AUTH_SELF_KEEP" in rules
    hook = (tmp_path / HOOK).read_text()
    for target in ("timekpr-next", "tk-agent", "python-paho-mqtt", "polkit", "sudo"):
        assert f"Target = {target}\n" in hook
    assert "Operation = Remove" in hook and "AbortOnFail" in hook
    assert oct((tmp_path / RULES).stat().st_mode & 0o777) == "0o644"


def test_packages_existing_group_not_created_again(tmp_path):
    stub(tmp_path, "getent", "echo tk-pkg:x:990:")
    stub(tmp_path, "groupadd")
    p = call(tmp_path, f'FAMILY=arch; SRC="{REPO}"; PACKAGES=yes; set_up_packages; echo "done=$PACKAGES_DONE"')
    assert "done=1" in p.stdout and not [c for c in calls(tmp_path) if c.startswith("groupadd")]


def test_packages_unknown_family_changes_nothing(tmp_path):
    p = packages(tmp_path, "PACKAGES=yes; set_up_packages", family="unknown")
    assert "done=0" in p.stdout and "Arch, Debian/Ubuntu and Fedora" in p.stdout
    assert not (tmp_path / RULES).exists() and calls(tmp_path) == []


APT_CONF = "root/etc/apt/apt.conf.d/50tk-protect"
APT_HOOK = "root/usr/local/lib/ha-timekprnext/apt-protect"
DNF_LIST = "root/etc/dnf/protected.d/tk-protect.conf"


def test_packages_debian_installs_rule_and_apt_hook(tmp_path):
    p = packages(tmp_path, "PACKAGES=yes; set_up_packages", family="debian")
    assert "done=1" in p.stdout, p.stdout + p.stderr
    assert "groupadd -r tk-pkg" in calls(tmp_path)
    assert "org.freedesktop.packagekit.package-install" in (tmp_path / RULES).read_text()
    assert "/usr/local/lib/ha-timekprnext/apt-protect" in (tmp_path / APT_CONF).read_text()
    assert oct((tmp_path / APT_HOOK).stat().st_mode & 0o777) == "0o755"
    assert not (tmp_path / HOOK).exists() and not (tmp_path / DNF_LIST).exists()


def test_packages_fedora_installs_rule_and_protected_list(tmp_path):
    p = packages(tmp_path, "PACKAGES=yes; set_up_packages", family="fedora")
    assert "done=1" in p.stdout, p.stdout + p.stderr
    assert "timekpr-next" in (tmp_path / DNF_LIST).read_text()
    assert (tmp_path / RULES).exists() and not (tmp_path / APT_CONF).exists() and not (tmp_path / HOOK).exists()


def test_packages_names_the_gui_tool(tmp_path):
    p = packages(tmp_path, "PACKAGES=yes; set_up_packages", family="fedora")
    assert "neither Discover nor GNOME Software is installed" in p.stdout
    stub(tmp_path, "plasma-discover")
    p = packages(tmp_path, "PACKAGES=yes; set_up_packages", family="fedora")
    assert "neither Discover" not in p.stdout and "Discover" in p.stdout


def test_packages_rerun_overwrites_files(tmp_path):
    packages(tmp_path, "PACKAGES=yes; set_up_packages", family="debian")
    (tmp_path / APT_CONF).write_text("old")
    stub(tmp_path, "getent", "echo tk-pkg:x:990:")
    call(tmp_path, f'FAMILY=debian; SRC="{REPO}"; PACKAGES=yes; set_up_packages')
    assert "apt-protect" in (tmp_path / APT_CONF).read_text()


def test_packages_off_with_yes_and_asked_default_no(tmp_path):
    packages(tmp_path, "YES=1; set_up_packages")
    packages(tmp_path, "set_up_packages", stdin="\n")
    assert not (tmp_path / RULES).exists() and calls(tmp_path) == []


# --- package management on more distributions (spec 2026-12-16-package-manager-distros-design.md) ---

PKG_DIR = REPO / "tk-agent/packaging/packages"
ALLOWED = (
    [f"org.cachyos.cachyos-pi.{a}" for a in ("install", "remove", "upgrade", "mark-dependencies")]
    + [f"org.freedesktop.packagekit.{a}" for a in ("package-install", "package-remove", "system-update",
                                                  "system-sources-refresh", "trigger-offline-update",
                                                  "clear-offline-update")]
    + [f"org.freedesktop.Flatpak.{a}" for a in ("app-install", "runtime-install", "app-uninstall",
                                               "runtime-uninstall", "app-update", "runtime-update",
                                               "appstream-update", "metadata-update", "update-remote",
                                               "modify-repo")])
REFUSED = ("io.snapcraft", "org.manjaro.pamac", "package-install-untrusted", "system-sources-configure",
           "system-trust-signing-key", "Flatpak.install-bundle", "Flatpak.configure-remote",
           '"org.freedesktop.Flatpak.configure"', "cachyos-pi.install-built")


def test_rule_allows_packagekit_and_flatpak_not_snap():
    import re
    ids = re.findall(r'"([a-z][\w.-]+)"', (PKG_DIR / "40-tk-pkg.rules").read_text())
    assert [i for i in ids if i != "tk-pkg"] == ALLOWED
    for refused in REFUSED:
        assert not any(refused.strip('"') in i for i in ids), refused


def apt_protect(stdin):
    return subprocess.run(["sh", str(PKG_DIR / "apt-protect")], input=stdin, capture_output=True, text=True)


CONF = "VERSION 2\nAPT::Architecture=amd64\nDPkg::Tools::Options::x::Version=2\n\n"


def test_apt_protect_aborts_removal_of_protected():
    p = apt_protect(CONF + "hello 1.0 < 1.1 /var/cache/apt/archives/hello_1.1_amd64.deb\n"
                           "timekpr-next 0.5.8 > - **REMOVE**\n")
    assert p.returncode == 1 and "timekpr-next" in p.stderr
    for name in ("python3-paho-mqtt", "polkitd", "pkexec", "policykit-1", "sudo"):
        assert apt_protect(CONF + f"{name} 1 > - **REMOVE**\n").returncode == 1, name


def test_apt_protect_allows_upgrades_and_other_removals():
    ok = CONF + ("timekpr-next 0.5.7 < 0.5.8 /var/cache/apt/archives/timekpr-next_0.5.8_all.deb\n"
                 "timekpr-next 0.5.7 < 0.5.8 **CONFIGURE**\n"
                 "sudo-ldap 1.9 > - **REMOVE**\n")
    assert apt_protect(ok).returncode == 0
    assert apt_protect("/var/cache/apt/archives/hello_1.1_amd64.deb\n").returncode == 0  # VERSION 1 list
    assert apt_protect("").returncode == 0


def test_dnf_protected_list():
    lines = [ln.strip() for ln in (PKG_DIR / "tk-protect.conf").read_text().splitlines()]
    assert [ln for ln in lines if ln and not ln.startswith("#")] == ["timekpr-next", "python3-paho-mqtt", "polkit", "sudo"]


# --- clear menus: basic, advanced, experimental (2026-12-17) -----------------------------------------

@pytest.mark.parametrize("answer,want", [("\n", "r=no p=no"), ("2\n", "r=no p=yes"), ("1 2\n", "r=yes p=yes"),
                                         ("1,2\n", "r=yes p=yes"), ("x 1\n", "r=yes p=no")])
def test_experimental_menu(tmp_path, answer, want):
    p = call(tmp_path, 'REMOTE=ask; PACKAGES=ask; choose_experimental; echo "r=$REMOTE p=$PACKAGES"', stdin=answer)
    assert want in p.stdout, p.stdout
    assert "1) Remote access" in p.stdout and "2) Package management" in p.stdout


def test_experimental_menu_with_yes_or_options_asks_nothing(tmp_path):
    p = call(tmp_path, 'YES=1; REMOTE=ask; PACKAGES=ask; choose_experimental; echo "r=$REMOTE p=$PACKAGES"')
    assert "r=no p=no" in p.stdout and "1) Remote access" not in p.stdout
    p = call(tmp_path, 'REMOTE=yes; PACKAGES=no; choose_experimental; echo "r=$REMOTE p=$PACKAGES"')
    assert "r=yes p=no" in p.stdout and "1) Remote access" not in p.stdout


def test_stage_and_banner(tmp_path):
    p = call(tmp_path, 'banner; stage 2 "Advanced" "optional"')
    assert "ha-timekprnext" in p.stdout and "kid's PC" in p.stdout
    assert "Step 2/3 · Advanced" in p.stdout and "optional" in p.stdout


def test_main_runs_the_three_stages_in_order():
    body = SCRIPT.read_text().split("\nmain() {", 1)[1]
    order = [body.index(s) for s in ("banner", "stage 1", "choose_kids", "stage 2", "stage 3",
                                     "choose_experimental", "set_up_remote", "set_up_packages")]
    order.append(body.index("    summary\n"))
    assert order == sorted(order)
