import json
import re
from pathlib import Path

import pytest

from tk_budget import cards

yaml = pytest.importorskip("yaml")
jinja2 = pytest.importorskip("jinja2")

EXAMPLES = Path(__file__).resolve().parents[2] / "docs" / "cards"
ENTITY_RE = re.compile(r"\b(?:sensor|binary_sensor|number|switch|select|button|text)\.[a-z0-9_]+")


def strings(node):
    if isinstance(node, dict):
        for v in node.values():
            yield from strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from strings(v)
    elif isinstance(node, str):
        yield node


def build(style, lang, phone):
    ids = cards.default_ids("kid-a", phone=phone)
    return ids, cards.card("kid-a", ids.get, style, lang)


@pytest.mark.parametrize("style", cards.STYLES)
@pytest.mark.parametrize("lang", cards.LANGS)
@pytest.mark.parametrize("phone", [False, True])
def test_card_uses_only_existing_entities(style, lang, phone):
    ids, c = build(style, lang, phone)
    used = {m for s in strings(c) for m in ENTITY_RE.findall(s)} - {"button.press", "select.select_next"}
    assert used <= set(ids.values())
    assert ("sensor.tk_kid_a_phone_today" in used) == (phone and style == "mushroom")
    assert ("sensor.tk_kid_a_combined_left_pct" in used) == phone


@pytest.mark.parametrize("style", cards.STYLES)
@pytest.mark.parametrize("lang", cards.LANGS)
def test_yaml_round_trip(style, lang):
    _, c = build(style, lang, True)
    assert yaml.safe_load(cards.to_yaml(c)) == c


SCENARIOS = {
    "limited": {"sensor.tk_kid_a_remaining_total": "82", "sensor.tk_kid_a_remaining_play": "45",
                "sensor.tk_kid_a_status": "STATUS-82", "sensor.tk_kid_a_limited_by": "LIMIT-X",
                "sensor.tk_kid_a_presence_text": "PRESENCE-Y", "status_detail": "DETAIL-Z",
                "where": [{"host": "pc1", "state": "active", "playing": "java",
                           "link": "http://homeassistant.local:8199/connect/kid-a/pc1"}]},
    "time up": {"sensor.tk_kid_a_remaining_total": "0", "sensor.tk_kid_a_remaining_play": "0", "where": []},
    "unlimited": {"sensor.tk_kid_a_remaining_total": "unknown", "sensor.tk_kid_a_remaining_play": "unavailable",
                  "sensor.tk_kid_a_limited_by": "unavailable", "sensor.tk_kid_a_status": "unavailable",
                  "where": [{"host": "pc2", "state": "locked", "playing": "", "link": ""}]},
}


@pytest.mark.parametrize("style", cards.PARENT_STYLES)
@pytest.mark.parametrize("lang", cards.LANGS)
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_templates_render(style, lang, scenario):
    _, c = build(style, lang, True)
    sc = SCENARIOS[scenario]

    def states(e):
        return sc.get(e, "on" if e.startswith(("switch.", "select.")) else "17")

    def state_attr(e, a):
        if a == "where":
            return sc["where"]
        if a == "bookings":
            return BOOKINGS
        if a == "status_detail":
            return sc.get("status_detail")
        return 30 if a == "remaining_min" else None

    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    env.globals.update(states=states, state_attr=state_attr, is_state=lambda e, s: states(e) == s)
    out = [env.from_string(s).render() for s in strings(c) if "{{" in s or "{%" in s]
    assert out
    text = "\n".join(out)
    exp = cards.experimental_card("kid-a", cards.default_ids("kid-a").get, style, lang, {"remote_connect": True})
    exp_text = "\n".join(env.from_string(s).render() for s in strings(exp) if "{{" in s or "{%" in s)
    assert "/connect/" not in text
    if scenario == "limited":
        assert "82" in text and "http://homeassistant.local:8199/connect/kid-a/pc1" in exp_text
        assert "LIMIT-X" in text if style == "builtin" else ("STATUS-82" in text and "DETAIL-Z" in text
                                                             and "PRESENCE-Y" in text)
    if scenario != "limited":
        assert "unavailable" not in text and "LIMIT-X" not in text
    if scenario == "unlimited":
        assert cards.T[lang]["unlimited"] in text
    assert "+30" in text and "helped" in text and "−20" in text


BOOKINGS = [{"ts": "2026-11-16T18:02:11", "delta_min": 30, "kind": "credit", "reason": "helped", "by": "Parent A"},
            {"ts": "2026-11-15T10:00:00", "delta_min": -20, "kind": "redeem", "reason": "", "by": "Parent B"}]


@pytest.mark.parametrize("lang", cards.LANGS)
def test_kid_card_has_no_templates(lang):
    _, c = build("kid", lang, True)
    assert not [s for s in strings(c) if "{{" in s or "{%" in s]

    def conditions(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ("conditions", "visibility"):
                    yield from v
                yield from conditions(v)
        elif isinstance(node, list):
            for v in node:
                yield from conditions(v)

    conds = list(conditions(c))
    assert conds and all(x.get("condition") == "state" for x in conds)


def test_kid_card_controls_only_kid_controls():
    from tk_budget import discovery
    ids, c = build("kid", "en", True)
    allowed = {ids[o] for o in discovery.KID_CONTROLS}

    def controlled(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k.endswith("_action") and isinstance(v, dict) and v.get("action") != "more-info":
                    yield from v.get("target", {}).get("entity_id", []) if isinstance(
                        v.get("target", {}).get("entity_id"), list) else [v.get("target", {}).get("entity_id")]
                yield from controlled(v)
        elif isinstance(node, list):
            for v in node:
                yield from controlled(v)

    pressed = set(controlled(c))
    assert pressed and pressed <= allowed
    rows = [r for x in c["cards"] if x.get("type") == "entities" for r in x["entities"]]
    assert {r.get("row", r)["entity"] for r in rows} <= allowed
    tiles = {x.get("entity") for x in strings_cards(c) if x.get("type") == "tile"}
    assert {ids[o] for o in ("remaining_play", "bonus", "learn_today", "request")} <= tiles
    assert all(x.get("tap_action", {"action": "more-info"})["action"] in ("more-info", "none")
               for x in strings_cards(c) if x.get("type") == "tile")


def strings_cards(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from strings_cards(v)
    elif isinstance(node, list):
        for v in node:
            yield from strings_cards(v)


@pytest.mark.parametrize("style", cards.PARENT_STYLES)
@pytest.mark.parametrize("lang", cards.LANGS)
def test_parent_cards_have_bonus_corner(style, lang):
    ids, c = build(style, lang, False)
    used = {m for s in strings(c) for m in ENTITY_RE.findall(s)}
    for obj in ("bonus", "request", "direct_minutes", "direct_reason", "bonus_book", "bonus_deduct",
                "bonus_revoke"):
        assert ids[obj] in used, obj
    nodes = list(strings_cards(c))
    for obj in ("bonus_book", "bonus_deduct", "bonus_revoke"):
        actions = [n["tap_action"] for n in nodes if isinstance(n.get("tap_action"), dict)
                   and n["tap_action"].get("target", {}).get("entity_id") == ids[obj]]
        assert actions and all("confirmation" in a for a in actions), obj


def test_german_mode_labels_and_amber_when_on():
    _, c = build("mushroom", "de", False)
    mode = next(x for x in strings_cards(c) if x.get("entity") == "select.tk_kid_a_week_mode"
                and x.get("type") == "custom:mushroom-template-card")
    env = jinja2.Environment()
    for state, label, color in [("on", "an", "amber"), ("off this week", "diese Woche aus", "grey"), ("off", "aus", "grey")]:
        env.globals.update(states=lambda e, s=state: s, is_state=lambda e, v, s=state: s == v)
        assert env.from_string(mode["secondary"]).render() == label
        assert env.from_string(mode["icon_color"]).render() == color
    assert mode["tap_action"]["perform_action"] == "select.select_next"


def test_missing_entity_raises():
    with pytest.raises(KeyError):
        cards.card("kid-a", {}.get)


def test_ids_from_registry_by_unique_id():
    reg = [
        {"platform": "mqtt", "unique_id": "tk_kid-a_adjust_plus_15", "entity_id": "button.screen_time_kid_a_15_min"},
        {"platform": "mqtt", "unique_id": "tk_kid-a_logout", "entity_id": "button.x", "disabled_by": "user"},
        {"platform": "mqtt", "unique_id": "tk_kid-a_b_logout", "entity_id": "button.other_kid"},
        {"platform": "template", "unique_id": "tk_kid-a_presence", "entity_id": "sensor.y"},
    ]
    assert cards.ids_from_registry("kid-a", reg) == {"adjust_plus_15": "button.screen_time_kid_a_15_min"}


@pytest.mark.parametrize("style", cards.STYLES)
@pytest.mark.parametrize("lang", cards.LANGS)
def test_example_files_are_current(style, lang):
    """docs/cards/ holds the generated cards for the placeholder kid; regenerate with scripts/gen-cards.py."""
    _, c = build(style, lang, True)
    assert (EXAMPLES / f"{style}-{lang}.yaml").read_text() == cards.to_yaml(c)


@pytest.mark.parametrize("lang", cards.LANGS)
@pytest.mark.parametrize("obj", ["remaining_play"])
@pytest.mark.parametrize("state", ["82", "0", "unknown", "unavailable"])
def test_kid_card_limit_tiles_always_show_a_block(lang, obj, state):
    """With or without a limit on, each limit keeps exactly one visible tile in the grid."""
    ids, c = build("kid", lang, True)
    entity = ids[obj]
    grid = next(x for x in c["cards"] if x.get("type") == "grid")

    def visible(tile):
        for cond in tile.get("visibility", []):
            if cond["entity"] != entity:
                continue
            states = cond.get("state", cond.get("state_not"))
            states = states if isinstance(states, list) else [states]
            if (state in states) != ("state" in cond):
                return False
        return True

    shown = [x for x in grid["cards"] if x.get("entity") == entity and visible(x)]
    assert len(shown) == 1
    if state == "unknown":
        assert shown[0].get("hide_state") is True
        assert cards.T[lang]["unlimited"] in shown[0]["name"]


@pytest.mark.parametrize("lang", cards.LANGS)
def test_kid_card_shows_usage_presence_and_bars(lang):
    ids, c = build("kid", lang, True)
    t = cards.T[lang]
    head = c["cards"][0]
    assert head["type"] == "heading"
    badges = [b["entity"] for b in head["badges"]]
    assert badges == [ids["applying"], ids["playing"]]  # no unlabelled "used today" numbers
    nowhere = next(x for x in c["cards"] if x.get("heading") == t["nowhere"])
    assert nowhere["heading_style"] == "subtitle"
    assert nowhere["visibility"] == [{"condition": "state", "entity": ids["presence"], "state": "not logged in"}]
    where = next(x for x in c["cards"] if x.get("entity") == ids["presence_text"])
    assert where["visibility"] == [{"condition": "state", "entity": ids["presence"], "state_not": "not logged in"}]
    bars = [x["card"]["entity"] for g in c["cards"] if g.get("type") == "grid"
            for x in g["cards"] if x.get("type") == "conditional"]
    assert bars == [ids[o] for o in ("week_left_pct", "today_left_pct", "combined_left_pct",
                                     "play_week_left_pct", "play_today_left_pct")]


@pytest.mark.parametrize("lang", cards.LANGS)
def test_kid_card_status_line(lang):
    ids, c = build("kid", lang, True)
    t = cards.T[lang]
    tiles = [x for x in c["cards"] if x.get("entity") == ids["status"]]
    assert [x["visibility"] for x in tiles] == [
        [{"condition": "state", "entity": ids["limited_by"], "state_not": t["unlimited"]}],
        [{"condition": "state", "entity": ids["limited_by"], "state": t["unlimited"]}]]
    assert tiles[0]["state_content"] == ["state", "status_bound", "status_play"]
    assert tiles[1]["state_content"] == ["state", "status_play"]


@pytest.mark.parametrize("style", cards.PARENT_STYLES)
def test_parent_cards_use_ready_made_texts(style):
    ids, c = build(style, "en", True)
    text = "\n".join(strings(c))
    assert "namespace(" not in text  # no more Jinja search for the binding limit
    assert ids["limited_by" if style == "builtin" else "status"] in text


@pytest.mark.parametrize("style", cards.PARENT_STYLES)
def test_parent_cards_have_day_unlock_controls(style):
    ids, c = build(style, "de", True)
    text = json.dumps(c)
    for obj in ("day_unlock", "day_unlock_free_min", "unlock_day", "day_locked", "relock_day"):
        assert ids[obj] in text
    assert "2 Minuten" in text   # the relock confirmation says the kid has 2 minutes to save


@pytest.mark.parametrize("lang", cards.LANGS)
def test_kid_card_hides_time_and_reason_for_day_unlock(lang):
    from tk_budget import discovery
    ids, c = build("kid", lang, True)
    rows = [r for x in c["cards"] if x.get("type") == "entities" for r in x["entities"]]
    unlock = discovery.REQUEST_KIND_LABELS[lang]["unlock"]
    for obj in ("request_minutes", "request_reason"):
        (row,) = [r for r in rows if r.get("row", r).get("entity") == ids[obj]]
        assert row["type"] == "conditional"
        assert row["conditions"] == [{"condition": "state", "entity": ids["request_kind"], "state_not": unlock}]


def _mushroom_sections(c):
    """(subtitle, grid) pairs of the Mushroom card's top level: a title card followed by a grid."""
    top = c["cards"]
    return [(a["subtitle"], b) for a, b in zip(top, top[1:])
            if a.get("type") == "custom:mushroom-title-card" and b.get("type") == "grid"]


@pytest.mark.parametrize("lang", cards.LANGS)
@pytest.mark.parametrize("phone", [False, True])
def test_mushroom_settings_come_in_separate_groups(lang, phone):
    ids, c = build("mushroom", lang, phone)
    t = cards.T[lang]
    sections = _mushroom_sections(c)
    titles = [s for s, _ in sections]
    assert titles[:4] == [t["group_pc"], t["group_play"], t["group_unlock"], t["group_sessions"]]
    grids = {s: g for s, g in sections}
    in_group = lambda group, obj: any(x.get("entity", "").endswith("tk_kid_a_" + obj) for x in grids[t[group]]["cards"])
    assert in_group("group_pc", "weekly_total_budget") and in_group("group_pc", "daily_limit_active")
    assert in_group("group_pc", "combined_limit_active") == phone
    assert in_group("group_play", "weekly_play_budget") and in_group("group_play", "daily_play_active")
    assert in_group("group_unlock", "day_unlock") and in_group("group_unlock", "day_unlock_free_min")
    assert in_group("group_sessions", "time_up_action") and not in_group("group_sessions", "logout")


@pytest.mark.parametrize("lang", cards.LANGS)
def test_mushroom_settings_cards_fill_their_cell(lang):
    """Each switch/mode card is as tall as the number card next to it."""
    _, c = build("mushroom", lang, True)
    t = cards.T[lang]
    groups = [t["group_pc"], t["group_play"], t["group_unlock"], t["group_sessions"]]
    for title, grid in _mushroom_sections(c):
        if title in groups:
            for x in grid["cards"]:
                assert x.get("fill_container") is True, (title, x.get("entity"))


@pytest.mark.parametrize("lang,on,off", [("en", "on", "off"), ("de", "an", "aus")])
def test_mushroom_switches_say_on_off_in_the_card_language(lang, on, off):
    _, c = build("mushroom", lang, False)
    sw = next(x for x in strings_cards(c) if x.get("entity") == "switch.tk_kid_a_daily_limit_active"
              and x.get("type") == "custom:mushroom-template-card")
    env = jinja2.Environment()
    for state, label, color in [("on", on, "amber"), ("off", off, "grey")]:
        env.globals.update(is_state=lambda e, v, s=state: s == v)
        assert env.from_string(sw["secondary"]).render() == label
        assert env.from_string(sw["icon_color"]).render() == color
    assert sw["tap_action"] == {"action": "toggle"}


# --- experimental card ----------------------------------------------------------------------------

ALL_ON = {"remote_connect": True, "end_sessions": True, "screenshot": True, "screenshot_notify_kid": True,
          "window_title": True, "messages": True, "package_manager": True}


def exp(style, lang, **features):
    ids = cards.default_ids("kid-a")
    return cards.experimental_card("kid-a", ids.get, style, lang, features)


@pytest.mark.parametrize("style", cards.PARENT_STYLES)
@pytest.mark.parametrize("lang", cards.LANGS)
def test_main_cards_without_links_and_session_buttons(style, lang):
    _, c = build(style, lang, True)
    text = cards.to_yaml(c)
    assert "end_inactive_sessions" not in text and "tk_kid_a_logout" not in text
    assert "p.link" not in text and cards.T[lang]["connect"] not in text


@pytest.mark.parametrize("style", cards.PARENT_STYLES)
def test_experimental_card_none_when_all_off(style):
    assert exp(style, "en") is None
    assert exp(style, "en", screenshot_notify_kid=True) is None


SHOT_IDS = {"select.tk_kid_a_screenshot_host", "button.tk_kid_a_screenshot", "image.tk_kid_a_screenshot",
            "sensor.tk_kid_a_screenshot_status"}


def test_default_ids_know_the_screenshot_entities():
    assert SHOT_IDS <= set(cards.default_ids("kid-a").values())
    assert cards.default_ids("kid-a")["screenshot_image"] == "image.tk_kid_a_screenshot"


@pytest.mark.parametrize("style", cards.PARENT_STYLES)
@pytest.mark.parametrize("lang", cards.LANGS)
def test_screenshot_part(style, lang):
    c = exp(style, lang, screenshot=True)
    text = cards.to_yaml(c)
    assert all(e in text for e in SHOT_IDS)
    assert "p.link" not in text and "end_inactive_sessions" not in text
    assert "confirmation" not in text  # one press, one picture: no extra question
    pics = [n for n in _nodes(c) if n.get("type") == "picture-entity"]
    assert [p["entity"] for p in pics] == ["image.tk_kid_a_screenshot"]
    assert cards.T[lang]["take_shot"] in text


def test_screenshot_part_needs_its_entities():
    ids = {k: v for k, v in cards.default_ids("kid-a").items() if k != "screenshot_image"}
    assert cards.experimental_card("kid-a", ids.get, "builtin", "en", {"screenshot": True}) is None


def _nodes(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _nodes(v)
    elif isinstance(node, list):
        for v in node:
            yield from _nodes(v)


@pytest.mark.parametrize("style", cards.PARENT_STYLES)
@pytest.mark.parametrize("lang", cards.LANGS)
def test_experimental_card_parts(style, lang):
    t = cards.T[lang]
    links = cards.to_yaml(exp(style, lang, remote_connect=True))
    assert "p.link" in links and "end_inactive_sessions" not in links
    assert t["exp_title"].format(kid="kid-a") in links
    buttons = cards.to_yaml(exp(style, lang, end_sessions=True))
    assert "p.link" not in buttons
    assert "button.tk_kid_a_end_inactive_sessions" in buttons and "button.tk_kid_a_logout" in buttons
    assert t["confirm_logout"].format(kid="kid-a") in buttons
    assert t["confirm_end"].format(kid="kid-a") in buttons


def test_experimental_title_names():
    assert cards.T["en"]["exp_title"].format(kid="kid-a") == "Experimental · kid-a"
    assert cards.T["de"]["exp_title"].format(kid="kid-a") == "Experimentell · kid-a"


@pytest.mark.parametrize("style", cards.PARENT_STYLES)
@pytest.mark.parametrize("lang", cards.LANGS)
def test_experimental_card_uses_only_existing_entities(style, lang):
    ids = cards.default_ids("kid-a")
    c = cards.experimental_card("kid-a", ids.get, style, lang, ALL_ON)
    used = {m for s in strings(c) for m in ENTITY_RE.findall(s)} - {"button.press"}
    assert used and used <= set(ids.values())


def test_experimental_card_without_session_entities_omits_buttons():
    ids = {k: v for k, v in cards.default_ids("kid-a").items() if k not in ("logout", "end_inactive_sessions")}
    assert cards.experimental_card("kid-a", ids.get, "builtin", "en", {"end_sessions": True}) is None
    c = cards.experimental_card("kid-a", ids.get, "mushroom", "en", {"end_sessions": True, "remote_connect": True})
    assert "logout" not in cards.to_yaml(c)


@pytest.mark.parametrize("style", cards.PARENT_STYLES)
@pytest.mark.parametrize("lang", cards.LANGS)
def test_experimental_example_files_are_current(style, lang):
    c = cards.experimental_card("kid-a", cards.default_ids("kid-a").get, style, lang, ALL_ON)
    assert (EXAMPLES / f"experimental-{style}-{lang}.yaml").read_text() == cards.to_yaml(c)


@pytest.mark.parametrize("lang", cards.LANGS)
def test_kid_card_says_left_today_once(lang):
    ids, c = build("kid", lang, True)
    grid = next(x for x in c["cards"] if x.get("type") == "grid")
    assert all(x.get("entity") != ids["remaining_total"] for x in grid["cards"])


@pytest.mark.parametrize("style", cards.STYLES)
@pytest.mark.parametrize("lang", cards.LANGS)
def test_bars_say_what_they_count(style, lang):
    ids, c = build(style, lang, True)
    t = cards.T[lang]
    tiles = [x["card"] for g in c["cards"] if g.get("type") == "grid"
             for x in g["cards"] if x.get("type") == "conditional"]
    icons = {"week_left_pct": "mdi:calendar-week", "today_left_pct": "mdi:timer-sand",
             "combined_left_pct": "mdi:cellphone-link", "play_week_left_pct": "mdi:gamepad-variant",
             "play_today_left_pct": "mdi:gamepad-variant-outline"}
    assert [x["icon"] for x in tiles] == [icons[o] for o in icons]
    assert all(x["name"].endswith(t["min_left"]) for x in tiles)


@pytest.mark.parametrize("lang", cards.LANGS)
def test_builtin_settings_in_sections(lang):
    ids, c = build("builtin", lang, True)
    t = cards.T[lang]
    settings = next(x for x in c["cards"] if x.get("title") == t["settings"])
    labels = [r["label"] for r in settings["entities"] if r.get("type") == "section"]
    assert labels == [t["group_pc"], t["group_play"], t["group_unlock"], t["time_up_action"]]


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


@pytest.mark.parametrize("lang", cards.LANGS)
def test_adjust_buttons_say_pc(lang):
    _, c = build("builtin", lang, False)
    names = [x.get("name") for x in _walk(c) if x.get("type") == "button" and "icon_height" in x]
    assert names[:2] == ["PC +15", "PC −15"]
    _, m = build("mushroom", lang, False)
    contents = [x.get("content") for x in _walk(m) if x.get("type") == "template" and "tap_action" in x]
    assert contents[:2] == ["PC +15", "PC −15"]


@pytest.mark.parametrize("style", cards.STYLES)
@pytest.mark.parametrize("lang", cards.LANGS)
def test_request_shows_only_while_there_is_one(style, lang):
    from tk_budget import bonus
    ids, c = build(style, lang, False)
    none = {"condition": "state", "entity": ids["request"], "state_not": bonus.text(lang, "none")}
    hidden = set()
    for x in _walk(c):
        conds = x.get("visibility", []) + x.get("conditions", [])
        if none in conds:
            inner = x.get("row") or x.get("card") or x
            hidden.add(inner.get("entity"))
    assert ids["request"] in hidden
    if style == "kid":
        assert ids["request_withdraw"] in hidden


@pytest.mark.parametrize("style", cards.PARENT_STYLES)
@pytest.mark.parametrize("lang", cards.LANGS)
def test_parents_cards_show_the_agent_version(style, lang):
    ids, c = build(style, lang, False)
    assert ids["agents"] in json.dumps(c)


def test_kid_card_shows_no_agent_version():
    ids, c = build("kid", "en", False)
    assert ids["agents"] not in json.dumps(c)


def test_bars_show_the_adjustment_after_the_minutes_left():
    for style in ("builtin", "mushroom", "kid"):
        c = cards.card("kid-a", cards.default_ids("kid-a").get, style, "en")
        tiles = [x for x in json.dumps(c).split('"state_content": ')[1:] if x.startswith('"remaining')]
        assert tiles and all(x.startswith('"remaining_text"') for x in tiles), style


@pytest.mark.parametrize("style", ["builtin", "kid"])
@pytest.mark.parametrize("lang", cards.LANGS)
def test_playing_badge_says_play_running(style, lang):
    ids, c = build(style, lang, False)
    t = cards.T[lang]
    badge = next(b for x in c["cards"] if x.get("type") == "heading" for b in x.get("badges", [])
                 if b.get("entity") == ids["playing"])
    assert badge["name"] == t["play_running"] and badge["show_name"] and badge["show_state"]
    assert badge["color"] == "orange"


@pytest.mark.parametrize("lang", cards.LANGS)
def test_builtin_says_whether_play_runs(lang):
    ids, c = build("builtin", lang, False)
    md = next(x["content"] for x in c["cards"] if x.get("type") == "markdown")
    t = cards.T[lang]
    assert t["play_running"] in md and t["play_idle"] in md and ids["playing"] in md


@pytest.mark.parametrize("lang", cards.LANGS)
def test_mushroom_play_chip_says_play_running(lang):
    ids, c = build("mushroom", lang, False)
    chip = next(x["chip"] for x in strings_cards(c) if isinstance(x, dict) and x.get("type") == "conditional"
                and x.get("conditions", [{}])[0].get("entity") == ids["playing"])
    assert chip["content"].startswith(cards.T[lang]["play_running"]) and chip["icon_color"] == "orange"


# --- play time on demand (spec 2026-12-23-play-session-design.md) ----------------------------------

def _buttons_pressing(c):
    return {x["tap_action"]["target"]["entity_id"] for x in strings_cards(c) if isinstance(x, dict)
            and isinstance(x.get("tap_action"), dict) and x["tap_action"].get("action") == "perform-action"
            and x["tap_action"].get("perform_action") == "button.press"}


@pytest.mark.parametrize("style", ["builtin", "mushroom", "kid"])
@pytest.mark.parametrize("lang", cards.LANGS)
def test_cards_have_play_start_stop_and_duration(style, lang):
    ids, c = build(style, lang, False)
    pressed = _buttons_pressing(c)
    assert ids["play_start"] in pressed and ids["play_stop"] in pressed, style
    text = "\n".join(strings(c))
    assert ids["play_duration"] in text and ids["play_session"] in text


def test_app_kid_card_gets_the_play_controls():
    c = cards.card("kid-a", cards.default_ids("kid-a").get, "app_kid", "en")
    assert {"play_start", "play_stop", "play_duration", "play_session"} <= set(c["entities"])


@pytest.mark.parametrize("style", ["builtin", "mushroom", "kid"])
@pytest.mark.parametrize("lang", cards.LANGS)
def test_stop_play_time_asks_first(style, lang):
    ids, c = build(style, lang, False)
    taps = [x["tap_action"] for x in strings_cards(c) if isinstance(x, dict) and isinstance(x.get("tap_action"), dict)
            and x["tap_action"].get("target", {}).get("entity_id") in (ids["play_start"], ids["play_stop"])]
    by = {a["target"]["entity_id"]: a for a in taps}
    assert by[ids["play_stop"]]["confirmation"]["text"] == cards.T[lang]["play_stop_confirm"]
    assert "confirmation" not in by[ids["play_start"]]  # starting ends nothing
