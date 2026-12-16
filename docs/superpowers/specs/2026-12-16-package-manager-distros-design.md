# Package management on more distributions (short design)

Follows `2026-12-15-package-manager-design.md` (0.22.17, Arch-based only, CachyOS Package Installer). Approved by the human partner: "ja, mit Flatpak und Snap, bau es", then "Snap weglassen, Rest bauen".

## Intent

The switch "Package management" (per kid, with a duration) should work on every distribution family `setup-kid-pc.sh` supports (Arch, Debian/Ubuntu, Fedora), with the graphical tools kids actually meet there: KDE Discover and GNOME Software. Same promise as before: the kid confirms with their own password, only repository software, and the parental controls cannot be removed.

## Goals, non-goals, anti-goals

- Goal: one setup step (`--packages`) on all three families; nothing changes in the add-on or the switch.
- Goal: Flatpak (Flathub, system installation) is allowed too, because Discover and GNOME Software offer it next to repository packages.
- Non-goal: Snap. snapd's one permission (`io.snapcraft.snapd.manage`) also installs local, unsigned snaps (`--dangerous`, checked in snapd's `daemon/api_snaps.go`); a classic snap's install hook runs as root without confinement, so a kid could take over the PC. Decided: Snap stays locked.
- Non-goal: pamac (Manjaro). Its one permission `org.manjaro.pamac.commit` also commits self-built (AUR) packages, the same hole. Manjaro users use Discover.
- Non-goal: openSUSE and other families (`family` = unknown): skipped with a message, as today.
- Anti-goal: anything that lets the kid add a package source, install a local package file, or remove timekpr-next, tk-agent, paho-mqtt, polkit or sudo.

## Approaches

1. **PackageKit + Flatpak polkit actions for the group, removal protection per package manager** (chosen). PackageKit is the layer under Discover and GNOME Software on all three families, so one rule covers them; the protection uses each package manager's own mechanism.
2. One rule per GUI tool. Rejected: Discover and GNOME Software both go through PackageKit anyway, there is nothing tool-specific to allow.
3. A sudoers entry for apt/dnf/pacman. Rejected in the first design: the command line can install arbitrary local packages.

## The design

**polkit rule** `/etc/polkit-1/rules.d/40-tk-pkg.rules` (same file on every family; unknown action ids do no harm), for active local sessions of members of `tk-pkg`, `AUTH_SELF_KEEP` for:

- CachyOS Package Installer (unchanged): `org.cachyos.cachyos-pi.{install,remove,upgrade,mark-dependencies}`.
- PackageKit: `org.freedesktop.packagekit.{package-install,package-remove,system-update,system-sources-refresh,trigger-offline-update,clear-offline-update}`.
  Not: `package-install-untrusted` (local or unsigned package files), `system-sources-configure`, `system-trust-signing-key`, `package-downgrade`, `package-reinstall`, `repair-system`.
- Flatpak: `org.freedesktop.Flatpak.{app-install,runtime-install,app-uninstall,runtime-uninstall,app-update,runtime-update,appstream-update,metadata-update,update-remote,modify-repo}`.
  Not: `install-bundle` (local bundles), `configure-remote` and `configure` (new sources, settings), `override-parental-controls*`.

**Removal protection**, installed by `setup-kid-pc.sh --packages`:

| Family | File | Protects |
|---|---|---|
| Arch | `/etc/pacman.d/hooks/00-tk-protect.hook` (unchanged; libalpm runs it for pacman, the CachyOS installer and PackageKit's alpm backend) | timekpr-next, tk-agent, python-paho-mqtt, polkit, sudo |
| Fedora | `/etc/dnf/protected.d/tk-protect.conf` (dnf, dnf5 and PackageKit's libdnf backend read `protected_packages`) | timekpr-next, python3-paho-mqtt, polkit, sudo |
| Debian/Ubuntu | `/etc/apt/apt.conf.d/50tk-protect` runs `/usr/local/lib/ha-timekprnext/apt-protect` as `DPkg::Pre-Install-Pkgs` hook (protocol version 2); it exits 1 if a line of the transaction removes a protected package, so apt and PackageKit's apt backend abort | timekpr-next, python3-paho-mqtt, polkitd, pkexec, policykit-1, sudo |

tk-agent itself is a package only on Arch (PKGBUILD); on Debian and Fedora `install.sh` puts it in place outside the package manager, so no package transaction can remove it.

To remove a protected package on purpose, an administrator deletes the protection file first; each file says so.

**Setup script**: `set_up_packages` creates the group, installs the rule, then the family's protection; on unknown families it skips as before. The summary names the tools: Discover or GNOME Software (and the CachyOS Package Installer on Arch), and warns if neither is installed. The question text no longer names CachyOS only.

**Agent and add-on**: no change in behaviour (the agent only toggles group membership; `missing` still means the rule file is absent). Texts that name only the CachyOS installer (README, add-on texts) are updated.

## Left to verify

On a real PC per family: Debian/Ubuntu (PackageKit's apt backend running the Pre-Install-Pkgs hook) and Fedora (PackageKit honouring `protected.d`) are untested until then; the README says so. Arch with the CachyOS installer is verified (0.22.17).
