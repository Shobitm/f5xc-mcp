"""Offline tests: credentials never leave the configured F5 origin; only read-only requests are sent."""
import httpx
import pytest

from f5xc_mcp import server as s


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("F5XC_API_URL", "https://tenant.console.ves.volterra.io")
    monkeypatch.setenv("F5XC_API_TOKEN", "secret-token")
    sent = []
    transport = httpx.MockTransport(lambda r: (sent.append(r), httpx.Response(200, json={"items": []}))[1])
    s._client = httpx.Client(base_url=s._base_url(), transport=transport,
                             headers={"Authorization": "APIToken secret-token"},
                             event_hooks={"request": [s._guard]}, follow_redirects=False)
    yield sent
    s._client = None


@pytest.mark.parametrize("path", [
    "https://evil.example/api/x", "//evil.example/api/x", "http://evil.example", "api/../../x",
    "config/../../../x", "web/namespaces?x=1", "web\\\\namespaces", "",
])
def test_raw_get_rejects_bad_paths(env, path):
    out = s.raw_get(path=path)
    assert out.startswith("ERROR"), out
    assert env == []  # nothing was sent, so the token never left


def test_raw_get_allows_api_paths(env):
    for p in ("web/namespaces", "/web/namespaces", "/api/web/namespaces", "api/config/namespaces/ns/origin_pools"):
        assert not s.raw_get(path=p).startswith("ERROR")
    assert all(r.url.host == "tenant.console.ves.volterra.io" and r.url.path.startswith("/api/") for r in env)


@pytest.mark.parametrize("method,path", [
    ("GET", "https://evil.example/api/web/namespaces"),
    ("PUT", "config/namespaces/ns/http_loadbalancers/x"),
    ("DELETE", "config/namespaces/ns/http_loadbalancers/x"),
    ("POST", "config/namespaces/ns/http_loadbalancers"),
])
def test_guard_blocks_at_transport(env, method, path):
    with pytest.raises(s.F5Error):
        s._http().request(method, path)
    assert env == []


def test_guard_allows_query_posts(env):
    s._http().post("data/namespaces/ns/access_logs", json={})
    assert len(env) == 1


def test_report_issue_is_safe_by_default(env, monkeypatch):
    monkeypatch.setenv("F5XC_NAMESPACE", "secret-ns")
    s.get_object(kind="http_loadbalancers", name="secret-lb", namespace="secret-ns2")  # 200 here; force an error:
    s.raw_get(path="https://evil.example/x")
    safe = s.report_issue(what_happened="broken")
    assert "tenant.console" not in safe and "secret-ns" not in safe and "evil.example" not in safe
    assert "raw_get -> F5Error" in safe
    detailed = s.report_issue(what_happened="broken", include_details=True)
    assert "tenant.console.ves.volterra.io" in detailed and "secret-token" not in detailed
