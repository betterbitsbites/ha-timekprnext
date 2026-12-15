# Message to the kid (design)

Approved 2026-12-15: "dann belassen wir es bei der kritischen Meldung. ohne Rückkanal/Bestätigen. Rein zur Information und mit geringer Verlässlichkeit. Baue es in Experimental".

## Intent

Parents send a short text from the parents' dashboard; it pops up on the kid's desktop, e.g. "Dinner in 10 minutes". It is for information only: whether it was seen is not reported back.

## Approaches considered

- **Critical notification** (`notify-send -u critical`). Chosen. It stays until clicked away on most desktops, and it shows over many fullscreen games. It fails silently without a notification daemon, in gamescope, and with "Do not disturb".
- **Dialog window with OK** (`kdialog`/`zenity`) plus a read receipt. Dropped. The window usually opens behind a fullscreen game, and parents did not want the round trip.

## Design

- **Option `experimental.messages`**, off by default. Off means no entities, and the add-on sends nothing.
- **Entities on the parents' device:**
  - text "Message" (max. 255 characters, kept until changed);
  - button "Send message";
  - sensor "Message status": `sent to pc1, pc2 · 17:40`, `not logged in · 17:40`, or `empty message`.
- **Transport:** `Action(op="message", ts, title, text)` on the kid's existing action topic, not retained.
  - Agents ignore actions older than 2 minutes, as before.
  - Agents before 0.22.16 reject the unknown op with a warning.
- **Agent:** shows the message in the kid's graphical session: `notify-send -u critical -a "Screen time" <title> <text>`, as the kid, like the screenshot notification. It sends nothing back.
- **Status:** the add-on fills in "sent to" from the PCs where the kid is logged in (Presence). It is not a delivery receipt.
- **Title:** "Message from your parents" / "Nachricht von deinen Eltern", in the add-on's dashboard language.

## Non-goals

- A read receipt.
- A dialog window.
- Delivering later to a kid who is not logged in.
