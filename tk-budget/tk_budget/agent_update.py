"""Remote update of the agents (option experimental.remote_update).

The button "Update agents" asks every online agent whose version differs from the one this add-on
ships with to install this add-on's release from GitHub; the sensor "Agent update" shows, per PC,
the version and the answers (spec: docs/superpowers/specs/2026-12-11-remote-agent-update-design.md).
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Any

from tk_protocol import topics
from tk_protocol.payloads import AgentUpdate, AgentUpdateResult

from . import ADDON_VERSION, AGENT_VERSION
from . import discovery

log = logging.getLogger(__name__)

PRESS_TOPIC = f"{topics.PREFIX}/_budget/agents/update"
STATE_TOPIC = f"{topics.PREFIX}/_budget/agents/update/state"
BUTTON_TOPIC = "homeassistant/button/tk_budget/update_agents/config"
SENSOR_TOPIC = "homeassistant/sensor/tk_budget/agent_update/config"
BUTTON_UNIQUE_ID = "tk_budget_update_agents"
SENSOR_UNIQUE_ID = "tk_budget_agent_update"
MAX_STATE = 255  # HA's limit for a state

T = {
    "en": {"current": "up to date ({v})", "old": "before 0.7.3: run setup-kid-pc.sh", "asked": "asked to update to {v}",
           "started": "installing", "failed": "failed", "skipped": "skipped", "none": "no PC online"},
    "de": {"current": "aktuell ({v})", "old": "vor 0.7.3: setup-kid-pc.sh ausführen",
           "asked": "aufgefordert, auf {v} zu aktualisieren", "started": "installiert", "failed": "fehlgeschlagen",
           "skipped": "übersprungen", "none": "kein PC online"},
}

_DEVICE = {"identifiers": ["tk_budget"], "name": "tk-budget", "manufacturer": "ha-timekprnext",
           "model": "tk-budget add-on"}


def button_payload() -> dict:
    return {"name": "Update agents", "unique_id": BUTTON_UNIQUE_ID,
            "default_entity_id": "button.tk_budget_update_agents", "command_topic": PRESS_TOPIC,
            "payload_press": "PRESS", "icon": "mdi:update", "availability_topic": discovery.STATUS_TOPIC,
            "device": _DEVICE}


def sensor_payload() -> dict:
    return {"name": "Agent update", "unique_id": SENSOR_UNIQUE_ID,
            "default_entity_id": "sensor.tk_budget_agent_update", "state_topic": STATE_TOPIC,
            "value_template": "{{ value_json.summary }}", "json_attributes_topic": STATE_TOPIC,
            "json_attributes_template": "{{ value_json.hosts | tojson }}", "icon": "mdi:package-up",
            "availability_topic": discovery.STATUS_TOPIC, "device": _DEVICE}


class AgentUpdates:
    def __init__(self, bus: Any, lang: str = "en") -> None:
        self._bus = bus
        self._t = T.get(lang, T["en"])
        self._lock = threading.RLock()
        self._versions: dict[str, str | None] = {}
        self._online: set[str] = set()
        self._notes: dict[str, str] = {}  # host -> what happened after the last press

    def start(self, enabled: bool) -> None:
        if not enabled:
            self._bus.publish(BUTTON_TOPIC, "", retain=True)
            self._bus.publish(SENSOR_TOPIC, "", retain=True)
            self._bus.publish(STATE_TOPIC, "", retain=True)
            return
        self._bus.publish(BUTTON_TOPIC, json.dumps(button_payload()), retain=True)
        self._bus.publish(SENSOR_TOPIC, json.dumps(sensor_payload()), retain=True)
        self._bus.subscribe(topics.status("+"), self._on_status)
        self._bus.subscribe(topics.version("+"), self._on_version)
        self._bus.subscribe(f"{topics.PREFIX}/+/update/result", self._on_result, retained=False)
        self._bus.subscribe(PRESS_TOPIC, lambda topic, payload: self.press(), retained=False)
        self._publish()

    def press(self) -> None:
        with self._lock:
            req = AgentUpdate(tag=f"v{ADDON_VERSION}", version=AGENT_VERSION).to_json()
            for host in sorted(self._online):
                v = self._versions.get(host)
                self._notes.pop(host, None)
                if v is None or v == AGENT_VERSION:
                    continue
                self._notes[host] = self._t["asked"].format(v=AGENT_VERSION)
                self._bus.publish(topics.agent_update(host), req, retain=False)
                log.info("asked %s (agent %s) to update to %s", host, v, AGENT_VERSION)
            self._publish()

    def _on_status(self, topic: str, payload: str) -> None:
        host = topics.parse_status_topic(topic)
        if host is None:
            return
        with self._lock:
            if payload == "online":
                self._online.add(host)
            else:
                self._online.discard(host)
            self._publish()

    def _on_version(self, topic: str, payload: str) -> None:
        host = topics.parse_version_topic(topic)
        if host is None:
            return
        with self._lock:
            self._versions[host] = payload.strip()[:32] or None
            if self._versions[host] == AGENT_VERSION:
                self._notes.pop(host, None)
            self._publish()

    def _on_result(self, topic: str, payload: str) -> None:
        host = topics.parse_agent_update_result_topic(topic)
        try:
            res = AgentUpdateResult.from_json(payload)
        except (ValueError, TypeError) as e:
            log.warning("ignoring malformed update result on %s: %s", topic, e)
            return
        if host is None:
            return
        with self._lock:
            note = self._t[res.state]
            self._notes[host] = f"{note}: {res.detail}" if res.detail and res.state != "started" else note
            log.info("update on %s: %s %s", host, res.state, res.detail)
            self._publish()

    def _line(self, host: str) -> str:
        if host in self._notes:
            return self._notes[host]
        v = self._versions.get(host)
        if v is None:
            return self._t["old"]
        if v == AGENT_VERSION:
            return self._t["current"].format(v=v)
        return f"{v} → {AGENT_VERSION}"

    def _publish(self) -> None:
        hosts = {h: self._line(h) for h in sorted(self._online | set(self._notes))}
        summary = " · ".join(f"{h} {line}" for h, line in hosts.items()) or self._t["none"]
        if len(summary) > MAX_STATE:
            summary = summary[:MAX_STATE - 1] + "…"
        self._bus.publish(STATE_TOPIC, json.dumps({"summary": summary, "hosts": hosts}), retain=True)
