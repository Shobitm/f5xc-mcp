import os

import pytest

starlette_testclient = pytest.importorskip("starlette.testclient")

INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
ACCEPT = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


@pytest.fixture(scope="module")
def client():
    # one app per process: FastMCP's session manager can only be started once
    mp = pytest.MonkeyPatch()
    mp.setenv("F5XC_MCP_API_KEY", "k" * 32)
    mp.setenv("F5XC_MCP_ALLOWED_HOSTS", "mcp.example.com")
    from f5xc_mcp import server
    with starlette_testclient.TestClient(server._http_app(), base_url="http://mcp.example.com") as c:
        yield c
    mp.undo()


def test_healthz_open(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.text == "ok"


def test_rejects_missing_or_wrong_key(client):
    assert client.post("/mcp", json=INIT, headers=ACCEPT).status_code == 401
    assert client.post("/mcp", json=INIT, headers={**ACCEPT, "x-api-key": "nope"}).status_code == 401


def test_initialize_with_key(client):
    r = client.post("/mcp", json=INIT, headers={**ACCEPT, "x-api-key": "k" * 32})
    assert r.status_code == 200 and "serverInfo" in r.text


def test_rejects_unknown_host(client):
    r = client.post("/mcp", json=INIT, headers={**ACCEPT, "x-api-key": "k" * 32, "host": "evil.example.com"})
    assert r.status_code == 421


def test_requires_key(monkeypatch):
    monkeypatch.delenv("F5XC_MCP_API_KEY", raising=False)
    from f5xc_mcp import server
    with pytest.raises(SystemExit):
        server._http_app()


def test_websocket_rejected(client):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/mcp", headers={"x-api-key": "k" * 32}):
            pass
