# Remote agent update (design)

Approved 2026-12-11 ("A, ein Knopf für alle, mach").

## Intent

Parents update tk-agent on every kid PC from the parents' dashboard instead of running `setup-kid-pc.sh` on each PC.

## Approaches

- **A, chosen. From GitHub, matching the add-on.** The add-on tells each agent which release to install: always the add-on's own version, never "latest". The agent downloads that release's source archive over HTTPS (as `setup-kid-pc.sh` does) and runs `install.sh` from it, through `systemd-run`, outside its own cgroup.
- **B. From the add-on over port 8099.** Rejected: plain HTTP in the home network. Anyone who can change traffic there could inject code that runs as root.
- **C. Automatic, no button.** Rejected: a broken release would reach every PC unasked.

## Design

- **Opt-in.** Option `experimental.remote_update` (default off). Off: no button, no sensor, no commands. Agents from 0.22.6 on listen; older agents ignore the request (the sensor keeps "asked").
- **Add-on, on the tk-budget device:**
  - Button **Update agents**.
  - Sensor **Agent update** with the last state per PC.
  - Both are shown in the card "Kids" on the parents' dashboard. The button asks for confirmation.
- **Press.** For each online PC whose agent reports a version other than the add-on's agent version (`tk_budget.AGENT_VERSION`), the add-on publishes `timekpr/<host>/update` (not retained) with `{"tag": "v<add-on version>", "version": "<agent version>"}`.
  - PCs with agents before 0.7.3 report no version and cannot update this way. The sensor says to run `setup-kid-pc.sh` there.
- **Agent:**
  - Validates the tag (`v1.2.3`). Ignores a version it already runs.
  - Refuses when installed as the pacman package: update with `makepkg` instead.
  - Otherwise, in a thread:
    1. Downloads `https://github.com/betterbitsbites/ha-timekprnext/archive/refs/tags/<tag>.tar.gz` (stdlib, size limit) into `<state_dir>/update/`.
    2. Extracts the archive with path checks.
    3. Starts `systemd-run --unit tk-agent-update --collect -- /bin/sh <dir>/tk-agent/packaging/install.sh`.
  - `install.sh` keeps `/etc/tk-agent.conf` and restarts the agent. The new agent then publishes its version.
  - Each step is reported on `timekpr/<host>/update/result` as `{"tag", "state": started|failed|skipped, "detail"}`.
- **Versions.** Add-on and agent share one version from 0.22.6 on (decided 2026-12-11), which is also the release tag. `tk_budget.ADDON_VERSION` and `tk_budget.AGENT_VERSION` (equal) are checked by tests against `config.yaml`, `tk_agent.__version__` and `PKGBUILD`.

## Trust

The code comes from GitHub over HTTPS, as with `setup-kid-pc.sh`. There is no extra checksum. Only someone with the MQTT credentials can trigger an update, and only to a release tag of this repository.
