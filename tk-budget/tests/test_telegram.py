import json
import queue
import sys
import types

import pytest

from tk_budget import dashboard
from tk_budget.telegram import TelegramWorker

PARENTS = [{"name": "Parent A", "telegram_id": 111}, {"name": "Parent B", "telegram_id": 222}]


class FakeService:
    def __init__(self):
        self.recorded, self.notified, self.callbacks = [], [], []
        self.ids = {}
        self.outbox = queue.Queue()

    def record_message(self, rid, chat_id, message_id):
        self.recorded.append((rid, chat_id, message_id))
        self.ids.setdefault(rid, []).append((chat_id, message_id))

    def mark_notified(self, rid):
        self.notified.append(rid)

    def request_messages(self, rid):
        return self.ids.get(rid, [])

    def on_callback(self, user_id, data):
        self.callbacks.append((user_id, data))
        return "✅ 45 min" if data.startswith("/tkb") else None


class FakeConn:
    def __init__(self, response=None):
        self.calls = []
        self.response = response
        self.closed = False

    def __call__(self, type_, **kw):
        self.calls.append((type_, kw))
        return self.response

    def close(self):
        self.closed = True


def worker(conn, entry=None):
    svc = FakeService()
    return svc, TelegramWorker(svc, lambda: conn, PARENTS, entry)


SEND = {"op": "send", "request_id": 7, "text": "kid-a would like …",
        "buttons": [("✅ 60", "/tkb 7 60"), ("✅ 30", "/tkb 7 30"), ("❌", "/tkb 7 no")]}


def test_send_message_payload():
    conn = FakeConn({"response": {"chats": [{"chat_id": 111, "message_id": 5001},
                                            {"chat_id": 222, "message_id": 5002}]}})
    svc, w = worker(conn)
    w.send_once(SEND)
    (type_, kw), = conn.calls
    assert type_ == "call_service" and kw["domain"] == "telegram_bot" and kw["service"] == "send_message"
    assert kw["return_response"] is True
    data = kw["service_data"]
    assert data["chat_id"] == [111, 222] and data["message"] == SEND["text"]
    assert data["inline_keyboard"] == ["✅ 60:/tkb 7 60, ✅ 30:/tkb 7 30, ❌:/tkb 7 no"]
    assert "config_entry_id" not in data
    assert svc.recorded == [(7, 111, 5001), (7, 222, 5002)] and svc.notified == [7] and conn.closed


def test_config_entry_id_passed():
    conn = FakeConn({})
    svc, w = worker(conn, entry="abc123")
    w.send_once(SEND)
    assert conn.calls[0][1]["service_data"]["config_entry_id"] == "abc123"
    assert svc.notified == [7]                           # sent, even without message ids


def test_edit_uses_recorded_ids():
    conn = FakeConn()
    svc, w = worker(conn)
    svc.ids[7] = [(111, 5001), (222, 5002)]
    w.send_once({"op": "edit", "request_id": 7, "text": "✅ 45 min approved by Parent A"})
    assert [kw["service"] for _, kw in conn.calls] == ["edit_message", "edit_message"]
    assert conn.calls[0][1]["service_data"] == {"chat_id": 111, "message_id": 5001,
                                                "message": "✅ 45 min approved by Parent A", "inline_keyboard": [],
                                                "parse_mode": "plain_text"}


def test_edit_without_ids_sends_new_message():
    conn = FakeConn()
    svc, w = worker(conn)
    w.send_once({"op": "edit", "request_id": 7, "text": "⌛ expired"})
    (_, kw), = conn.calls
    assert kw["service"] == "send_message" and kw["service_data"]["chat_id"] == [111, 222]
    assert "inline_keyboard" not in kw["service_data"]


def test_info_message():
    conn = FakeConn()
    svc, w = worker(conn)
    w.send_once({"op": "info", "text": "kid-a: 47 min …"})
    assert conn.calls[0][1]["service_data"] == {"message": "kid-a: 47 min …", "chat_id": [111, 222],
                                                "parse_mode": "plain_text"}


def test_event_answered():
    conn = FakeConn()
    svc, w = worker(conn)
    w.handle_event({"event_type": "telegram_callback",
                    "data": {"id": "cb1", "user_id": 111, "chat_id": 111, "data": "/tkb 7 45"}})
    assert svc.callbacks == [(111, "/tkb 7 45")]
    (_, kw), = conn.calls
    assert kw["service"] == "answer_callback_query"
    assert kw["service_data"] == {"callback_query_id": "cb1", "message": "✅ 45 min"}


def test_foreign_event_not_answered():
    conn = FakeConn()
    svc, w = worker(conn)
    w.handle_event({"data": {"id": "cb2", "user_id": 111, "data": "/garage"}})
    assert conn.calls == []


def test_failed_send_is_requeued():
    class Boom(FakeConn):
        def __call__(self, type_, **kw):
            raise OSError("HA down")

    svc, w = worker(Boom())
    w.outbox.put(dict(SEND))
    assert w.drain_once() is False
    assert w.outbox.get_nowait()["request_id"] == 7 and svc.notified == []


# --- HaWebSocket event subscription --------------------------------------------------------------

class FakeSocket:
    def __init__(self, replies):
        self.replies = [json.dumps(r) for r in replies]
        self.sent = []

    def recv(self):
        return self.replies.pop(0)

    def send(self, s):
        self.sent.append(json.loads(s))

    def close(self):
        pass


def test_ws_subscribe_and_next_event(monkeypatch):
    sock = FakeSocket([{"type": "auth_required"}, {"type": "auth_ok"},
                       {"id": 1, "type": "result", "success": True, "result": None},
                       {"id": 1, "type": "event", "event": {"event_type": "telegram_callback", "data": {"id": "x"}}}])
    monkeypatch.setitem(sys.modules, "websocket", types.SimpleNamespace(
        create_connection=lambda url, timeout: sock, WebSocketTimeoutException=TimeoutError))
    ws = dashboard.HaWebSocket("tok")
    ws.subscribe("telegram_callback")
    assert sock.sent[1] == {"id": 1, "type": "subscribe_events", "event_type": "telegram_callback"}
    assert ws.next_event() == {"event_type": "telegram_callback", "data": {"id": "x"}}


def test_ws_next_event_timeout_returns_none(monkeypatch):
    class Quiet(FakeSocket):
        def recv(self):
            if self.replies:
                return self.replies.pop(0)
            raise TimeoutError

    sock = Quiet([{"type": "auth_required"}, {"type": "auth_ok"}])
    monkeypatch.setitem(sys.modules, "websocket", types.SimpleNamespace(
        create_connection=lambda url, timeout: sock, WebSocketTimeoutException=TimeoutError))
    assert dashboard.HaWebSocket("tok").next_event() is None


# --- final review fixes --------------------------------------------------------------------------

def test_plain_text_parse_mode_everywhere():
    conn = FakeConn({})
    svc, w = worker(conn)
    svc.ids[7] = [(111, 5001)]
    w.send_once(SEND)
    w.send_once({"op": "edit", "request_id": 7, "text": "x_y"})
    w.send_once({"op": "info", "text": "kid_a: *"})
    assert all(kw["service_data"]["parse_mode"] == "plain_text" for _, kw in conn.calls)


def test_send_without_response_support_falls_back():
    class NoResponse(FakeConn):
        def __call__(self, type_, **kw):
            self.calls.append((type_, kw))
            if kw.get("return_response"):
                raise dashboard.HaError("Service does not support responses. Remove return_response from request.")
            return None

    conn = NoResponse()
    svc, w = worker(conn)
    w.send_once(SEND)
    assert [kw.get("return_response", False) for _, kw in conn.calls] == [True, False]
    assert svc.notified == [7] and svc.recorded == []


def test_partial_edit_resumes_with_the_rest():
    class FailOnce(FakeConn):
        failed = False

        def __call__(self, type_, **kw):
            self.calls.append((type_, kw))
            if kw["service_data"].get("chat_id") == 222 and not self.failed:
                self.failed = True
                raise OSError("HA restarting")

    conn = FailOnce()
    svc, w = worker(conn)
    svc.ids[7] = [(111, 5001), (222, 5002)]
    w.outbox.put({"op": "edit", "request_id": 7, "text": "done"})
    assert w.drain_once() is False
    conn.calls.clear()
    assert w.drain_once() is True
    assert [kw["service_data"]["chat_id"] for _, kw in conn.calls] == [222]


def test_message_not_modified_counts_as_done():
    class NotModified(FakeConn):
        def __call__(self, type_, **kw):
            self.calls.append((type_, kw))
            raise dashboard.HaError("Bad Request: message is not modified")

    svc, w = worker(NotModified())
    svc.ids[7] = [(111, 5001)]
    w.outbox.put({"op": "edit", "request_id": 7, "text": "done"})
    assert w.drain_once() is True


def test_gives_up_after_max_tries(caplog):
    class Boom(FakeConn):
        def __call__(self, type_, **kw):
            raise dashboard.HaError("Bad Request: chat not found")

    svc, w = worker(Boom())
    w.outbox.put({"op": "info", "text": "x"})
    results = [w.drain_once() for _ in range(10)]
    assert results.count(False) == 5 and results[5:] == [None] * 5
    assert "giving up" in caplog.text


def test_edit_can_keep_one_button():
    conn = FakeConn()
    svc, w = worker(conn)
    svc.ids[7] = [(111, 5001)]
    w.send_once({"op": "edit", "request_id": 7, "text": "done", "buttons": [("↩️ Revoke", "/tkb 7 undo")]})
    assert conn.calls[0][1]["service_data"]["inline_keyboard"] == ["↩️ Revoke:/tkb 7 undo"]
