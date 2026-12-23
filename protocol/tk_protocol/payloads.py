"""JSON payloads exchanged over MQTT. `from_json` raises ValueError on anything malformed."""

from __future__ import annotations

import dataclasses
import json
import re
import typing
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:  # typing.Self is Python 3.11+; Ubuntu 22.04 ships 3.10
    from typing import Self

EventType = Literal["time_low", "time_up", "login", "logout"]
CmdOp = Literal["adjust_total", "adjust_play", "end_inactive", "logout", "screenshot", "message"]
ActionOp = Literal["end_inactive", "logout", "message", "play_start", "play_stop"]
UpdateState = Literal["started", "failed", "skipped"]
_TAG_RE = re.compile(r"v\d+\.\d+\.\d+")
_VERSION_RE = re.compile(r"\d+\.\d+\.\d+")
ScreenshotReason = Literal["", "no_session", "locked", "unsupported_desktop", "tool_missing", "failed"]


class _Payload:
    def to_json(self) -> str:
        return json.dumps(dataclasses.asdict(self), sort_keys=True)  # type: ignore[call-overload]

    @classmethod
    def from_json(cls, s: str) -> Self:
        try:
            data = json.loads(s)
        except (TypeError, json.JSONDecodeError) as e:
            raise ValueError(f"invalid JSON: {e}") from None
        if not isinstance(data, dict):
            raise ValueError("payload must be a JSON object")
        hints = typing.get_type_hints(cls)
        kwargs: dict[str, Any] = {}
        for f in dataclasses.fields(cls):  # type: ignore[arg-type]
            if f.name not in data:
                if f.default is not dataclasses.MISSING:
                    continue  # optional field, added later: keep the dataclass default
                raise ValueError(f"missing field {f.name!r}")
            kwargs[f.name] = _check(f.name, hints[f.name], data[f.name],
                                    allow_empty=f.default == "")
        return cls(**kwargs)


def _check(name: str, tp: Any, value: Any, allow_empty: bool = False) -> Any:
    if typing.get_origin(tp) is Literal:
        if value not in typing.get_args(tp):
            raise ValueError(f"{name}: {value!r} not one of {typing.get_args(tp)}")
        return value
    if tp is bool:
        if not isinstance(value, bool):
            raise ValueError(f"{name}: expected bool")
        return value
    if tp is int:
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"{name}: expected int")
        return value
    if tp is str:
        if not isinstance(value, str) or not (value or allow_empty):
            raise ValueError(f"{name}: expected {'a' if allow_empty else 'non-empty'} string")
        return value
    raise TypeError(f"unsupported field type {tp!r}")


def _non_negative(**fields: int) -> None:
    for name, v in fields.items():
        if v < 0:
            raise ValueError(f"{name} must be >= 0")


@dataclass(frozen=True)
class Usage(_Payload):
    """Cumulative usage of one kid on one host: this ISO week and this day."""

    week: str
    total_s: int
    day: str
    total_day_s: int
    play_s: int = 0
    play_day_s: int = 0

    def __post_init__(self) -> None:
        _non_negative(total_s=self.total_s, total_day_s=self.total_day_s,
                      play_s=self.play_s, play_day_s=self.play_day_s)


@dataclass(frozen=True)
class Remaining(_Payload):
    """Shared remaining time of one kid. `limited` false: no limit, `total_s` is 0 and ignored.
    Payloads from before the field existed parse as limited (fail closed)."""

    week: str
    total_s: int
    limited: bool = True
    play_s: int = 0
    play_limited: bool = False
    rev: int = 0

    def __post_init__(self) -> None:
        _non_negative(total_s=self.total_s, play_s=self.play_s, rev=self.rev)


@dataclass(frozen=True)
class Settings(_Payload):
    """Per-kid settings for the agents. play_activities: the PlayTime activities HA wants (timekpr's
    `mask[name];...`); play_known: every mask HA manages for this kid (`;`-separated). An empty
    play_known means HA does not manage the activities (add-ons before 0.22.11)."""

    time_up_action: str
    rev: int = 0
    play_activities: str = ""
    play_known: str = ""
    window_title: bool = False  # read the kid's active window (add-on option experimental.window_title)
    # package management with a GUI tool (option experimental.package_manager): the parents' switch,
    # and its end in epoch seconds (0 = no end); the agent enforces the end itself
    packages: bool = False
    packages_until: int = 0

    def __post_init__(self) -> None:
        _non_negative(rev=self.rev, packages_until=self.packages_until)


@dataclass(frozen=True)
class Applied(_Payload):
    """Ack from a client: the settings/remaining revision it has applied."""

    rev: int

    def __post_init__(self) -> None:
        _non_negative(rev=self.rev)


@dataclass(frozen=True)
class Event(_Payload):
    type: EventType
    ts: str


@dataclass(frozen=True)
class Cmd(_Payload):
    op: CmdOp
    minutes: int = 0


@dataclass(frozen=True)
class Sessions(_Payload):
    """Sessions of one kid on one host: `count` open, `locked` of them locked. `playing`: the
    PlayTime activities running now, comma-separated ("" if none or unknown). `window`/`window_app`:
    title and program of the kid's active window ("" if not read or unknown)."""

    count: int
    locked: int
    state: Literal["active", "locked", "away", "none"] = "none"
    kind: Literal["wayland", "x11", "tty", "none"] = "none"
    connect: str = ""
    playing: str = ""
    window: str = ""
    window_app: str = ""
    # the kid's package management on this PC: "on" / "off", "missing" (not set up with
    # setup-kid-pc.sh --packages), "" (agent before 0.22.17)
    packages: str = ""

    def __post_init__(self) -> None:
        _non_negative(count=self.count, locked=self.locked)
        if self.locked > self.count:
            raise ValueError("locked must be <= count")


@dataclass(frozen=True)
class Action(_Payload):
    """An action on the kid's sessions on every PC. op "message": show `title`/`text` as a critical
    desktop notification (add-on option experimental.messages; nothing is reported back).
    op "play_start": run play time for `seconds` without a game, at the PC where the kid is active;
    op "play_stop": end that and every game of the kid (spec 2026-12-23-play-session-design.md)."""

    op: ActionOp
    ts: str
    title: str = ""
    text: str = ""
    seconds: int = 0

    def __post_init__(self) -> None:
        _non_negative(seconds=self.seconds)


@dataclass(frozen=True)
class Screenshot(_Payload):
    """A parent asks for one screenshot; `notify` is the text the kid sees ("" = no notification)."""

    ts: str
    notify: str = ""


@dataclass(frozen=True)
class ScreenshotResult(_Payload):
    """The agent's answer: `image` is a base64 JPEG when `ok`, else `reason` says why not."""

    ts: str
    ok: bool
    reason: ScreenshotReason = ""
    image: str = ""


@dataclass(frozen=True)
class AgentUpdate(_Payload):
    """Install release `tag` (the add-on's, e.g. `v0.22.6`), which ships agent `version`."""

    tag: str
    version: str

    def __post_init__(self) -> None:
        if not _TAG_RE.fullmatch(self.tag):
            raise ValueError(f"tag must look like v1.2.3, not {self.tag!r}")
        if not _VERSION_RE.fullmatch(self.version):
            raise ValueError(f"version must look like 1.2.3, not {self.version!r}")


@dataclass(frozen=True)
class AgentUpdateResult(_Payload):
    """The agent's answer to an AgentUpdate: started (installing now), failed or skipped, and why."""

    tag: str
    state: UpdateState
    detail: str = ""


MAX_PROGRAMS = 20
MAX_EXE = 512
MAX_NAME = 120


def _clean(s: str, cap: int) -> str:
    return "".join(c for c in s if c.isprintable() and c != "\t")[:cap]


def encode_programs(items: list[tuple[str, str]]) -> str:
    """One line `exe<TAB>name` per program; control characters dropped, capped like `decode_programs`."""
    return "\n".join(f"{_clean(e, MAX_EXE)}\t{_clean(n, MAX_NAME)}" for e, n in items[:MAX_PROGRAMS])


def decode_programs(s: str) -> list[tuple[str, str]]:
    """The (exe, name) list of an `Unmatched.programs` field; lines without a tab are skipped."""
    out = []
    for line in s.split("\n"):
        fields = line.split("\t")
        if len(fields) < 2:
            continue
        out.append((_clean(fields[0], MAX_EXE), _clean(fields[1], MAX_NAME)))
        if len(out) == MAX_PROGRAMS:
            break
    return out


@dataclass(frozen=True)
class Unmatched(_Payload):
    """Game-like programs of a kid on one host while no PlayTime activity runs (`encode_programs`)."""

    programs: str = ""
