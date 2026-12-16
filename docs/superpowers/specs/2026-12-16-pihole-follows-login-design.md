# Pi-hole game lock follows the login (design)

Approved approach: "A" (human partner, 2026-12-16), after this request: several Pi-hole clients per entry (e.g. `block-games` for the kid's desktop and smartphone), and "Pi-hole rules are per client host, the add-on watches per user so kids can log in on different hosts. Consistency is important, even if logging in on other PCs had to go."

## Intent

Today a kid's lock state switches the Pi-hole clients listed in that kid's entries, whoever sits at them. So a locked kid on a sibling's PC has open network games, a sibling at the locked kid's PC is blocked, and two kids listing the same PC overwrite each other. The network lock must follow the person, like timekpr's time does, without giving up logging in on any PC.

## Goals, non-goals, anti-goals

- Goal: a PC's Pi-hole clients are in a kid's block group while that kid is locked **and logged in at that PC**.
- Goal: personal devices (smartphone, tablet of one kid) stay bound to the kid; one entry can name several of them.
- Goal: one central decision per (Pi-hole client, group), so entries of different kids never fight.
- Non-goal: entity and action entries (e.g. pfSense rules). They have no device logic and stay per kid as today; the page and README say so.
- Non-goal: devices shared by several kids without a login (a family tablet). Listed as a personal device of several kids, it is blocked while any of them is locked; the README says so.
- Anti-goal: giving up logging in on other PCs; touching groups or clients the add-on does not manage.

## Approaches (decided: A)

- **A. The PC follows the logged-in kid** (chosen): each PC is mapped once to its Pi-hole clients; a kid's Pi-hole entry targets "the PC the kid is logged in at" plus personal devices; the add-on computes the wanted membership centrally.
- B. Each PC belongs to one kid; other kids get 0 minutes there. Rejected: drops logging in on other PCs.
- C. As today, documented, plus several clients per entry. Rejected: the inconsistency stays.

## The design

### Settings (settings document)

- **General → "PCs in Pi-hole"** (new key `pc_clients`): for every PC the add-on knows (the hosts of all kids, `store.hosts_of`), a list of Pi-hole clients (IP address, host name or comment, as today). The page suggests Pi-hole's clients; it pre-fills nothing. A PC without clients is simply not blocked in the network (the kid's tab shows a hint).
- **Kid tab → Game lock, type "Pi-hole group"** gets:
  - `pihole_group` (as today);
  - `pihole_pc` (bool, default on for new entries): "the PC the kid is logged in at";
  - `pihole_clients` (list, may be empty): "other devices of the kid", e.g. the smartphone; several per entry;
  - no `when` (the wanted state decides, see below).
  - At least one of `pihole_pc` or a client is required.
- **Old entries** (`pihole_client`, one string) are read as `pihole_clients: [that client]`, `pihole_pc: false`, so nothing changes until a parent edits them. The page shows them in the new form; saving writes the new keys only.
- Entity and action entries: unchanged.

### Who counts as logged in at a PC

The kid has a session on that host that the agent last reported, live, as in use (the same notion the service already keeps for "someone is really at the PC": the set of (host, kid) with an unlocked session in the last live report). A screen-locked session or a logged-out kid does not count. Retained (replayed) reports after an add-on restart do not count until the agent reports again (about a minute).

### Wanted state

For each Pi-hole group named by any entry and each Pi-hole client named anywhere (in `pc_clients` or in an entry):

> the client is in the group ⇔ some kid is locked and has an entry for that group that names the client as a personal device, or has `pihole_pc` on and is logged in at a PC whose clients include it.

- Nobody locked there, or nobody logged in at the PC: out of the group.
- Several kids at one PC (fast user switching): in the group if any of them is locked.
- The add-on only adds and removes the clients and groups that appear in this computation; other groups of a client and its comment stay (as `PiHole.set_group` does today).

### Applying

- A Pi-hole reconciler (part of the game-lock worker, its own thread as today) keeps the last applied state per (client, group) and applies only differences, so a manual change in Pi-hole stays until the next change of the wanted state (as today).
- It recomputes on: a kid's lock change, a change of who is logged in where, and start (first computation applies everything once, as today).
- A failed client stays pending and is retried every 30 s; a newer wanted state replaces a pending one (as today). Errors are logged once per text (as today).
- Entity and action entries keep today's per-kid path and order; Pi-hole entries leave that path.

### Page

- General gets a section "PCs in Pi-hole": one row per known PC with its clients (add/remove, suggestions from Pi-hole).
- The kid's Pi-hole entry shows: group; checkbox "PC the kid is logged in at"; "Other devices of the kid" as a list of clients (add/remove, suggestions). With the checkbox on and a kid PC lacking clients in "PCs in Pi-hole", a hint names that PC.
- `when` is not shown for Pi-hole entries.

### Diagnostics

- The binary sensor "Game lock" per kid is unchanged (the kid's lock state).
- The add-on log says per change: `Pi-hole <client> in/out of group <group> (kid-a locked at pc1)` / `(kid-a's device)` / `(nobody locked there)`.

## Validation (settings page, 400 with field)

- `pc_clients`: keys must be known hosts or are dropped silently on save; each client a non-empty string without newline; no duplicates within a PC.
- Pi-hole entry: group non-empty; `pihole_pc` or at least one client; clients non-empty strings.

## Left to the builder

- Where the wanted-state function lives (a pure function over: lock states, logged-in (host, kid) set, `pc_clients`, entries) — it must be pure and unit-tested with the cases above.
- The exact list widget on the page (chips or rows).
- Migration of `pihole_verify_tls`, URL, password: unchanged.

## Tests that must exist

- Locked kid at a sibling's PC: the sibling's PC clients join the group; the kid's own PC (nobody there) leaves it.
- Sibling at the locked kid's PC: out of the group.
- Two kids at one PC, one locked: in the group.
- Personal devices follow the kid regardless of login.
- Old `pihole_client` entries behave as personal devices.
- Only differences are applied; a failure retries; a newer wanted state replaces a pending one.
- Page: save and reload of `pc_clients` and the new entry fields; validation errors name the field.
