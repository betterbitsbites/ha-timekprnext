"""PlayTime activities set from Home Assistant (spec 2026-12-14-game-masks-design.md).

HA sends the activities it wants (timekpr's `mask[name];...`) and every mask it manages for the kid.
The kid's own activities (masks HA does not manage) are kept, in their order; then come the wanted ones.
"""

from __future__ import annotations


def _entries(value: str) -> list[str]:
    return [e.strip() for e in value.split(";") if e.strip()]


def _mask(entry: str) -> str:
    if entry.endswith("]") and "[" in entry:
        return entry[:entry.rindex("[")]
    return entry


def merge_activities(current: str, wanted: str, known: str) -> str:
    """The activities timekpr should have; `current` unchanged if nothing differs."""
    want = _entries(wanted)
    managed = set(_entries(known)) | {_mask(e) for e in want}
    merged = [e for e in _entries(current) if _mask(e) not in managed] + want
    return current if merged == _entries(current) else ";".join(merged)
