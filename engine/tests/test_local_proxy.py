"""Requests to the engine's own API on 127.0.0.1 go straight there, past an HTTP(S)_PROXY that does not answer
(the public build's audit round 3: `airvibe selftest` failed for everyone with a proxy set and no NO_PROXY)."""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from kanpe import config_cli, doctor, selftest
from kanpe.config import Config


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"ok": True, "path": self.path}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def engine():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def dead_proxy(monkeypatch):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listens there: a request sent to this proxy is refused
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, f"http://127.0.0.1:{port}")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)


def test_selftest_reaches_the_engine_past_a_dead_proxy(engine):
    assert selftest._get(f"http://127.0.0.1:{engine}/health", timeout=5) == {"ok": True, "path": "/health"}


def test_kanpe_config_sees_the_running_engine_past_a_dead_proxy(engine, tmp_path):
    (tmp_path / "api-token").write_text("t", encoding="utf-8")
    cfg = Config(data_dir=tmp_path, api_port=engine)
    assert config_cli.running(cfg)
    assert config_cli._api(cfg, "GET", "/settings")["path"] == "/settings"


def test_doctor_sees_the_running_engine_past_a_dead_proxy(engine, tmp_path):
    check = doctor.check_port(Config(data_dir=tmp_path), port=engine)
    assert check.status == doctor.OK and "already running" in check.detail
