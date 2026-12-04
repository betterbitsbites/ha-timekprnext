import re
from pathlib import Path

import pytest

from tk_budget import cards

yaml = pytest.importorskip("yaml")
jinja2 = pytest.importorskip("jinja2")

EXAMPLES = Path(__file__).resolve().parents[2] / "docs" / "cards"
ENTITY_RE = re.compile(r"\b(?:sensor|binary_sensor|number|switch|select|button)\.[a-z0-9_]+")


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
                "where": [{"host": "pc1", "state": "active", "playing": "java",
                           "link": "http://homeassistant.local:8199/connect/kid-a/pc1"}]},
    "time up": {"sensor.tk_kid_a_remaining_total": "0", "sensor.tk_kid_a_remaining_play": "0", "where": []},
    "unlimited": {"sensor.tk_kid_a_remaining_total": "unknown", "sensor.tk_kid_a_remaining_play": "unavailable",
                  "where": [{"host": "pc2", "state": "locked", "playing": "", "link": ""}]},
}


@pytest.mark.parametrize("style", cards.STYLES)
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
        return 30 if a == "remaining_min" else None

    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    env.globals.update(states=states, state_attr=state_attr, is_state=lambda e, s: states(e) == s)
    out = [env.from_string(s).render() for s in strings(c) if "{{" in s or "{%" in s]
    assert out
    text = "\n".join(out)
    if scenario == "limited":
        assert "82" in text and "http://homeassistant.local:8199/connect/kid-a/pc1" in text
    if scenario == "unlimited":
        assert cards.T[lang]["unlimited"] in text


def test_german_mode_labels_and_amber_when_on():
    _, c = build("mushroom", "de", False)
    grid = c["cards"][-1]["cards"]
    mode = next(x for x in grid if x.get("entity") == "select.tk_kid_a_week_mode")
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
