"""MQTT topic names. All topics live under the `timekpr/` prefix."""

PREFIX = "timekpr"


def usage(host: str, kid: str) -> str:
    return f"{PREFIX}/{host}/{kid}/usage"


def remaining(kid: str) -> str:
    return f"{PREFIX}/{kid}/remaining"


def settings(kid: str) -> str:
    return f"{PREFIX}/{kid}/settings"


def status(host: str) -> str:
    return f"{PREFIX}/{host}/status"


def version(host: str) -> str:
    """The agent's version on that host (retained, published at start and reconnect)."""
    return f"{PREFIX}/{host}/version"


def parse_version_topic(topic: str) -> str | None:
    """Return the host of a version topic, else None."""
    parts = topic.split("/")
    if len(parts) != 3 or parts[0] != PREFIX or parts[2] != "version" or not parts[1]:
        return None
    return parts[1]


def agent_update(host: str) -> str:
    """The add-on asks the agent on that host to update itself (never retained)."""
    return f"{PREFIX}/{host}/update"


def agent_update_result(host: str) -> str:
    """The agent's answer to an update request (never retained)."""
    return f"{PREFIX}/{host}/update/result"


def parse_agent_update_result_topic(topic: str) -> str | None:
    """Return the host of an update result topic, else None."""
    parts = topic.split("/")
    if len(parts) != 4 or parts[0] != PREFIX or parts[2:] != ["update", "result"] or not parts[1]:
        return None
    return parts[1]


def event(host: str, kid: str) -> str:
    return f"{PREFIX}/{host}/{kid}/event"


def cmd(kid: str) -> str:
    return f"{PREFIX}/{kid}/cmd"


def sessions(host: str, kid: str) -> str:
    return f"{PREFIX}/{host}/{kid}/sessions"


def action(kid: str) -> str:
    return f"{PREFIX}/{kid}/action"


def applied(host: str, kid: str) -> str:
    return f"{PREFIX}/{host}/{kid}/applied"


def parse_applied_topic(topic: str) -> tuple[str, str] | None:
    """Return (host, kid) for an applied topic, else None."""
    parts = topic.split("/")
    if len(parts) != 4 or parts[0] != PREFIX or parts[3] != "applied":
        return None
    if not parts[1] or not parts[2]:
        return None
    return parts[1], parts[2]


def parse_sessions_topic(topic: str) -> tuple[str, str] | None:
    """Return (host, kid) for a sessions topic, else None."""
    parts = topic.split("/")
    if len(parts) != 4 or parts[0] != PREFIX or parts[3] != "sessions":
        return None
    if not parts[1] or not parts[2]:
        return None
    return parts[1], parts[2]


def parse_status_topic(topic: str) -> str | None:
    """Return the host of a client status topic; None for `_budget` or malformed."""
    parts = topic.split("/")
    if len(parts) != 3 or parts[0] != PREFIX or parts[2] != "status":
        return None
    if not parts[1] or parts[1] == "_budget":
        return None
    return parts[1]


def parse_usage_topic(topic: str) -> tuple[str, str] | None:
    """Return (host, kid) for a usage topic, else None."""
    parts = topic.split("/")
    if len(parts) != 4 or parts[0] != PREFIX or parts[3] != "usage":
        return None
    if not parts[1] or not parts[2]:
        return None
    return parts[1], parts[2]


def screenshot_take(host: str, kid: str) -> str:
    """Request for one screenshot of the kid's screen on that host (never retained)."""
    return f"{PREFIX}/{host}/{kid}/screenshot/take"


def screenshot(host: str, kid: str) -> str:
    """The agent's answer to a screenshot request (never retained)."""
    return f"{PREFIX}/{host}/{kid}/screenshot"


def screenshot_image(kid: str) -> str:
    """The picture for HA's image entity, base64 (never retained)."""
    return f"{PREFIX}/{kid}/screenshot/image"


def screenshot_status(kid: str) -> str:
    return f"{PREFIX}/{kid}/screenshot/status"


def parse_screenshot_topic(topic: str) -> tuple[str, str] | None:
    """Return (host, kid) for a screenshot result topic, else None."""
    parts = topic.split("/")
    if len(parts) != 4 or parts[0] != PREFIX or parts[3] != "screenshot":
        return None
    if not parts[1] or not parts[2]:
        return None
    return parts[1], parts[2]


def unmatched(host: str, kid: str) -> str:
    """Game-like programs of the kid that run while no PlayTime activity runs (not retained)."""
    return f"{PREFIX}/{host}/{kid}/unmatched"


def parse_unmatched_topic(topic: str) -> tuple[str, str] | None:
    """Return (host, kid) for an unmatched topic, else None."""
    parts = topic.split("/")
    if len(parts) != 4 or parts[0] != PREFIX or parts[3] != "unmatched" or not parts[1] or not parts[2]:
        return None
    return parts[1], parts[2]
