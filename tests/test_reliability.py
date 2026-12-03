"""Offline tests: retries, caching, error hints, and pure helpers of the insight tools."""
import ipaddress

import httpx
import pytest

from f5xc_mcp import insights, server as s


def _client(handler):
    return httpx.Client(base_url=s._base_url(), transport=httpx.MockTransport(handler),
                        headers={"Authorization": "APIToken t"}, event_hooks={"request": [s._guard]})


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("F5XC_API_URL", "https://tenant.console.ves.volterra.io")
    monkeypatch.setenv("F5XC_API_TOKEN", "t")
    monkeypatch.setattr(s.time, "sleep", lambda *_: None)
    s._cache.clear()
    yield
    s._client = None
    s._cache.clear()


def test_retries_429_then_succeeds():
    calls = []

    def h(r):
        calls.append(r)
        return httpx.Response(429 if len(calls) < 3 else 200, json={"items": [{"name": "a"}]})

    s._client = _client(h)
    assert s._send("GET", "web/namespaces")["items"][0]["name"] == "a"
    assert len(calls) == 3


def test_gives_up_with_hint_on_403():
    s._client = _client(lambda r: httpx.Response(403, text="forbidden"))
    with pytest.raises(s.F5Error, match="hint: your F5 user has no access"):
        s._send("GET", "web/namespaces")


def test_config_reads_are_cached_but_data_queries_are_not():
    calls = []
    s._client = _client(lambda r: (calls.append(r), httpx.Response(200, json={"items": []}))[1])
    s._get("config/namespaces/ns/origin_pools")
    s._get("config/namespaces/ns/origin_pools")
    assert len(calls) == 1
    s._query_post("data/namespaces/ns/access_logs", {})
    s._query_post("data/namespaces/ns/access_logs", {})
    assert len(calls) == 3


def test_find_paths_matches_text_and_cidr():
    spec = {"domains": ["shop.example.com"], "blocked_clients": [{"ip_prefix": "203.0.113.0/24"}]}
    assert any("shop.example.com" in p for p in insights._paths(spec, "shop.example", None))
    hits = insights._paths(spec, "203.0.113.10", ipaddress.ip_address("203.0.113.10"))
    assert hits and "contains 203.0.113.10" in hits[0]
    assert insights._paths({"x": "0.0.0.0/0"}, "198.51.100.1", ipaddress.ip_address("198.51.100.1")) == []


def test_collect_refs_infers_kinds():
    spec = {"routes": [{"simple_route": {"origin_pools": [{"pool": {"name": "p1", "namespace": "ns"}}],
                                         "advanced_options": {"app_firewall": {"name": "w1", "namespace": "ns"}}}}],
            "api_rate_limit": {"server_url_rules": [{"ref_rate_limiter": {"name": "rl", "namespace": "ns"}}]}}
    kinds = {k[0] for k in insights._collect_refs(spec)}
    assert kinds == {"origin_pools", "app_firewalls", "rate_limiters"}
