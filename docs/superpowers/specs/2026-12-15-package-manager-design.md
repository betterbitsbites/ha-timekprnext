# Package management for the kid (design)

Approved 2026-12-15: "ja, Variante A mit Schalter und Dauer/unbegrenzt" and "ja, passt so, bau es, später sollen andere tools ergänzt werden und natürlich andere distributionen/desktops".

## Intent

Parents switch on, from the parents' dashboard and on the spot, that a kid may install, remove and update programs with a GUI tool. This lasts for a chosen duration or without an end, e.g. for an afternoon while a parent is around. The kid gets no general root rights and no package-manager command line.

## Approaches considered

- **A. Fixed rule plus group (chosen).** `setup-kid-pc.sh --packages` installs, once, a polkit rule that only applies to members of the group `tk-pkg`, and a pacman hook that protects the parental controls. The agent only adds the kid to `tk-pkg` and takes them out again. Over MQTT only a group membership changes; no file is written.
- **B. The agent writes a rule file per kid.** Dropped: root files would appear on request over MQTT.
- **C. The rule asks a helper program on every request.** Dropped: slower and more complex.
- **`sudo pacman` / `sudo apt` for the kid (the original draft).** Dropped. Free arguments amount to full root: `--hookdir`, `--config`, `apt-get -o APT::Update::Pre-Invoke::=…`, `pacman -U`. They would also let the kid get around the protection.

## Scope of this step

**Arch and derivatives, with the CachyOS Package Installer** (`cachyos-pi`).

Its polkit actions run through its own helper (`cachyos-pi-helper`), which:
- validates package names;
- calls pacman only with fixed options;
- keeps the system's hook directories (checked in its source on 2026-12-15).

**Allowed (the kid confirms with their own password, `AUTH_SELF_KEEP`; local and active session only):**
- `org.cachyos.cachyos-pi.install` (`pacman -S --needed`)
- `org.cachyos.cachyos-pi.remove` (`pacman -Rs`)
- `org.cachyos.cachyos-pi.upgrade` (`pacman -Syu`)
- `org.cachyos.cachyos-pi.mark-dependencies`

**Not allowed:**
- `install-built`: the AUR runs any code as root.
- `replace`.
- `rate-mirrors`: system configuration.
- Every other action, and sudo.

**Later:** more tools (PackageKit/Discover, Flatpak, Pamac), other distributions (apt hook `DPkg::Pre-Install-Pkgs`, dnf `protected.d`, zypper locks) and desktops. The rule names actions in an explicit list, so adding a tool means adding its action ids.

## Design

### On the PC (`setup-kid-pc.sh --packages`; asked interactively, default no; Arch family only)

- **Group `tk-pkg`** (`groupadd -r`).
- **`/etc/polkit-1/rules.d/40-tk-pkg.rules`:** the explicit list above, only for `subject.isInGroup("tk-pkg") && subject.local && subject.active`.
- **`/etc/pacman.d/hooks/00-tk-protect.hook`:**
  - Trigger: `PreTransaction`, `Operation = Remove`, on `timekpr-next`, `tk-agent`, `python-paho-mqtt`, `polkit`, `sudo`. `python-paho-mqtt` is the agent's dependency; with `install.sh` the agent itself is not a pacman package.
  - Action: `AbortOnFail`, with a message saying how an administrator removes the hook.
  - It also stops administrators. To remove timekpr on purpose, delete the hook first.
- **Other distributions:** `--packages` prints "only Arch-based distributions so far" and changes nothing.

### Protocol

- **`Settings.packages: bool = False`:** the parent's switch.
- **`Settings.packages_until: int = 0`:** epoch seconds; 0 means no end.
- **`Sessions.packages: str = ""`:** what the PC reports back.
  - `"on"` / `"off"`: the kid is or is not in `tk-pkg`.
  - `"missing"`: not set up on this PC.
  - `""`: agent before 0.22.17.

### Agent

On every tick, per kid:
- **want** = `packages` and (`packages_until == 0` or now < `packages_until`).
- **is** = the kid is in `tk-pkg`, read via `grp` (stdlib).
- On a difference: `gpasswd -a <kid> tk-pkg` / `gpasswd -d <kid> tk-pkg`.
- **Set up** means the rule file and the group exist; otherwise the state is `missing` and nothing is done.
- **Until the first settings after a start,** want = off. A restart without a broker therefore never leaves the right switched on.
- The expiry is enforced on the PC itself, also without Home Assistant.

### Add-on (option `experimental.package_manager`, off by default)

**Parents' device:**
- **Switch `packages`** ("Package management"), next to the **select `packages_duration`** (1 h, 2 h, 4 h, until midnight, unlimited; default 2 h; labels in the dashboard language).
- **Sensor `packages_status`:**
  - `off`;
  - `allowed until 18:00` / `allowed, no end`;
  - plus `· pc2: not set up`, when a PC reports `missing`.

**Behaviour:**
- **Switching on** stores `packages_until` = now + duration (until midnight = the next 00:00; unlimited = 0).
- **Changing the duration while on** restarts it from now.
- **On expiry,** the add-on's tick turns the switch off (`Settings.packages=False`).
- **Switch off:** `Settings.packages=False`.
- **Option off:** the entities are removed and `Settings.packages=False`.

### Polkit sees the group change without a new login

Verified on 2026-12-15 on a CachyOS test PC.
- About a minute after the switch, at the agent's next tick, the kid installed and removed a package without a new login.
- Removing `timekpr-next` was refused by the hook with its message.

## Non-goals (this step)

- The command line (sudo).
- The AUR.
- Flatpak's parental-controls override.
- Distributions without pacman.
- The add-on's own settings page with a tab per kid: a separate project.
