"""Telegram through Home Assistant's own `telegram_bot` integration (spec: approach A).

The worker sends what BudgetService puts into its outbox (request messages with approval buttons,
edits after a decision, rollover notices) and feeds `telegram_callback` events back into
`BudgetService.on_callback`. It never talks to the Telegram API itself, so the parent's existing bot
keeps working.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Any, Callable

log = logging.getLogger(__name__)

RETRY_S = 30
MAX_TRIES = 5  # then the item is dropped with an error in the log
BACKOFF_MIN_S, BACKOFF_MAX_S = 5, 60


class TelegramWorker:
    def __init__(self, service: Any, connect: Callable[[], Any], parents: list[dict],
                 config_entry_id: str | None = None) -> None:
        self._service = service
        self._connect = connect
        self._targets = [int(p["telegram_id"]) for p in parents]
        self._entry = config_entry_id
        self.outbox = service.outbox

    # --- outgoing ---------------------------------------------------------------------------------

    def _call(self, service: str, data: dict, response: bool = False) -> Any:
        if service in ("send_message", "edit_message"):
            data = {**data, "parse_mode": "plain_text"}  # kid names and reasons may hold _ or *
        if self._entry:
            data = {**data, "config_entry_id": self._entry}
        ws = self._connect()
        try:
            kw: dict = {"domain": "telegram_bot", "service": service, "service_data": data}
            if response:
                kw["return_response"] = True
            return ws("call_service", **kw)
        finally:
            ws.close()

    def send_once(self, item: dict) -> None:
        op = item["op"]
        if op == "send":
            data = {"message": item["text"], "chat_id": self._targets, "inline_keyboard": _keyboard(item)}
            try:
                result = self._call("send_message", data, response=True)
            except Exception as e:
                if "response" not in str(e).lower():
                    raise
                result = self._call("send_message", data)  # HA without service responses: no message ids
            for chat_id, message_id in _message_ids(result):
                self._service.record_message(item["request_id"], chat_id, message_id)
            self._service.mark_notified(item["request_id"])
        elif op == "edit":
            if "left" not in item:
                item["left"] = [list(x) for x in self._service.request_messages(item["request_id"])]
                if not item["left"]:  # message ids unknown (older HA): say it in a new message instead
                    self._call("send_message", {"message": item["text"], "chat_id": self._targets})
            while item["left"]:  # on a failure the item keeps only the messages still to edit
                chat_id, message_id = item["left"][0]
                try:
                    self._call("edit_message", {"chat_id": chat_id, "message_id": message_id,
                                                "message": item["text"], "inline_keyboard": _keyboard(item)})
                except Exception as e:
                    if "not modified" not in str(e).lower():  # already edited by an earlier try
                        raise
                item["left"].pop(0)
        elif op == "info":
            self._call("send_message", {"message": item["text"], "chat_id": self._targets})

    def drain_once(self, block: bool = False) -> bool | None:
        """Send one queued item: True sent, False failed (requeued), None nothing queued."""
        try:
            item = self.outbox.get(block=block)
        except queue.Empty:
            return None
        try:
            self.send_once(item)
            return True
        except Exception as e:
            item["tries"] = item.get("tries", 0) + 1
            if item["tries"] >= MAX_TRIES:
                log.error("Telegram send failed %s times, giving up: %s (%s)", item["tries"], e, item.get("text"))
            else:
                log.warning("Telegram send failed, retrying in %ss: %s", RETRY_S, e)
                self.outbox.put(item)
            return False

    # --- incoming ---------------------------------------------------------------------------------

    def handle_event(self, event: dict) -> None:
        data = event.get("data") or {}
        answer = self._service.on_callback(data.get("user_id"), data.get("data"))
        if answer is None:
            return
        try:
            self._call("answer_callback_query", {"callback_query_id": data.get("id"), "message": answer})
        except Exception as e:  # the decision is booked; only the toast in Telegram is missing
            log.warning("could not answer Telegram callback: %s", e)

    # --- threads ----------------------------------------------------------------------------------

    def start(self) -> None:
        threading.Thread(target=self._send_loop, name="telegram-send", daemon=True).start()
        threading.Thread(target=self._listen_loop, name="telegram-events", daemon=True).start()

    def _send_loop(self) -> None:
        while True:
            if self.drain_once(block=True) is False:
                time.sleep(RETRY_S)

    def _listen_loop(self) -> None:
        backoff = BACKOFF_MIN_S
        while True:
            ws = None
            try:
                ws = self._connect()
                ws.subscribe("telegram_callback")
                log.info("listening for Telegram answers")
                backoff = BACKOFF_MIN_S
                while True:
                    event = ws.next_event()
                    if event is not None:
                        self.handle_event(event)
            except Exception as e:
                log.warning("Telegram event connection lost (%s); reconnecting in %ss", e, backoff)
            finally:
                if ws is not None:
                    try:
                        ws.close()
                    except Exception:
                        pass
            time.sleep(backoff)
            backoff = min(BACKOFF_MAX_S, backoff * 2)


def _keyboard(item: dict) -> list[str]:
    """HA's inline_keyboard string form: one row "Label:/data, Label:/data"; [] removes all buttons."""
    buttons = item.get("buttons") or []
    return [", ".join(f"{label}:{data}" for label, data in buttons)] if buttons else []


def _message_ids(result: object) -> list[tuple[int, int]]:
    """(chat_id, message_id) pairs anywhere in a `call_service` result with `return_response`."""
    out: list[tuple[int, int]] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if "chat_id" in node and "message_id" in node:
                try:
                    out.append((int(node["chat_id"]), int(node["message_id"])))
                except (TypeError, ValueError):
                    pass
                return
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(result)
    return out
