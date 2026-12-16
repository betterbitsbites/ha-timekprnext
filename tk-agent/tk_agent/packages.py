"""Package management for a kid: membership in the group tk-pkg, which a polkit rule installed by
`setup-kid-pc.sh --packages` lets install, remove and update software with Discover, GNOME Software
(PackageKit, Flatpak) or the CachyOS Package Installer (switch experimental.package_manager). Only the
membership changes here; the rule and the protection of the parental controls (pacman hook, apt hook
or dnf protected list) are fixed files."""

import grp
import logging
import os
import subprocess
from typing import Callable

log = logging.getLogger(__name__)

GROUP = "tk-pkg"
RULE_PATH = "/etc/polkit-1/rules.d/40-tk-pkg.rules"
GPASSWD_TIMEOUT_S = 15


def _run(argv: list[str]) -> int:
    try:
        return subprocess.run(argv, capture_output=True, timeout=GPASSWD_TIMEOUT_S).returncode
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("%s failed: %s", argv[0], e)
        return -1


class PackageAccess:
    def __init__(self, run: Callable[[list[str]], int] = _run, getgrnam=grp.getgrnam,
                 exists: Callable[[str], bool] = os.path.exists) -> None:
        self._run, self._getgrnam, self._exists = run, getgrnam, exists

    def state(self, user: str) -> str:
        """"missing" (not set up on this PC), "on" (user in the group) or "off"."""
        if not self._exists(RULE_PATH):
            return "missing"
        try:
            members = self._getgrnam(GROUP).gr_mem
        except KeyError:
            return "missing"
        return "on" if user in members else "off"

    def set(self, user: str, on: bool) -> str:
        """Add the user to the group or take them out; returns the state afterwards."""
        before = self.state(user)
        if before == "missing" or before == ("on" if on else "off"):
            return before
        rc = self._run(["gpasswd", "-a" if on else "-d", user, GROUP])
        if rc != 0:
            log.warning("gpasswd %s %s %s failed (exit %s)", "-a" if on else "-d", user, GROUP, rc)
        after = self.state(user)
        if rc == 0:
            log.info("package management for %s: %s", user, after)
        return after
