#!/usr/bin/env python3
"""Regenerate docs/images/screenshots/ from a throwaway Home Assistant.

Starts Mosquitto and Home Assistant in Docker, runs tk-budget from this checkout against them,
simulates two PCs reporting for kid-a, creates the add-on's dashboards with tk-budget's own
DashboardKeeper and screenshots them with Chromium. Everything is removed afterwards.

    uv run --with paho-mqtt --with websocket-client --with requests --with playwright \\
        scripts/readme-screenshots.py [--lang en|de] [--keep]

Needs: docker, ImageMagick (`magick`), Chromium (CHROMIUM=/path, default /usr/bin/chromium),
network access for the images and Mushroom. Ports 18123 and 18830 must be free.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import date
from pathlib import Path

import requests
import websocket

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tk-budget"), str(ROOT / "tk-budget" / "vendor")]
from tk_budget import frontend  # noqa: E402
from tk_budget.dashboard import DashboardKeeper, HaWebSocket  # noqa: E402
from tk_protocol import topics  # noqa: E402
from tk_protocol.clock import day_key, week_key  # noqa: E402
from tk_protocol.payloads import Applied, Sessions, Usage  # noqa: E402

HA, HA_PORT, MQTT_PORT = "http://localhost:18123", 18123, 18830
NET, HA_C, MQ_C = "tk-shots", "tk-shots-ha", "tk-shots-mqtt"
KID = "kid-a"
MUSHROOM = "https://github.com/piitaya/lovelace-mushroom/releases/latest/download/mushroom.js"
OUT = ROOT / "docs" / "images" / "screenshots"
HA_CONFIG = """default_config:
homeassistant:
  name: Home
  unit_system: metric
  time_zone: Europe/Berlin
  country: DE
  currency: EUR
  latitude: 52.5
  longitude: 13.4
  elevation: 30
"""


def sh(*cmd: str, check: bool = True) -> str:
    return subprocess.run(cmd, check=check, capture_output=True, text=True).stdout.strip()


def say(msg: str) -> None:
    print(f"screenshots: {msg}", flush=True)


# --- containers -----------------------------------------------------------------------------------

def start_containers(tmp: Path) -> str:
    """Start both; the card style App's resource URL."""
    sh("docker", "network", "create", NET, check=False)
    (tmp / "mosquitto.conf").write_text("listener 1883\nallow_anonymous true\n")
    sh("docker", "create", "--name", MQ_C, "--network", NET, "-p", f"{MQTT_PORT}:1883", "eclipse-mosquitto:2")
    sh("docker", "cp", str(tmp / "mosquitto.conf"), f"{MQ_C}:/mosquitto/config/mosquitto.conf")
    sh("docker", "start", MQ_C)
    (tmp / "configuration.yaml").write_text(HA_CONFIG)
    urllib.request.urlretrieve(MUSHROOM, tmp / "mushroom.js")
    (tmp / "www").mkdir()
    (tmp / "www" / "mushroom.js").write_bytes((tmp / "mushroom.js").read_bytes())
    card_url, _ = frontend.install_card(tmp)  # www/tk-budget/tk-budget-card.js, as the add-on does
    sh("docker", "create", "--name", HA_C, "--network", NET, "-p", f"{HA_PORT}:8123", "-e", "TZ=Europe/Berlin",
       "ghcr.io/home-assistant/home-assistant:stable")
    sh("docker", "cp", str(tmp / "configuration.yaml"), f"{HA_C}:/config/configuration.yaml")
    sh("docker", "cp", str(tmp / "www"), f"{HA_C}:/config/www")
    sh("docker", "start", HA_C)
    return card_url


def stop_containers() -> None:
    for c in (HA_C, MQ_C):
        sh("docker", "rm", "-f", c, check=False)
    sh("docker", "network", "rm", NET, check=False)


# --- Home Assistant -------------------------------------------------------------------------------

def wait_for(url: str, headers: dict | None = None, tries: int = 180) -> None:
    for _ in range(tries):
        try:
            if requests.get(url, headers=headers, timeout=3).status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(2)
    raise SystemExit(f"timeout waiting for {url}")


def ws_call(token: str, *msgs: dict) -> list:
    ws = websocket.create_connection(HA.replace("http", "ws") + "/api/websocket")
    ws.recv()
    ws.send(json.dumps({"type": "auth", "access_token": token}))
    ws.recv()
    out = []
    for i, m in enumerate(msgs, 1):
        ws.send(json.dumps({"id": i, **m}))
        out.append(json.loads(ws.recv()))
    ws.close()
    return out


def onboard(lang: str) -> dict:
    """Owner user, tokens, finished onboarding, MQTT integration, Mushroom resource."""
    wait_for(HA + "/api/onboarding")
    cid = HA + "/"
    r = requests.post(HA + "/api/onboarding/users", json={
        "client_id": cid, "name": "Parent A", "username": "parent", "password": "screenshots-only",
        "language": lang})
    r.raise_for_status()
    tok = requests.post(HA + "/auth/token", data={
        "grant_type": "authorization_code", "code": r.json()["auth_code"], "client_id": cid}).json()
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    for step, body in (("core_config", {}), ("analytics", {}),
                       ("integration", {"client_id": cid, "redirect_uri": cid})):
        requests.post(f"{HA}/api/onboarding/{step}", json=body, headers=h)
    f = requests.post(HA + "/api/config/config_entries/flow", headers=h, json={"handler": "mqtt"}).json()
    if f.get("type") == "menu":
        f = requests.post(f"{HA}/api/config/config_entries/flow/{f['flow_id']}", headers=h,
                          json={"next_step_id": "broker"}).json()
    f = requests.post(f"{HA}/api/config/config_entries/flow/{f['flow_id']}", headers=h, json={
        "broker": MQ_C, "port": 1883, "other_settings": {"set_client_cert": False, "set_ca_cert": "off"}}).json()
    if f.get("type") != "create_entry":
        raise SystemExit(f"MQTT integration failed: {f}")
    ws_call(tok["access_token"], {"type": "lovelace/resources/create", "res_type": "module",
                                  "url": "/local/mushroom.js"})
    return tok


def call(h: dict, domain: str, service: str, entity: str, **data) -> None:
    requests.post(f"{HA}/api/services/{domain}/{service}", headers=h,
                  json={"entity_id": entity, **data}).raise_for_status()
    time.sleep(0.4)


# --- simulated PCs and data -----------------------------------------------------------------------

def mqtt_client(cid: str):
    import paho.mqtt.client as mqtt
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid)
    c.connect("localhost", MQTT_PORT)
    c.loop_start()
    return c


def report_pcs() -> None:
    d, m = date.today(), 60
    c = mqtt_client("shots-pcs")
    for host, usage, sessions in (
            ("pc1", Usage(week_key(d), 251 * m, day_key(d), 52 * m, 100 * m, 25 * m),
             Sessions(1, 0, "active", "wayland", f"rdp://{KID}@pc1:3389", "SuperTuxKart")),
            ("pc2", Usage(week_key(d), 65 * m, day_key(d), 18 * m, 0, 0), Sessions(0, 0))):
        c.publish(topics.status(host), "online", qos=1, retain=True)
        c.publish(topics.usage(host, KID), usage.to_json(), qos=1)
        c.publish(topics.sessions(host, KID), sessions.to_json(), qos=1, retain=True)
    time.sleep(2)
    c.loop_stop()


def ack_revision() -> None:
    """Both PCs confirm the current settings, so the cards show no hourglass."""
    revs: dict = {}
    c = mqtt_client("shots-ack")
    c.on_message = lambda cl, u, msg: revs.__setitem__(msg.topic, json.loads(msg.payload).get("rev", 0))
    c.subscribe([(topics.remaining(KID), 1), (topics.settings(KID), 1)])
    time.sleep(2)
    for host in ("pc1", "pc2"):
        c.publish(topics.applied(host, KID), Applied(max(revs.values() or [0])).to_json(), qos=1, retain=True)
    time.sleep(2)
    c.loop_stop()


def set_limits(h: dict) -> None:
    k = f"tk_{KID.replace('-', '_')}"
    wait_for(f"{HA}/api/states/number.{k}_weekly_total_budget", h, tries=60)
    for domain, service, obj, data in (
            ("number", "set_value", "weekly_total_budget", {"value": 600}),
            ("switch", "turn_on", "limit_active", {}),
            ("number", "set_value", "daily_total_limit", {"value": 120}),
            ("switch", "turn_on", "daily_limit_active", {}),
            ("number", "set_value", "weekly_play_budget", {"value": 300}),
            ("switch", "turn_on", "play_limit_active", {}),
            ("number", "set_value", "daily_play_limit", {"value": 60}),
            ("switch", "turn_on", "daily_play_active", {}),
            ("number", "set_value", "direct_minutes", {"value": 170}),
            ("text", "set_value", "direct_reason", {"value": "holiday savings"}),
            ("button", "press", "bonus_book", {}),
            ("number", "set_value", "request_minutes", {"value": 1})):
        call(h, domain, service, f"{domain}.{k}_{obj}", **data)
    time.sleep(2)


# --- screenshots ----------------------------------------------------------------------------------

def shoot(tok: dict, lang: str, path: str, out: Path, width: int, height: int, click: str = "") -> None:
    from playwright.sync_api import sync_playwright
    tokens = {"access_token": tok["access_token"], "token_type": "Bearer", "expires_in": 1800,
              "hassUrl": HA, "clientId": HA + "/", "expires": 0, "refresh_token": tok["refresh_token"]}
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("CHROMIUM", "/usr/bin/chromium"))
        pg = b.new_page(viewport={"width": width, "height": height}, device_scale_factor=2)
        pg.goto(HA + "/onboarding.html")
        pg.evaluate("""([t, lang]) => {
            localStorage.setItem('hassTokens', JSON.stringify(t));
            localStorage.setItem('dockedSidebar', JSON.stringify('always_hidden'));
            localStorage.setItem('selectedTheme', JSON.stringify({theme: 'default', dark: true}));
            localStorage.setItem('selectedLanguage', JSON.stringify(lang));
        }""", [tokens, lang])
        pg.goto(HA + path)
        pg.wait_for_load_state("networkidle")
        time.sleep(4)
        if click:  # e.g. a button in the app card (Playwright's CSS reaches into shadow roots)
            pg.click(click)
            time.sleep(1.5)
            pg.screenshot(path=str(out))
        else:
            pg.screenshot(path=str(out), full_page=True)
        b.close()


def compress(src: Path, dst: Path, width: int) -> None:
    sh("magick", str(src), "-resize", f"{width}x", "-strip", "-colors", "256", f"PNG8:{dst}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--lang", choices=("en", "de"), default="en")
    ap.add_argument("--keep", action="store_true", help="leave the containers running")
    ap.add_argument("--only", choices=("builtin", "mushroom", "app"), help="only this card style")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        tmp, budget = Path(d), None
        try:
            say("starting Mosquitto and Home Assistant")
            card_url = start_containers(tmp)
            tok = onboard(args.lang)
            say("starting tk-budget")
            (tmp / "options.json").write_text(json.dumps({
                "broker_host": "localhost", "broker_port": MQTT_PORT, "db_path": str(tmp / "tk.db"),
                "link_port": 18099, "link_base_url": "", "dashboard_kids": [], "dashboard_language": args.lang,
                "parents": [], "familylink": []}))
            budget = subprocess.Popen(
                [sys.executable, "-m", "tk_budget.main"], cwd=ROOT / "tk-budget",
                env={**os.environ, "TK_BUDGET_OPTIONS": str(tmp / "options.json"),
                     "PYTHONPATH": f"{ROOT / 'tk-budget'}:{ROOT / 'tk-budget' / 'vendor'}"},
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(5)
            report_pcs()
            h = {"Authorization": f"Bearer {tok['access_token']}"}
            set_limits(h)
            ack_revision()
            ws_url = HA.replace("http", "ws") + "/api/websocket"
            for style in ("builtin", "mushroom", "app"):
                if args.only and style != args.only:
                    continue
                say(f"dashboard {style}")
                DashboardKeeper([KID], style, args.lang, None, kid_dashboards=True, card_url=card_url,
                                connect=lambda: HaWebSocket(tok["access_token"], ws_url)).run_once(manual=True)
                shots = [(f"parents-{style}", "/screen-time/0", 560, 900, "")]
                if style == "app":
                    shots += [("app-phone", "/screen-time/0", 412, 915, ""),
                              ("app-settings", "/screen-time/0", 412, 915, "tk-budget-card [data-act=settings]"),
                              ("app-kid", f"/{KID}-tk-budget/0", 412, 915, ""),
                              ("app-kid-ask", f"/{KID}-tk-budget/0", 412, 915, "tk-budget-card [data-act=ask]")]
                elif style == "builtin":
                    shots += [("kid", f"/{KID}-tk-budget/0", 412, 915, "")]
                for name, path, w, hgt, click in shots:
                    shoot(tok, args.lang, path, tmp / f"{name}.png", w, hgt, click)
                    compress(tmp / f"{name}.png", OUT / f"{name}.png", 700 if w > 500 else 560)
            say(f"wrote {', '.join(p.name for p in sorted(OUT.glob('*.png')))} to {OUT.relative_to(ROOT)}")
        finally:
            if budget:
                budget.terminate()
            if not args.keep:
                stop_containers()


if __name__ == "__main__":
    main()
