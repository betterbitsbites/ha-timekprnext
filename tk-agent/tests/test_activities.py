"""Merging the PlayTime activities HA wants into the kid's timekpr activities."""

from tk_agent.activities import merge_activities


def test_own_masks_kept_known_ones_replaced_by_wanted():
    current = ".*mygame.*[Mine];.*java.*[Minecraft];.*/sober[Roblox]"
    assert merge_activities(current, ".*/sober[Roblox];.*/gamescope[gamescope]", ".*java.*;.*/sober;.*/gamescope") \
        == ".*mygame.*[Mine];.*/sober[Roblox];.*/gamescope[gamescope]"


def test_wanted_mask_already_there_under_another_name_is_replaced():
    assert merge_activities(".*/sober[My Roblox]", ".*/sober[Roblox]", ".*/sober") == ".*/sober[Roblox]"


def test_everything_off_removes_known_only():
    assert merge_activities(".*java.*[Minecraft];foo", "", ".*java.*") == "foo"


def test_nothing_to_do_returns_current_unchanged():
    current = "foo[Foo];.*/sober[Roblox]"
    assert merge_activities(current, ".*/sober[Roblox]", ".*/sober") == current


def test_spaces_and_empty_entries_ignored():
    assert merge_activities(" foo ; ;", ".*/sober[Roblox]", ".*/sober") == "foo;.*/sober[Roblox]"
