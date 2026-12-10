# Switch "On dashboard" per kid

Approved 2026-12-10.

## Intent

Every timekpr account a PC reports appears in HA automatically. The parent wants new accounts
(test accounts, siblings not yet limited) not to show up on the add-on's dashboard until chosen,
and to take a kid off the dashboard again, without editing the add-on configuration.

## Approaches

- A: a kid list with a check box in the add-on configuration, maintained by the add-on through
  the Supervisor API (rejected: the add-on writes its own options; races with the user's edits).
- **B (picked): a switch per kid in HA.** The list fills itself, nothing writes the options.

## Decisions (add-on 0.22.0)

- Switch "On dashboard" (`switch.tk_<kid>_on_dashboard`, key `on_dashboard`) on the device
  "Screen time <kid> · Parents". State on its own retained topic `timekpr/<kid>/on_dashboard`
  (`ON`/`OFF`), commands on `timekpr/<kid>/set/on_dashboard`. Not sent to agents (no rev bump).
- A kid whose switch was never set gets `ON` if listed in the option `dashboard_kids`, else `OFF`.
  So today's dashboard kids stay, new kids start off. After that only the switch decides.
- The dashboard keeper reads the kids with the switch on at each run; a switch change runs it at
  once. A kid switched off loses its card, and its kid dashboard (`kid_dashboard`) is deleted.
  With every switch off, the parents' dashboard stays with no cards.
- The dashboard runs whenever the Supervisor token is there, also with no kid on yet.

## Not included

Forgetting or ignoring a kid (no device, no entities, no budget).
