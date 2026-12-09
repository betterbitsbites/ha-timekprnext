#!/usr/bin/env python3
"""Regenerate docs/images/ (the README's feature pictures) as SVG, stdlib only.

Placeholder names only (kid-a, pc1, Parent A). Icons are drawn, not emoji, so they look the same
everywhere.
"""
from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).resolve().parents[1] / "docs" / "images"
FONT = "Inter, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"

BG, PANEL, LINE = "#0b1220", "#131c2e", "#24324a"
TEXT, MUTED, DIM = "#f1f5f9", "#94a3b8", "#64748b"
BLUE, TEAL, PURPLE, AMBER, GREEN, RED = "#38bdf8", "#2dd4bf", "#a78bfa", "#fbbf24", "#4ade80", "#f87171"


def t(x, y, s, size=15, fill=TEXT, weight=400, anchor="start", extra=""):
    return (f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}" {extra}>{escape(s)}</text>')


def rect(x, y, w, h, fill, r=10, stroke=None, extra=""):
    s = f' stroke="{stroke}" stroke-width="1.5"' if stroke else ""
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"{s} {extra}/>'


def bar(x, y, w, frac, color, h=12):
    return rect(x, y, w, h, LINE, r=h / 2) + rect(x, y, max(h, w * frac), h, color, r=h / 2)


def check(x, y, color="#0b1220", s=1.0):
    return (f'<path d="M{x} {y + 5 * s} l{4 * s} {4 * s} l{8 * s} {-9 * s}" fill="none" stroke="{color}" '
            f'stroke-width="{2.4 * s}" stroke-linecap="round" stroke-linejoin="round"/>')


def cross(x, y, color, s=1.0):
    return (f'<path d="M{x} {y} l{9 * s} {9 * s} M{x + 9 * s} {y} l{-9 * s} {9 * s}" stroke="{color}" '
            f'stroke-width="{2.4 * s}" stroke-linecap="round"/>')


def monitor(x, y, label, color=BLUE, w=74):
    h = w * 0.62
    return (rect(x, y, w, h, PANEL, r=6, stroke=color) +
            rect(x + 6, y + 6, w - 12, h - 12, "#0f2236", r=3) +
            f'<path d="M{x + w / 2 - 10} {y + h + 10} h20 M{x + w / 2} {y + h} v10" stroke="{color}" '
            f'stroke-width="2.5" stroke-linecap="round"/>' +
            t(x + w / 2, y + h / 2 + 5, label, 13, color, 600, "middle"))


def lock(x, y, color, open_=False, s=1.0):
    shackle = (f'M{x + 6 * s} {y + 14 * s} v-5 a{8 * s} {8 * s} 0 0 1 {16 * s} 0' + ("" if not open_ else f' v-4')
               if not open_ else f'M{x + 6 * s} {y + 14 * s} v-5 a{8 * s} {8 * s} 0 0 1 {16 * s} 0 v-3')
    if open_:
        shackle = f'M{x + 6 * s} {y + 14 * s} v-7 a{8 * s} {8 * s} 0 0 1 {16 * s} -2'
    return (f'<path d="{shackle}" fill="none" stroke="{color}" stroke-width="{3 * s}" stroke-linecap="round"/>' +
            rect(x, y + 13 * s, 28 * s, 22 * s, color, r=4 * s) +
            f'<circle cx="{x + 14 * s}" cy="{y + 23 * s}" r="{3 * s}" fill="{BG}"/>')


def svg(w, h, body, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'role="img" aria-label="{escape(title)}">\n<title>{escape(title)}</title>\n'
            f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0" stop-color="#0d1a2f"/><stop offset="1" stop-color="{BG}"/></linearGradient></defs>\n'
            f'{rect(0.75, 0.75, w - 1.5, h - 1.5, "url(#g)", r=18, stroke=LINE)}\n{body}\n</svg>\n')


def tile(title, lines, art, accent):
    body = [f'<rect x="36" y="34" width="34" height="5" rx="2.5" fill="{accent}"/>',
            t(36, 72, title, 26, TEXT, 700)]
    for i, line in enumerate(lines):
        body.append(t(36, 102 + i * 22, line, 15.5, MUTED))
    body.append(art)
    return svg(600, 400, "\n".join(body), title)


# --- tiles ----------------------------------------------------------------------------------------

def shared_budget():
    a = []
    for i, (name, mins) in enumerate((("pc1", "62 min"), ("pc2", "41 min"), ("pc3", "15 min"))):
        x = 52 + i * 104
        a.append(monitor(x, 196, name))
        a.append(t(x + 37, 274, mins, 12.5, DIM, 400, "middle"))
        a.append(f'<path d="M{x + 37} 284 C{x + 37} 312, 300 300, 420 318" fill="none" stroke="{BLUE}" '
                 f'stroke-opacity="0.45" stroke-width="2" stroke-dasharray="4 5"/>')
    a.append(rect(372, 190, 196, 172, PANEL, r=14, stroke=LINE))
    a.append(t(392, 222, "kid-a · this week", 13.5, MUTED, 600))
    a.append(t(392, 266, "482", 40, TEXT, 800) + t(470, 266, "min left", 15, MUTED))
    a.append(bar(392, 286, 156, 482 / 600, BLUE, h=14))
    a.append(t(392, 326, "Weekly budget 600 min", 12.5, DIM))
    a.append(t(392, 346, "enforced by Timekpr-nExT", 12.5, DIM))
    return tile("One budget, every PC",
                ["Usage on all Linux PCs adds up to one weekly",
                 "budget per kid; each PC enforces what is left."], "\n".join(a), BLUE)


def play_and_computer():
    a = [rect(36, 178, 528, 188, PANEL, r=14, stroke=LINE)]
    rows = [("Playtime", "games, launchers", PURPLE, 45, 120, "45 min left"),
            ("Computer time", "school, chat, everything else", TEAL, 130, 180, "2 h 10 min left"),
            ("PC + phone", "with Google Family Link", AMBER, 95, 240, "95 min left")]
    for i, (name, sub, color, left, of, label) in enumerate(rows):
        y = 214 + i * 54
        a.append(f'<circle cx="64" cy="{y - 5}" r="6" fill="{color}"/>')
        a.append(t(80, y, name, 16, TEXT, 650) + t(80, y + 18, sub, 12.5, DIM))
        a.append(bar(290, y - 12, 120, left / of, color, h=12))
        a.append(t(540, y - 1, label, 13.5, TEXT, 600, "end"))
    return tile("Playtime and computer time",
                ["Separate limits for gaming and for the rest,",
                 "per week and per day, phone time on top."], "\n".join(a), PURPLE)


def telegram():
    a = [rect(150, 160, 300, 226, "#0e1726", r=22, stroke=LINE)]
    # open request
    a.append(rect(168, 178, 264, 66, "#1b2a42", r=12))
    a.append(t(182, 200, "kid-a would like: Raise", 13.5, TEXT))
    a.append(t(182, 218, "computer time now, 60 min", 13.5, TEXT))
    a.append(t(182, 236, "“school project”", 12.5, MUTED))
    for i, m in enumerate(("60", "45", "30", "15")):
        x = 168 + i * 54
        a.append(rect(x, 252, 48, 30, "#1f3b2c", r=8))
        a.append(check(x + 8, 261, GREEN, 0.9) + t(x + 34, 272, m, 13, TEXT, 700, "middle"))
    a.append(rect(384, 252, 48, 30, "#3b1f24", r=8) + cross(404, 262, RED, 0.9))
    # settled request
    a.append(rect(168, 294, 264, 76, "#1b2a42", r=12, extra='opacity="0.85"'))
    a.append(t(182, 316, "kid-a would like: Redeem", 13, MUTED))
    a.append(t(182, 334, "playtime reserve now, 30 min", 13, MUTED))
    a.append(check(182, 344, GREEN, 0.8) + t(198, 355, "30 min approved by Parent A", 12.5, TEXT, 600))
    a.append(f'<path d="M182 364 h236" stroke="{DIM}" stroke-width="2"/>')
    a.append(t(470, 214, "full, ¾, ½, ¼", 13, MUTED) + t(470, 234, "or reject", 13, MUTED))
    a.append(t(470, 330, "first answer", 13, MUTED) + t(470, 350, "counts", 13, MUTED))
    a.append(t(36, 214, "any parent", 13, MUTED, 400) + t(36, 234, "one tap", 13, MUTED))
    a.append(t(36, 330, "revocable", 13, MUTED) + t(36, 350, "until midnight", 13, MUTED))
    return tile("Ask the parents in Telegram",
                ["Kids ask from their own card, parents decide",
                 "in your Home Assistant Telegram bot."], "\n".join(a), GREEN)


def reserve():
    a = []
    days = [("Mo", .9), ("Tu", .7), ("We", 1.0), ("Th", .55), ("Fr", .8), ("Sa", .6), ("Su", .4)]
    a.append(rect(36, 178, 300, 188, PANEL, r=14, stroke=LINE))
    a.append(t(56, 204, "Playtime this week", 13.5, MUTED, 600))
    for i, (d, f) in enumerate(days):
        x, h = 60 + i * 38, 112
        a.append(rect(x, 226, 22, h, LINE, r=5))
        a.append(rect(x, 226 + h * (1 - f), 22, h * f, PURPLE, r=5))
        a.append(t(x + 11, 356, d, 11.5, DIM, 400, "middle"))
    a.append(f'<path d="M340 272 C370 272, 372 272, 398 272" stroke="{AMBER}" stroke-width="3" fill="none" '
             f'stroke-linecap="round"/><path d="M392 264 l10 8 l-10 8" fill="none" stroke="{AMBER}" '
             f'stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>')
    a.append(t(369, 258, "Mon", 11.5, AMBER, 600, "middle"))
    a.append(rect(412, 178, 152, 188, PANEL, r=14, stroke=AMBER))
    a.append(f'<path d="M448 226 h80 l-6 70 a10 10 0 0 1 -10 9 h-48 a10 10 0 0 1 -10 -9 z" fill="#3a2d10" '
             f'stroke="{AMBER}" stroke-width="2"/>')
    a.append(rect(440, 216, 96, 12, AMBER, r=5))
    a.append(t(488, 272, "170", 24, TEXT, 800, "middle") + t(488, 290, "min", 12, MUTED, 400, "middle"))
    a.append(t(488, 332, "Playtime reserve", 13, AMBER, 650, "middle"))
    a.append(t(488, 350, "never expires", 12, DIM, 400, "middle"))
    return tile("Playtime reserve",
                ["Unused weekly playtime is saved, not carried",
                 "over: redeemable later, with your approval."], "\n".join(a), AMBER)


def day_unlock():
    a = [rect(36, 178, 528, 188, PANEL, r=14, stroke=LINE)]
    a.append(f'<path d="M108 300 H492" stroke="{LINE}" stroke-width="4" stroke-linecap="round"/>')
    steps = [(108, "07:42", "first login", "on pc1", BLUE),
             (300, "07:42", "parents asked", "in Telegram", AMBER),
             (492, "07:50", "day unlocked", "by Parent A", GREEN)]
    for x, time_, a1, a2, c in steps:
        a.append(f'<circle cx="{x}" cy="300" r="9" fill="{c}"/>')
        a.append(t(x, 330, a1, 14, TEXT, 650, "middle") + t(x, 348, a2, 12.5, DIM, 400, "middle"))
        a.append(t(x, 280, time_, 12.5, MUTED, 400, "middle"))
    a.append(lock(94, 204, AMBER, s=1.0))
    a.append(t(134, 222, "5 free minutes", 15, TEXT, 650) + t(134, 241, "no games yet", 12.5, DIM))
    a.append(lock(470, 204, GREEN, open_=True, s=1.0))
    a.append(t(460, 222, "everything as usual", 15, TEXT, 650, "end") + t(460, 241, "until midnight", 12.5, DIM, 400, "end"))
    return tile("Day unlock (optional)",
                ["Each day starts with a few free minutes; games",
                 "wait until a parent unlocks the day."], "\n".join(a), AMBER)


def dashboards():
    a = [rect(36, 168, 318, 204, PANEL, r=14, stroke=LINE)]
    a.append(t(54, 194, "Screen time kid-a", 14, MUTED, 650))
    a.append(t(54, 236, "82 min left today", 24, TEXT, 800))
    a.append(t(54, 258, "limited by Week · Play 45 min", 12.5, DIM))
    for i, (n, f, c) in enumerate((("Week", .62, BLUE), ("Today", .4, TEAL), ("Play today", .3, PURPLE))):
        y = 282 + i * 26
        a.append(t(54, y + 10, n, 12, MUTED) + bar(140, y, 196, f, c, h=10))
    a.append(rect(372, 168, 192, 96, PANEL, r=14, stroke=LINE))
    a.append(f'<circle cx="394" cy="198" r="5" fill="{GREEN}"/>' + t(406, 203, "pc1: active (Wayland)", 12.5, TEXT))
    a.append(rect(392, 218, 152, 30, "#12324a", r=8) + t(468, 238, "playing: Minecraft", 13, BLUE, 650, "middle"))
    a.append(rect(372, 276, 192, 96, PANEL, r=14, stroke=LINE))
    a.append(t(390, 302, "Kid’s own card", 13.5, TEXT, 650))
    a.append(t(390, 322, "no templates,", 12.5, DIM) + t(390, 340, "works with ha-rbac", 12.5, DIM))
    a.append(rect(390, 350, 156, 6, LINE, r=3) + rect(390, 350, 78, 6, TEAL, r=3) +
             f'<circle cx="468" cy="353" r="7" fill="{TEXT}"/>')
    return tile("Made for Home Assistant",
                ["Dashboards kept current by the add-on, a safe",
                 "card for the kid, where the kid is logged in."], "\n".join(a), BLUE)


def hero():
    w, h = 1200, 380
    a = [t(64, 118, "ha-timekprnext", 54, TEXT, 800),
         t(66, 162, "Screen time for Linux PCs, run from Home Assistant", 22, MUTED, 500)]
    chips = [("One budget per kid", BLUE), ("Playtime & computer time", PURPLE), ("Telegram approvals", GREEN),
             ("Playtime reserve", AMBER), ("Day unlock", AMBER), ("Family Link phone time", TEAL)]
    x, y = 66, 206
    for label, c in chips:
        cw = 26 + len(label) * 8.1
        if x + cw > 680:
            x, y = 66, y + 44
        a.append(rect(x, y, cw, 32, PANEL, r=16, stroke=c) + t(x + cw / 2, y + 21, label, 13.5, TEXT, 600, "middle"))
        x += cw + 10
    a.append(t(66, 338, "Timekpr-nExT on Ubuntu, Debian, Fedora, Arch · MQTT · Home Assistant add-on", 14, DIM))
    # hub
    cx, cy = 930, 190
    for px, py, lab in ((720, 92, "pc1"), (720, 262, "pc2")):
        a.append(f'<path d="M{px + 74} {py + 23} L{cx - 62} {cy}" stroke="{BLUE}" stroke-opacity="0.5" '
                 f'stroke-width="2" stroke-dasharray="5 6"/>')
        a.append(monitor(px, py, lab, BLUE, w=74))
    a.append(f'<path d="M{cx + 62} {cy} L1074 110" stroke="{GREEN}" stroke-opacity="0.5" stroke-width="2" '
             f'stroke-dasharray="5 6"/><path d="M{cx + 62} {cy} L1074 270" stroke="{AMBER}" '
             f'stroke-opacity="0.5" stroke-width="2" stroke-dasharray="5 6"/>')
    a.append(f'<circle cx="{cx}" cy="{cy}" r="66" fill="{PANEL}" stroke="{BLUE}" stroke-width="2"/>')
    a.append(t(cx, cy - 6, "tk-budget", 19, TEXT, 750, "middle") + t(cx, cy + 16, "HA add-on", 13, MUTED, 400, "middle"))
    # phone with telegram bubble
    a.append(rect(1074, 64, 76, 128, PANEL, r=14, stroke=GREEN))
    a.append(rect(1084, 86, 56, 26, "#1b2a42", r=6) + rect(1084, 118, 26, 18, "#1f3b2c", r=5) +
             rect(1114, 118, 26, 18, "#3b1f24", r=5) + check(1090, 121, GREEN, 0.6) + cross(1123, 123, RED, 0.6))
    a.append(t(1112, 178, "parents", 11.5, MUTED, 400, "middle"))
    # kid card
    a.append(rect(1074, 226, 76, 110, PANEL, r=14, stroke=AMBER))
    a.append(t(1112, 256, "82", 20, TEXT, 800, "middle") + t(1112, 272, "min left", 10.5, MUTED, 400, "middle"))
    a.append(rect(1086, 286, 52, 6, LINE, r=3) + rect(1086, 286, 30, 6, PURPLE, r=3))
    a.append(t(1112, 320, "kid", 11.5, MUTED, 400, "middle"))
    return svg(w, h, "\n".join(a), "ha-timekprnext: screen time for Linux PCs, run from Home Assistant")


FILES = {
    "hero.svg": hero,
    "feature-shared-budget.svg": shared_budget,
    "feature-playtime-computer-time.svg": play_and_computer,
    "feature-telegram.svg": telegram,
    "feature-playtime-reserve.svg": reserve,
    "feature-day-unlock.svg": day_unlock,
    "feature-dashboards.svg": dashboards,
}

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in FILES.items():
        (OUT / name).write_text(fn())
        print(f"wrote docs/images/{name}")
