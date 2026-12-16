# Package management on more distributions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `setup-kid-pc.sh --packages` sets up package management for a kid on Arch, Debian/Ubuntu and Fedora, through PackageKit (Discover, GNOME Software) and Flatpak, with removal protection per package manager.

**Architecture:** One polkit rule file for every family (CachyOS installer + PackageKit + Flatpak actions); per family one protection file (pacman hook, apt Pre-Install-Pkgs hook script + apt.conf snippet, dnf protected.d). The agent and the add-on keep their behaviour; only texts change.

**Tech Stack:** bash (setup script), POSIX sh (apt hook), polkit JavaScript rules, pytest.

**Spec:** `docs/superpowers/specs/2026-12-16-package-manager-distros-design.md`

## Global Constraints

- Allowed PackageKit actions exactly: package-install, package-remove, system-update, system-sources-refresh, trigger-offline-update, clear-offline-update.
- Allowed Flatpak actions exactly: app-install, runtime-install, app-uninstall, runtime-uninstall, app-update, runtime-update, appstream-update, metadata-update, update-remote, modify-repo.
- Never allowed: Snap (`io.snapcraft.*`), pamac (`org.manjaro.pamac.*`), `package-install-untrusted`, `system-sources-configure`, `system-trust-signing-key`, Flatpak `install-bundle`, `configure-remote`, `configure`.
- Protected: Arch timekpr-next, tk-agent, python-paho-mqtt, polkit, sudo; Fedora timekpr-next, python3-paho-mqtt, polkit, sudo; Debian timekpr-next, python3-paho-mqtt, polkitd, pkexec, policykit-1, sudo.
- No real host or user names; placeholders only. Version bump to 0.23.1 with CHANGELOG entry.

## Review Focus

- apt hook input with the config section and `**CONFIGURE**` lines of an upgrade of timekpr-next: must not abort (only `**REMOVE**` counts).
- apt hook called without `VERSION 2` header (old config, VERSION 1 file list): must not abort.
- A protected name that is a prefix of another package (`sudo` vs `sudo-ldap` removal): must not abort.
- Unknown family: nothing installed, no group created.
- Rerunning `--packages`: files overwritten, group not created twice.

---

### Task 1: polkit rule and apt hook files

**Files:**
- Modify: `tk-agent/packaging/packages/40-tk-pkg.rules`
- Create: `tk-agent/packaging/packages/apt-protect` (sh, mode 755 when installed), `tk-agent/packaging/packages/50tk-protect` (apt.conf), `tk-agent/packaging/packages/tk-protect.conf` (dnf)
- Test: `tk-agent/tests/test_setup_script.py`

- [ ] Tests: `test_rule_allows_packagekit_and_flatpak_not_snap` (rule text contains every allowed id from Global Constraints, none of the never-allowed ones); `test_apt_protect_aborts_removal_of_protected` (stdin `VERSION 2\nAPT::Architecture=amd64\n\ntimekpr-next 0.5.8 > - **REMOVE**\n` → exit 1, stderr names timekpr-next); `test_apt_protect_allows_upgrades_and_other_removals` (`**CONFIGURE**` line for timekpr-next, `/var/cache/…deb` action, `sudo-ldap … **REMOVE**`, and a VERSION 1 list → exit 0).
- [ ] Run, see them fail; write the files; run, see them pass; commit.

### Task 2: setup script per family

**Files:** Modify `setup-kid-pc.sh` (`set_up_packages`, help text, question, summary); Test `tk-agent/tests/test_setup_script.py`.

- [ ] Tests: arch as today plus the new rule; `test_packages_debian_installs_rule_and_apt_hook` (`root/etc/apt/apt.conf.d/50tk-protect`, `root/usr/local/lib/ha-timekprnext/apt-protect` mode 755, done=1); `test_packages_fedora_installs_rule_and_protected_list` (`root/etc/dnf/protected.d/tk-protect.conf` lists the Fedora names); unknown family changes nothing (replaces `test_packages_other_distributions_change_nothing`); a GUI hint: with no `plasma-discover`, `gnome-software` (or on Arch `cachyos-pi`) on PATH the output says to install Discover or GNOME Software.
- [ ] Implement; run the setup tests; commit.

### Task 3: texts, docs, version

- [ ] README (setup option row, Package management section incl. "Snap and pamac are not allowed, why", untested families), `packages.py` docstring, CHANGELOG 0.23.1, version 0.23.1 in the six places. Run all three suites; commit and push.
