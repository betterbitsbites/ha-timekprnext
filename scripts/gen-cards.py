#!/usr/bin/env python3
"""Regenerate docs/cards/ (example dashboard cards for the placeholder kid) from tk_budget.cards."""
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "tk-budget"), str(root / "tk-budget" / "vendor")]
from tk_budget import cards  # noqa: E402

out = root / "docs" / "cards"
out.mkdir(parents=True, exist_ok=True)
ids = cards.default_ids("kid-a", phone=True)
for style in cards.STYLES:
    for lang in cards.LANGS:
        (out / f"{style}-{lang}.yaml").write_text(cards.to_yaml(cards.card("kid-a", ids.get, style, lang)))
        print(f"wrote docs/cards/{style}-{lang}.yaml")
# the card for the add-on option section "experimental", with every switch on
all_on = {"remote_connect": True, "end_sessions": True, "screenshot": True, "screenshot_notify_kid": True,
          "window_title": True, "messages": True, "package_manager": True}
for style in cards.PARENT_STYLES:
    for lang in cards.LANGS:
        c = cards.experimental_card("kid-a", ids.get, style, lang, all_on)
        (out / f"experimental-{style}-{lang}.yaml").write_text(cards.to_yaml(c))
        print(f"wrote docs/cards/experimental-{style}-{lang}.yaml")
