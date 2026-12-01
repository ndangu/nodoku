"""Production WSGI initialization tests.

- Without a key, the deployed app serves templates and says AI is off.
- The page and the API both answer, as they would behind a host's proxy.
- The client address comes from the proxy's x-forwarded-for hop only.
"""

import importlib

from flask import request


def load(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    import nodoku.wsgi

    return importlib.reload(nodoku.wsgi)


def test_health_without_a_key(monkeypatch):
    wsgi = load(monkeypatch)
    r = wsgi.app.test_client().get("/api/health")
    assert r.status_code == 200
    assert r.get_json() == {"ai": False, "cache": None, "ok": True}


def test_serves_the_page(monkeypatch):
    wsgi = load(monkeypatch)
    r = wsgi.app.test_client().get("/")
    assert r.status_code == 200
    assert b"nodoku" in r.data.lower()


def test_client_address_comes_from_the_proxy_hop(monkeypatch):
    wsgi = load(monkeypatch)
    seen = {}

    @wsgi.app.get("/_whoami")
    def whoami():
        seen["addr"] = request.remote_addr
        return "ok"

    client = wsgi.app.test_client()
    # a visitor tries to spoof 6.6.6.6; the host's proxy appends the real one
    client.get(
        "/_whoami",
        headers={"X-Forwarded-For": "6.6.6.6, 203.0.113.7"},
        environ_base={"REMOTE_ADDR": "10.0.0.1"},
    )
    assert seen["addr"] == "203.0.113.7"
