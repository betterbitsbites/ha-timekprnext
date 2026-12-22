import pytest

from tk_budget import status
from tk_budget.engine import Limit


def lims(week=None, day=None, combined=None):
    return [Limit(k, r is not None, 7200, r or 0) for k, r in (("week", week), ("day", day), ("combined", combined))]


@pytest.mark.parametrize("args, want_en, want_de", [
    ({}, "unlimited", "unbegrenzt"),
    ({"week": 3000}, "Week", "Woche"),
    ({"week": 3000, "day": 1200}, "Daily limit", "Tageslimit"),
    ({"week": 3000, "day": 1200, "combined": 600}, "PC + phone", "PC + Handy"),
    ({"week": 600, "day": 600}, "Week", "Woche"),  # tie: first in order, as the parents' card
])
def test_limited_by(args, want_en, want_de):
    assert status.limited_by(lims(**args), "en") == want_en
    assert status.limited_by(lims(**args), "de") == want_de


def test_presence_text():
    where = [{"host": "pc1", "state": "active", "kind": "wayland"},
             {"host": "pc2", "state": "locked", "kind": "x11"},
             {"host": "pc3", "state": "none", "kind": "none"}]
    assert status.presence_text(where, "de") == "pc1: aktiv (Wayland) · pc2: gesperrt (X11) · pc3: angemeldet"
    assert status.presence_text(where, "en") == "pc1: active (Wayland) · pc2: locked (X11) · pc3: logged in"
    assert status.presence_text([], "de") == "nirgends angemeldet"


def test_status_limited():
    s = status.status(lims(week=9000, combined=5760), play_limited=False, play_s=0, lang="de")
    assert s == {"status": "96 min heute noch", "status_bound": "begrenzt durch PC + Handy",
                 "status_detail": "begrenzt durch PC + Handy · Playtime läuft nicht · unbegrenzt",
                 "status_play": "Playtime läuft nicht · unbegrenzt"}


def test_status_play_limited_and_rounding():
    s = status.status(lims(day=89), play_limited=True, play_s=2730, lang="en")
    assert s == {"status": "1 min left today", "status_bound": "limited by Daily limit",
                 "status_detail": "limited by Daily limit · Play not running · 46 min",
                 "status_play": "Play not running · 46 min"}


def test_status_unlimited():
    s = status.status(lims(), play_limited=True, play_s=600, lang="de")
    assert s == {"status": "unbegrenzt", "status_bound": "", "status_detail": "Playtime läuft nicht · 10 min",
                 "status_play": "Playtime läuft nicht · 10 min"}


def test_locked_texts():
    assert status.limited_by(lims(week=3000), "de", locked=True) == "Tagesfreigabe"
    s = status.status(lims(week=3000), play_limited=True, play_s=0, lang="de", locked=True)
    assert s == {"status": "wartet auf Tagesfreigabe", "status_bound": "begrenzt durch Tagesfreigabe",
                 "status_detail": "begrenzt durch Tagesfreigabe · Playtime läuft nicht · 0 min",
                 "status_play": "Playtime läuft nicht · 0 min"}
    assert status.status(lims(), True, 0, "en", locked=True)["status"] == "waiting for day unlock"


def test_status_play_running():
    s = status.status(lims(day=3000), play_limited=True, play_s=2940, lang="de", playing="Steam")
    assert s["status_play"] == "🎮 Playtime läuft (Steam) · 49 min"
    assert s["status_detail"] == "begrenzt durch Tageslimit · 🎮 Playtime läuft (Steam) · 49 min"
    assert status.status(lims(), False, 0, "en", playing="Minecraft")["status_play"] == "🎮 Play running (Minecraft) · unlimited"
    assert status.status(lims(), False, 0, "en", playing="none")["status_play"] == "Play not running · unlimited"
