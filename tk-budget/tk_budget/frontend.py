"""The add-on's own dashboard card (card style "App"): tk-budget-card.js, written to Home Assistant's
config folder (www/tk-budget/, served as /local/tk-budget/) and registered as a dashboard resource."""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

log = logging.getLogger(__name__)

CARD = Path(__file__).parent / "web" / "tk-budget-card.js"
CONFIG_ROOT = Path("/homeassistant")  # add-on config.yaml: map homeassistant_config
URL_BASE = "/local/tk-budget/tk-budget-card.js"


def install_card(root: Path = CONFIG_ROOT) -> tuple[str | None, bool]:
    """Write the card if it differs; (its resource URL with a version, whether www/ was new), or
    (None, False) if HA's config folder is not there."""
    if not root.is_dir():
        log.error("card style App: Home Assistant's config folder is not mapped (%s)", root)
        return None, False
    data = CARD.read_bytes()
    www = root / "www"
    fresh = not www.exists()
    dest = www / "tk-budget" / CARD.name
    if not dest.exists() or dest.read_bytes() != data:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(dest)
        log.info("card style App: wrote %s", dest)
    if fresh:
        log.warning("card style App: created %s; restart Home Assistant once so it serves /local", www)
    return f"{URL_BASE}?v={hashlib.sha256(data).hexdigest()[:8]}", fresh
