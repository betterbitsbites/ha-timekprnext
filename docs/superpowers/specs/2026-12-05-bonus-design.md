# Bonus account, learning time, weekly rollover, Telegram approval, kid card — design

Extends `2026-11-16-timekpr-ha-design.md` and `2026-11-26-limits-play-sessions-design.md`. Where this
document differs from them, this one wins. This is "project 1" of two; project 2 (play mode with
Pi-hole/process control, browser games, AI screenshot check) comes later and is only sketched at the end.

## Intent and why

Kids asked that unused time should not simply be lost. The parent agrees, but wants **every minute
beyond the normal limits to stay under parental control**. At the same time parents want to reward
kids ("you helped a lot in the household today: 30 min bonus"), and kids want to save bonus time for
the holidays.

The parent's model of time: there is only **play time** and **learning time** (all PC time that is not
play). Play time is what is limited, rewarded and saved. Learning must never cost play time or bonus.
The total limit stays as a guard (sleep, exercise), because play detection can be bypassed (browser
games past a Pi-hole filter) and kids are ambitious about bypassing locks.

## Terms

| Term | Meaning |
|---|---|
| **Bonus account** | Per kid, minutes of play time saved for later. Never expires. Separate from all limits. |
| **Credit request** | Kid asks to get minutes onto the bonus account ("30 min, helped in the household"). |
| **Redeem request** | Kid asks to use minutes of the bonus account **as play time today**. |
| **Learning request** | Kid asks for more PC time today for non-play use (homework, a talk, doing something with a parent). |
| **Approval** | A parent answers a request in Telegram: full amount, ¾, ½, ¼, or reject. |
| **Direct booking** | A parent books minutes onto (or off) a bonus account without a request (parent corner). |
| **Rollover** | At the week change, the unused rest of the **weekly play budget** goes onto the bonus account. |
| **Booking** | One entry in the bonus ledger: when, kid, ± minutes, kind, reason, who. |
| **Return** | At midnight, the part of today's redeemed bonus that was not played goes back onto the account. |

## Goals

1. A bonus account per kid, kept by tk-budget, that never expires.
2. Three kinds of request, made by the kid from **their own dashboard card** in HA: credit, redeem,
   learning. Each needs a parent's approval in **Telegram** before anything changes.
3. Approval offers the full amount, ¾, ½, ¼ (rounded to 5 min, at least 5 min) or reject. Any listed
   parent may answer; the first answer counts; the other parents' messages show who decided.
4. Weekly rollover: at Monday 00:00 the unused rest of last week's play budget is booked onto the bonus
   account automatically (no approval: it is only a credit; spending it still needs approval).
5. Learning time raises today's total limits only, never play limits, never the bonus account, and
   unused learning time expires at midnight.
6. A parent corner on the parent dashboard for direct bookings (credit and debit) with a reason.
7. A booking ledger, the last entries visible to parents.
8. A kid dashboard that works under **ha-rbac** (no Jinja templates) and a step-by-step ha-rbac guide in
   the README so the kid can only touch their request controls.

## Non-goals

- Changing phone limits in Family Link or on Apple devices (tk-budget only reads phone time).
- Play mode, Pi-hole/pfSense filters, browser-game detection, AI screenshot checks (project 2).
- Rollover of daily rests within the week (already implicit: the weekly budget is one pot).
- Rollover of the weekly **total** rest (only play rest rolls; learning must not become bonus).
- A hard daily cap that bonus cannot exceed (the parent's approval is the control).
- Notifications to the kid by Telegram (the kid sees everything on their card).

## Anti-goals

- **Any path by which the kid gets more time without a parent's explicit approval** (except rollover,
  which only moves already-granted play time onto the account). In particular: forged approvals,
  learning time turning into bonus, the kid touching limits or bookings in HA.
- Learning costing play time or bonus.
- Disturbing the parent's existing HA Telegram bot (no second consumer of the bot's updates).
- Bonus minutes silently lost (every change is a booking with a reason).

## Constraints

- tk-budget is an HA add-on (Python, paho-mqtt, websocket-client). Store: its SQLite database.
- HA has no per-entity permissions; the parent uses **ha-rbac** (HACS integration "Access Control",
  `FezVrasta/ha-rbac`, alpha). Under a restricted role ha-rbac refuses `render_template` and
  template-based visibility conditions, so the kid's card must use no Jinja at all (no markdown card
  templates, no Mushroom template cards). It allows a role to read and/or control named entities and
  to see named dashboards. Add-ons are not filtered by it (tk-budget keeps full access).
- Telegram goes through HA's own `telegram_bot` integration (already set up by the parent). Telegram
  allows only one consumer of a bot's updates, so tk-budget must not talk to the bot API directly.
- No real names, chat ids or hostnames in the repo.

## Approaches (decided)

**Telegram path.** Considered:

- **A: tk-budget uses HA's telegram bot itself** — calls `telegram_bot.send_message` (with an inline
  keyboard) through the HA API and receives the `telegram_callback` event over its existing HA
  WebSocket connection. Setup: parents (name + Telegram user id) in the add-on options. The approval
  rule lives in one place, tested like the rest.
- **B: a blueprint automation does Telegram** — tk-budget publishes requests on MQTT, an automation sends
  the message and returns the answer on MQTT. More setup, the rule split between add-on and
  automation.
- **C: tk-budget talks to the Telegram bot API with the bot token** — rejected: it would compete with
  HA for the bot's updates and break the existing bot.

**Chosen: A** (human partner's choice).

**Redeem target.** Considered: (a) bonus only raises total time, (b) one account, kid chooses general
or play, (c) two accounts (total and play). The partner chose (b); with the later decision that
non-play time is learning time, (b) became: **redeem always means play time**, and **learning** is its
own request kind that does not touch the account.

**Learning time.** Considered: (A) learning time as an approved amount of minutes, (B) a "clock stops"
switch. Chosen: **A** (amount, via the same request flow; a parent sitting next to the kid simply
approves or books it).

## Decisions (as decided with the human partner)

1. Separate bonus account per kid; never expires; goal: use it in the holidays.
2. All three request kinds need a parent's approval; redeem and learning take effect the same day.
3. Kid requests from their own HA dashboard card on their Android phone (HA companion app), with their own
   HA user. The card cannot change limits; ha-rbac enforces that.
4. Approval by Telegram, parents' identity configured in the add-on options.
5. Telegram buttons: full, ¾, ½, ¼, reject.
6. Several parents: all get the message, the first answer counts, the others see who decided.
7. Rollover: unused weekly **play** rest goes onto the bonus account, not into next week.
8. Only play time and learning time exist; the total limit stays as a guard.
9. Parents can book bonus directly, without a request.
10. **Play time given is always usable:** every play adjustment (the existing "Play +15" / "Play −15"
    buttons and redeemed bonus) changes the total allowance by the same amount, for the week and for
    today. (Changes the 2026-11-16 behaviour, where "Play ±N" touched play limits only and the
    "also applies to total time" switch was never built.) Without this, play time given while the total
    limit is used up could not be used and would roll onto the bonus account.

## Calls I made (change if wrong)

- **Rounding:** partial amounts are rounded to 5 min, at least 5 min; buttons with equal amounts are
  merged (a 10 min request shows `10 / 10→ merged / 5 / 5→ merged`, i.e. `✅ 10`, `✅ 5`, `❌`).
- **Reason text:** required for credit requests, optional for redeem and learning (max 100 chars).
- **One open request per kid.** A new one is refused until the open one is answered, expires or is
  withdrawn by the kid.
- **Expiry:** redeem and learning requests expire at midnight of the day they were made; credit
  requests after 7 days. Expiry edits the Telegram messages to "expired".
- **Request amounts:** 5–240 min in steps of 5. A redeem request above the current balance is refused
  at once (card shows why); at approval time the granted amount is capped at the then-current balance.
- **No hard cap** per day, also not with bonus.
- **Rollover amount:** last week's play rest, capped by the room the total limit left for play:
  `min(play allowance(week) − play used(week), total allowance(week) − play used(week))`, ≥ 0, where
  play allowance = weekly play budget + play adjustments(week) and total allowance = weekly total
  budget + total adjustments(week) + learning given back (see learning effect). The cap equals "the
  play time the kid could still have had by playing instead of learning": learning never costs bonus
  (time spent learning is not subtracted), but play allowance the total limit could never have granted
  (e.g. weekly play limit set above the weekly total limit) does not become bonus. Without an active
  weekly total limit the cap does not apply. No rollover when the weekly play limit was off or paused
  ("off this week") in that week. Rollover is idempotent per kid and week, and catches up after
  tk-budget was down at midnight (only the last completed week; weeks before are not rolled). The
  limits and settings of the rolled week are taken as they were at the end of that week (snapshot them
  at the week change; on catch-up use the stored values).
- **Rollover notice:** one Telegram message to all parents per week and kid, e.g.
  `kid-a: 47 min from week 49 onto the bonus account, balance 172 min` (nothing sent for 0 min).
- **Redeem effect:** like "Play +N" (decision 10): the granted minutes are added to this week's and
  today's play adjustment **and** to this week's and today's total adjustment, and to today's combined
  (PC + phone) allowance.
- **Redeem only with a play limit:** a redeem request is refused at once (card: "play time is not
  limited right now") when neither the daily nor the weekly play limit is active and unpaused; bonus
  would buy nothing.
- **Nightly return:** at the day change, for each kid with bonus redeemed that day, tk-budget computes
  the unused part `min(redeemed today, play rest at the end of the day)` (play rest = the smaller rest
  of the play limits active then; if no play limit is active any more, the full redeemed amount), books
  it back onto the account (kind `return`) and takes it out of this week's play and total adjustments
  again, so it is not returned twice through the rollover and not usable later in the week. Idempotent
  per kid and day; catches up after downtime like the rollover.
- **Learning effect:** raises today's daily total limit, today's combined limit and today's weekly
  total allowance by the granted minutes, **for today only**. The weekly total allowance on day D is
  `budget + total adjustments(week) + learn(D) + Σ over earlier days d of this week of
  min(learn(d), total used(d))`: learning used on an earlier day is given back to the week, so learning
  never costs normal time; unused learning does not carry over. Play limits are unchanged. Learning
  never enters the rollover (only play rest rolls).
- **Parent corner:** per kid a number (minutes), a text (reason) and two buttons "Book bonus" and
  "Deduct bonus" (correction). A deduction may not take the balance below 0.
- **Ledger:** all bookings stored; a sensor "Bonus account" (minutes) with an attribute listing the last
  20 bookings; the parent dashboard shows the last 5 in a markdown card.
- **Kid dashboard:** the add-on option `kid_dashboard: true` makes tk-budget also maintain one dashboard
  per listed kid (`/screen-time-<kid>`), built from template-free cards only. The parent dashboard
  (`/screen-time`) gets the bonus section and the parent corner. Which user sees which dashboard is set
  in ha-rbac, not by tk-budget.
- **Telegram callback data:** `/tkb <request id> <minutes>` or `/tkb <request id> no` (fits Telegram's
  64-byte limit; no `:` or `,`, which HA's `inline_keyboard` string format uses as separators).
  tk-budget ignores callbacks not starting with `/tkb ` (other automations keep working)
  and answers its own callbacks with `telegram_bot.answer_callback_query`.
- **Accepting an answer** requires: callback `user_id` is a configured parent, the request is open, the
  minutes are one of the offered amounts (no value made up in a forged callback).
- **Options:** `parents: [{name, telegram_id}]` (list), `telegram_config_entry_id: str?` (only if more
  than one bot is configured in HA). The parent's Telegram user ids must also be allowed chat ids in
  HA's Telegram integration; the README says so.

## Architecture

### Store (SQLite, new tables)

- `bonus_bookings(id, kid, ts, delta_s, kind, reason, by)` — kind: `credit`, `redeem`, `return`,
  `rollover`, `direct`, `deduct`. Balance = sum of `delta_s` per kid (redeem and deduct are negative).
- `requests(id, kid, kind, minutes, reason, created, expires, state, decided_by, granted_min)` — kind:
  `credit`, `redeem`, `learn`; state: `pending`, `approved`, `rejected`, `expired`, `withdrawn`.
- `request_messages(request_id, chat_id, message_id)` — to edit every parent's message after a decision.
- `learn_grants(kid, day, granted_s)`.
- `rollovers(kid, week, rolled_s)` — idempotency marker and history.
- `returns(kid, day, returned_s)` — idempotency marker for the nightly return.
- `redeems(kid, day, redeemed_s)` — redeemed per day, for the nightly return.

### MQTT entities (discovery, per kid)

Kid's controls (the only entities the kid's ha-rbac role may control):

- `select` **Request kind**: `credit bonus`, `redeem bonus`, `learning time`.
- `number` **Request minutes**: 5–240, step 5.
- `text` **Request reason**: max 100.
- `button` **Send request**, `button` **Withdraw request**.

Read-only for the kid:

- `sensor` **Bonus account** (min; attribute `bookings`: last 20).
- `sensor` **Request** (text: `none`, `pending: redeem 60 min`, `approved: 45 min by <name>`,
  `rejected by <name>`, `expired`, `refused: only 40 min on the account`, ...).
- `sensor` **Learning today** (granted minutes today).
- the existing remaining/percent sensors.

Parent corner (not granted to the kid): `number` **Direct minutes**, `text` **Direct reason**,
`button` **Book bonus**, `button` **Deduct bonus**.

The request controls keep their values (retained state) so the card shows what was entered.

### Telegram flow

1. Kid presses "Send request". tk-budget validates (one open request, amount range, balance for
   redeem, reason for credit), stores the request, sets the "Request" sensor to pending.
2. tk-budget calls `telegram_bot.send_message` for each parent (`target` = the parent's id), text e.g.
   `kid-a would like to redeem 60 min bonus (account: 125 min)\n"Saturday Minecraft with a friend"`, with
   an inline keyboard of the offered amounts and reject. It stores the message ids (if the service
   response returns them; otherwise it falls back to sending a short follow-up message instead of
   editing).
3. A parent presses a button. HA fires `telegram_callback`; tk-budget (subscribed via WebSocket)
   checks the rules above, books, answers the callback, edits all parents' messages to
   `✅ 45 min approved by <name>` / `❌ rejected by <name>`, and updates the kid's sensors.
4. Expiry and withdrawal edit the messages the same way.

tk-budget keeps one long-lived WebSocket connection for events (reconnect with backoff), separate from
the short connections the dashboard keeper uses. Requests made while HA or Telegram is unreachable stay
pending; sending is retried on the next tick.

### Cards and dashboards

- `cards.py` gets a **kid card** style without any template: tiles for remaining total, remaining play
  and bonus account, the "Request" sensor, the request controls and buttons in an entities card, and
  visibility only through `state` conditions. Language as the add-on option `dashboard_language`.
- The parent card (existing styles) gets a bonus row (balance, open request) and the parent corner.
- The dashboard keeper maintains `/screen-time` (parents) and, with `kid_dashboard: true`,
  `/screen-time-<kid>` per listed kid.

### README: ha-rbac guide

Step by step, with placeholders (`<kid-user>`): install Access Control from HACS and let it move HA;
create an HA user for the kid (not admin) and log in on the kid's phone with the companion app;
create a role "Kid" from **Read only**; grant **read** on the kid's tk-budget device and **control** only
on the five request entities; allow only the dashboard `/screen-time-<kid>` in the sidebar; deny
history/logbook panels and settings; assign the role; check: as the kid, search for "limit" (nothing
found), try to open `/screen-time` (refused), send a request (works); look at the Denials tab if a card
stays empty. Note: ha-rbac must stay installed and enabled; it does not cover add-ons or the machine
itself.

## Build order

1. Play adjustments also change total adjustments (decision 10), with tests and a README upgrade note.
2. Store tables, bonus balance, ledger; rollover (with cap) and nightly return in `tick()` with tests
   (incl. catch-up, paused week, play limit above total limit).
3. Learning grants in the limit computation (today-only, give-back for earlier days) with tests.
4. Request entities, validation, request lifecycle (pending/withdraw/expire) with tests.
5. HA event connection and Telegram send/answer/edit through an injectable HA client; approval rules.
6. Parent corner and ledger sensor.
7. Kid card (template-free), kid dashboards, parent card bonus row.
8. Options (`parents`, `telegram_config_entry_id`, `kid_dashboard`), translations, README incl. ha-rbac guide.

## Left to the builder

- Exact entity names and topics (follow the existing `discovery.py` patterns).
- Retry/backoff details, log wording, message wording in en/de (Telegram messages follow
  `dashboard_language`).
- Whether `send_message` returns message ids on the parent's HA version (check at runtime; fall back as
  described).

## Project 2 (later, not part of this design)

Play mode: the kid switches into play mode, which lifts Pi-hole/pfSense filters so browser games
work, and play time counts down while play mode is on even if only the browser runs. Open: what happens
when the kid forgets to leave play mode while learning; process control plus Pi-hole; optional AI
screenshot classification (learning vs. playing) every 2 minutes when no PlayTime process runs.
