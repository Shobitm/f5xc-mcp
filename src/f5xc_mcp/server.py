"""Unofficial, read-only MCP server for F5 Distributed Cloud (XC)."""

from __future__ import annotations

import collections
import datetime as dt
import json
import os
import platform
import re
import ssl
import sys
import tempfile
from importlib.metadata import PackageNotFoundError, version
from typing import Any
from urllib.parse import urlparse

import httpx
from mcp.server.fastmcp import FastMCP

try:
    __version__ = version("f5xc-mcp")
except PackageNotFoundError:  # running from source
    __version__ = "dev"

MAX_CHARS = 50_000
SUPPORT_CONTACT = os.environ.get("F5XC_MCP_SUPPORT_CONTACT", "Shobit (f5xc-mcp maintainer)")
_SECRET_KEY = re.compile(r"private_key|secret|password|passwd|token|blindfold|api_key", re.I)
_QUERY_POST = re.compile(
    r"^data/namespaces/[^/]+/(access_logs|access_logs/aggregation|app_security/events|app_security/events/aggregation)$"
)
_errors: collections.deque = collections.deque(maxlen=5)

mcp = FastMCP(
    "f5xc",
    instructions=(
        "Read-only access to F5 Distributed Cloud (XC). Nothing here can change configuration. "
        "If a tool fails in a way that looks like a bug, or the user says the F5 tools are broken or wrong, "
        "call report_issue and show its output to the user EXACTLY as returned (inside the code block), "
        f"telling them to copy it and send it to {SUPPORT_CONTACT} on Teams."
    ),
)


class F5Error(Exception):
    pass


# ---------------------------------------------------------------- client

_client: httpx.Client | None = None


def _auth_method() -> str:
    if os.environ.get("F5XC_API_TOKEN"):
        return "api_token"
    if os.environ.get("F5XC_P12_PATH"):
        return "p12"
    return "none"


def _base_url() -> str:
    url = os.environ.get("F5XC_API_URL", "").strip().rstrip("/")
    if not url:
        raise F5Error("F5XC_API_URL is not set (e.g. https://<tenant>.console.ves.volterra.io).")
    if url.endswith("/api"):
        url = url[:-4]
    return url + "/api/"


def _p12_ssl_context(path: str, password: str) -> ssl.SSLContext:
    from cryptography.hazmat.primitives.serialization import (
        Encoding, NoEncryption, PrivateFormat, pkcs12,
    )

    with open(os.path.expanduser(path), "rb") as f:
        key, cert, extra = pkcs12.load_key_and_certificates(f.read(), password.encode() or None)
    pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    pem += cert.public_bytes(Encoding.PEM)
    for c in extra or []:
        pem += c.public_bytes(Encoding.PEM)
    ctx = ssl.create_default_context()
    fd, tmp = tempfile.mkstemp(suffix=".pem")
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(pem)
        ctx.load_cert_chain(tmp)
    finally:
        os.unlink(tmp)
    return ctx


def _http() -> httpx.Client:
    global _client
    if _client is None:
        base = _base_url()
        token = os.environ.get("F5XC_API_TOKEN")
        if token:
            _client = httpx.Client(base_url=base, timeout=30, headers={"Authorization": f"APIToken {token}"})
        elif os.environ.get("F5XC_P12_PATH"):
            ctx = _p12_ssl_context(os.environ["F5XC_P12_PATH"], os.environ.get("F5XC_P12_PASSWORD", ""))
            _client = httpx.Client(base_url=base, timeout=30, verify=ctx)
        else:
            raise F5Error("No credentials: set F5XC_API_TOKEN, or F5XC_P12_PATH + F5XC_P12_PASSWORD.")
    return _client


def _check(r: httpx.Response) -> Any:
    if r.status_code >= 400:
        raise F5Error(f"HTTP {r.status_code}: {r.text[:500]}")
    return r.json()


def _get(path: str, params: dict | None = None) -> Any:
    return _check(_http().get(path.lstrip("/"), params=params))


def _query_post(path: str, body: dict) -> Any:
    if not _QUERY_POST.match(path):  # the only POSTs allowed are read-only log/event queries
        raise F5Error(f"refusing POST to non-query path: {path}")
    return _check(_http().post(path, json=body))


# ---------------------------------------------------------------- helpers


def _redact(o: Any) -> Any:
    if isinstance(o, dict):
        return {k: "<redacted>" if _SECRET_KEY.search(k) else _redact(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_redact(v) for v in o]
    return o


def _out(o: Any) -> str:
    s = json.dumps(_redact(o), indent=1, default=str)
    if len(s) > MAX_CHARS:
        s = s[:MAX_CHARS] + f"\n...[truncated {len(s) - MAX_CHARS} chars; narrow the query]"
    return s


def _ns(namespace: str | None) -> str:
    ns = namespace or os.environ.get("F5XC_NAMESPACE")
    if not ns:
        raise F5Error("No namespace given and F5XC_NAMESPACE is not set.")
    return ns


def _window(minutes: int, start_time: str | None, end_time: str | None) -> tuple[str, str]:
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    end = end_time or dt.datetime.now(dt.timezone.utc).strftime(fmt)
    if start_time:
        return start_time, end
    end_dt = dt.datetime.strptime(end, fmt).replace(tzinfo=dt.timezone.utc)
    return (end_dt - dt.timedelta(minutes=minutes)).strftime(fmt), end


def _loads(items: list) -> list:
    out = []
    for i in items or []:
        try:
            out.append(json.loads(i) if isinstance(i, str) else i)
        except ValueError:
            out.append(i)
    return out


def _buckets(resp: dict) -> list:
    b = (((resp.get("aggs") or {}).get("a") or {}).get("field_aggregation") or {}).get("buckets") or []
    return [{"key": x.get("key"), "count": int(x.get("count", 0))} for x in b]


def _tool(fn):
    """Wrap a tool so errors come back as text (and are remembered for report_issue)."""
    import functools

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001
            msg = f"{type(e).__name__}: {e}"
            _errors.append({
                "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "tool": fn.__name__,
                "args": _redact(kwargs),
                "error": msg[:600],
            })
            return f"ERROR: {msg}\n(If this looks like a bug, ask me to report it to {SUPPORT_CONTACT}.)"

    return mcp.tool()(wrapper)


# ---------------------------------------------------------------- tools


@_tool
def list_namespaces() -> str:
    """List the F5 XC namespaces your credential can see."""
    return _out([i.get("name") for i in _get("web/namespaces").get("items", [])])


@_tool
def list_objects(kind: str, namespace: str | None = None) -> str:
    """List config objects of one kind in a namespace.

    Common kinds: http_loadbalancers, tcp_loadbalancers, origin_pools, healthchecks,
    app_firewalls, service_policys, rate_limiters, rate_limiter_policys, ip_prefix_sets,
    api_definitions, certificates. Use namespace "shared" for shared objects.
    """
    items = _get(f"config/namespaces/{_ns(namespace)}/{kind}").get("items", [])
    return _out([{"name": i.get("name"), "labels": i.get("labels"), "description": i.get("description")} for i in items])


@_tool
def get_object(kind: str, name: str, namespace: str | None = None) -> str:
    """Get one config object (metadata, spec, timestamps), e.g. kind=http_loadbalancers name=my-lb."""
    d = _get(f"config/namespaces/{_ns(namespace)}/{kind}/{name}")
    sm = d.get("system_metadata") or {}
    return _out({
        "metadata": d.get("metadata"),
        "spec": d.get("spec"),
        "created": sm.get("creation_timestamp"),
        "modified": sm.get("modification_timestamp"),
    })


def _log_body(ns: str, query: str, minutes: int, start_time, end_time, limit: int) -> dict:
    s, e = _window(minutes, start_time, end_time)
    return {"namespace": ns, "query": query, "start_time": s, "end_time": e, "scroll": False, "limit": limit}


@_tool
def access_log_aggregate(
    field: str,
    query: str = "{}",
    minutes: int = 15,
    start_time: str | None = None,
    end_time: str | None = None,
    topk: int = 20,
    namespace: str | None = None,
) -> str:
    """Top-k counts of an access-log field over a time window.

    field (UPPERCASE): AUTHORITY, RSP_CODE, RSP_CODE_CLASS, RSP_CODE_DETAILS, SRC_IP,
    REQ_PATH, METHOD, COUNTRY, ASN, VH_NAME.
    query: label selector, e.g. {vh_name="ves-io-http-loadbalancer-<lb>",rsp_code="429"}.
    Window: last `minutes`, or explicit start_time/end_time as YYYY-MM-DDTHH:MM:SSZ (UTC).
    """
    ns = _ns(namespace)
    body = _log_body(ns, query, minutes, start_time, end_time, 1)
    body["aggs"] = {"a": {"field_aggregation": {"field": field, "topk": topk}}}
    resp = _query_post(f"data/namespaces/{ns}/access_logs", body)
    return _out({"total_hits": resp.get("total_hits"), "buckets": _buckets(resp)})


@_tool
def access_log_search(
    query: str = "{}",
    minutes: int = 15,
    start_time: str | None = None,
    end_time: str | None = None,
    limit: int = 50,
    namespace: str | None = None,
) -> str:
    """Raw access-log entries (max 200) matching a label selector query over a time window."""
    ns = _ns(namespace)
    resp = _query_post(
        f"data/namespaces/{ns}/access_logs",
        _log_body(ns, query, minutes, start_time, end_time, min(limit, 200)),
    )
    return _out({"total_hits": resp.get("total_hits"), "logs": _loads(resp.get("logs"))})


@_tool
def security_events(
    query: str = "{}",
    minutes: int = 60,
    start_time: str | None = None,
    end_time: str | None = None,
    limit: int = 50,
    aggregate_field: str | None = None,
    topk: int = 20,
    namespace: str | None = None,
) -> str:
    """WAF / bot / rate-limit / service-policy security events.

    Set aggregate_field (e.g. SRC_IP, SEC_EVENT_TYPE, SEC_EVENT_NAME, AUTHORITY, VH_NAME) for top-k
    counts instead of raw events (max 200).
    """
    ns = _ns(namespace)
    body = _log_body(ns, query, minutes, start_time, end_time, 1 if aggregate_field else min(limit, 200))
    if aggregate_field:
        body["aggs"] = {"a": {"field_aggregation": {"field": aggregate_field, "topk": topk}}}
    resp = _query_post(f"data/namespaces/{ns}/app_security/events", body)
    if aggregate_field:
        return _out({"total_hits": resp.get("total_hits"), "buckets": _buckets(resp)})
    return _out({"total_hits": resp.get("total_hits"), "events": _loads(resp.get("events"))})


@_tool
def raw_get(path: str, params: dict | None = None) -> str:
    """Read-only escape hatch: GET any path under /api, e.g. config/namespaces/<ns>/rate_limiters/<name>."""
    p = path.lstrip("/")
    if p.startswith("api/"):
        p = p[4:]
    return _out(_get(p, params))


@mcp.tool()
def report_issue(what_happened: str, expected: str | None = None) -> str:
    """Draft a bug report for the maintainer, for the user to paste into Teams (or any chat).

    Call this when a tool fails like a bug or the user says the F5 tools are broken/wrong.
    Show the returned text to the user exactly as-is.
    """
    host = ""
    try:
        host = urlparse(os.environ.get("F5XC_API_URL", "")).hostname or "(unset)"
    except ValueError:
        host = "(invalid)"
    lines = [
        f"To: {SUPPORT_CONTACT}",
        "Subject: f5xc-mcp issue",
        "",
        f"What happened: {what_happened}",
    ]
    if expected:
        lines.append(f"Expected: {expected}")
    lines += [
        "",
        f"f5xc-mcp {__version__} | Python {platform.python_version()} | {platform.system()} {platform.release()}",
        f"API host: {host} | auth: {_auth_method()} | default namespace: {os.environ.get('F5XC_NAMESPACE') or '(none)'}",
        "",
        "Recent errors:" if _errors else "Recent errors: none this session",
    ]
    for e in _errors:
        lines.append(f"- {e['at']} {e['tool']} {json.dumps(e['args'], default=str)[:300]} -> {e['error']}")
    msg = "\n".join(lines)
    return (
        f"Copy the block below and send it to {SUPPORT_CONTACT} on Teams:\n\n```\n{msg}\n```"
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
