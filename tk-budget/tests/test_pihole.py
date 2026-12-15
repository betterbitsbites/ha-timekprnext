"""Pi-hole v6 API client for the game lock: put a client into a group or take it out."""

import pytest

from tk_budget.pihole import PiHole, PiHoleError, base_url


class FakePiHole:
    """Answers like Pi-hole v6's REST API; records every request."""

    def __init__(self, clients=None, groups=None, password="pw"):
        self.password = password
        self.groups = groups if groups is not None else [{"id": 0, "name": "Default"}, {"id": 7, "name": "block-games"}]
        self.clients = clients if clients is not None else [
            {"id": 1, "client": "192.168.1.96", "name": "pc1.lan", "comment": "pc1", "groups": [0]},
            {"id": 2, "client": "pc2.lan", "name": None, "comment": "", "groups": [0, 7]}]
        self.requests = []
        self.put_status = 200
        self.logged_out = 0

    def __call__(self, method, url, body, headers):
        path = url.split("/api", 1)[1]
        self.requests.append((method, path, body, headers.get("X-FTL-SID")))
        if path == "/auth" and method == "POST":
            if body != {"password": self.password}:
                return 401, {"error": {"key": "unauthorized"}}
            return 200, {"session": {"valid": True, "sid": "SID"}}
        if path == "/auth" and method == "DELETE":
            self.logged_out += 1
            return 204, {}
        if self.password and headers.get("X-FTL-SID") != "SID":
            return 401, {}
        if path == "/groups":
            return 200, {"groups": self.groups}
        if path == "/clients" and method == "GET":
            return 200, {"clients": self.clients}
        if path.startswith("/clients/") and method == "PUT":
            if self.put_status != 200:
                return self.put_status, {"error": {"key": "forbidden"}}
            ident = path.split("/clients/", 1)[1]
            for c in self.clients:
                if c["client"] == ident.replace("%2F", "/"):
                    c["groups"], c["comment"] = body["groups"], body["comment"]
            return 200, {"clients": []}
        return 404, {}


def ph(fake, url="http://pi.hole/admin/"):
    return PiHole(url, fake.password, request=fake)


def test_base_url():
    assert base_url("http://pi.hole") == "http://pi.hole"
    assert base_url(" http://pi.hole/admin/ ") == "http://pi.hole"
    assert base_url("https://10.0.0.2:8443/") == "https://10.0.0.2:8443"
    assert base_url("pi.hole") == "http://pi.hole"


def test_adds_group_by_ip_hostname_or_comment_and_keeps_the_rest():
    for name in ("192.168.1.96", "PC1.lan", "pc1"):
        fake = FakePiHole()
        assert ph(fake).set_group(name, "block-games", True) == ["192.168.1.96"]
        assert fake.clients[0]["groups"] == [0, 7] and fake.clients[0]["comment"] == "pc1"
        assert ("PUT", "/clients/192.168.1.96", {"comment": "pc1", "groups": [0, 7]}, "SID") in fake.requests
        assert fake.logged_out == 1


def test_removes_group_and_skips_a_client_already_right():
    fake = FakePiHole()
    assert ph(fake).set_group("pc2.lan", "Block-Games", False) == ["pc2.lan"]
    assert fake.clients[1]["groups"] == [0]
    fake = FakePiHole()
    assert ph(fake).set_group("pc2.lan", "block-games", True) == ["pc2.lan"]
    assert not any(m == "PUT" for m, *_ in fake.requests)          # already in the group


def test_every_matching_client_gets_it():
    fake = FakePiHole(clients=[
        {"client": "192.168.1.96", "name": "pc1.lan", "comment": "", "groups": [0]},
        {"client": "192.168.22.96", "name": "pc1.lan", "comment": "", "groups": [0]}])
    assert ph(fake).set_group("pc1.lan", "block-games", True) == ["192.168.1.96", "192.168.22.96"]


def test_unknown_client_or_group_says_what_exists():
    fake = FakePiHole()
    with pytest.raises(PiHoleError, match=r"^client 'pc9' not in Pi-hole; similar: pc1, pc1.lan, pc2.lan \(2 clients\)$"):
        ph(fake).set_group("pc9", "block-games", True)
    with pytest.raises(PiHoleError, match=r"group 'games' not in Pi-hole \(known: Default, block-games\)"):
        ph(fake).set_group("pc1", "games", True)
    assert fake.logged_out == 2                                       # logged out also after an error


def test_wrong_password_and_missing_sudo():
    fake = FakePiHole()
    with pytest.raises(PiHoleError, match="password"):
        PiHole("http://pi.hole", "wrong", request=fake).set_group("pc1", "block-games", True)
    fake.put_status = 403
    with pytest.raises(PiHoleError, match=r"refused the change of '192.168.1.96' \(status 403\)"):
        ph(fake).set_group("pc1", "block-games", True)


def test_without_password_no_login():
    fake = FakePiHole(password="")
    assert ph(fake).set_group("pc1", "block-games", True) == ["192.168.1.96"]
    assert not any(p == "/auth" for _, p, *_ in fake.requests)


def test_urllib_request_over_http():
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from tk_budget.pihole import urllib_request

    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_PUT(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, self.headers.get("X-FTL-SID"), body))
            self.send_response(403 if body.get("deny") else 200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok": true}')

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib_request(verify_tls=False)
        url = f"http://127.0.0.1:{srv.server_port}/api/clients/a%2Fb"
        assert req("PUT", url, {"groups": [1]}, {"X-FTL-SID": "S"}) == (200, {"ok": True})
        assert req("PUT", url, {"deny": True}, {}) == (403, {"ok": True})        # HTTP errors are answers
        assert seen[0] == ("/api/clients/a%2Fb", "S", {"groups": [1]})
    finally:
        srv.shutdown()
        srv.server_close()
    with pytest.raises(PiHoleError, match="not reachable"):
        urllib_request(False)("GET", f"http://127.0.0.1:{srv.server_port}/api/groups", None, {})


def test_unknown_client_names_only_a_few_similar_ones():
    clients = [{"client": f"192.168.1.{i}", "name": f"other-{i}.lan", "comment": f"device {i}", "groups": [0]}
               for i in range(40)]
    clients.append({"client": "192.168.1.96", "name": "kid-a-desktop.lan", "comment": "kid-a-desktop", "groups": [0]})
    fake = FakePiHole(clients=clients)
    with pytest.raises(PiHoleError) as e:
        ph(fake).set_group("kid-a.lan", "block-games", True)
    msg = str(e.value)
    assert "similar: kid-a-desktop, kid-a-desktop.lan" in msg and "(41 clients)" in msg
    assert len(msg.split("similar: ")[1].split(" (")[0].split(", ")) <= 5
    with pytest.raises(PiHoleError, match=r"no similar name \(41 clients\)"):
        ph(fake).set_group("zzzzzzzzzzzz", "block-games", True)


def test_choices_for_the_settings_page():
    fake = FakePiHole()
    c = ph(fake).choices()
    assert c["groups"] == ["Default", "block-games"]
    assert c["clients"] == [{"client": "192.168.1.96", "label": "192.168.1.96 · pc1.lan · pc1"},
                            {"client": "pc2.lan", "label": "pc2.lan"}]
    assert fake.logged_out == 1
