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
import threading
import time
from importlib.metadata import PackageNotFoundError, version
from typing import Any
from urllib.parse import urlparse

import httpx
from mcp.server.fastmcp import FastMCP

try:
    __version__ = version("f5xc-mcp")
except PackageNotFoundError:  # running from source
    __version__ = "dev"

MAX_CHARS = int(os.environ.get("F5XC_MAX_CHARS") or 150_000)  # response cap; override with F5XC_MAX_CHARS
SUPPORT_CONTACT = os.environ.get("F5XC_MCP_SUPPORT_CONTACT", "Shobit (f5xc-mcp maintainer)")
_SECRET_KEY = re.compile(r"private_key|secret|password|passwd|token|blindfold|api_key", re.I)
_QUERY_POST = re.compile(
    r"^data/namespaces/[^/]+/(access_logs|access_logs/aggregation|app_security/events|app_security/events/aggregation|audit_logs)$"
)
_errors: collections.deque = collections.deque(maxlen=5)
TOOLS: dict = {}  # name -> callable, used by the CLI (`f5xc-mcp call ...`)

mcp = FastMCP(
    "f5xc",
    instructions=(
        "Read-only access to F5 Distributed Cloud (XC). Nothing here can change configuration. "
        "Start with the high-level tools: traffic_overview (what's happening on an LB), compare_windows "
        "(what changed vs a baseline), lb_summary (how an LB is protected), ip_lookup, audit_logs (who changed "
        "what), alerts, cert_expiry, traffic_timeline (when did it start), origin_health (are backends OK), "
        "security_overview (attacks, WAF, bots, blocks), find (where is a domain/IP/name used), explain_lb "
        "(everything an LB depends on). Use access_log_*/security_events/get_object/raw_get for detail. "
        "Keep time windows small (minutes=5-60) on busy load balancers. "
        "If a tool fails in a way that looks like a bug, or the user says the F5 tools are broken or wrong, "
        "call report_issue and show its output to the user EXACTLY as returned (inside the code block). "
        "Use include_details=True only if the user says it goes privately to the maintainer (e.g. Teams DM); "
        f"tell them to copy it and send it to {SUPPORT_CONTACT}."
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


def _tls_context() -> ssl.SSLContext:
    """Trust = OS store (sees corporate/proxy CAs IT installed) or certifi, PLUS optional F5XC_CA_BUNDLE.

    F5XC_CA_BUNDLE is *added* to the trusted roots; it never replaces the public CAs.
    """
    extra = os.environ.get("F5XC_CA_BUNDLE")
    if not extra and os.environ.get("F5XC_TLS_TRUST", "system") == "system":
        try:
            import truststore

            return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        except Exception:  # noqa: BLE001 - fall back to certifi
            pass
    import certifi

    ctx = ssl.create_default_context(cafile=certifi.where())
    if extra:
        ctx.load_verify_locations(cafile=os.path.expanduser(extra))
    return ctx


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
    ctx = _tls_context()
    fd, tmp = tempfile.mkstemp(suffix=".pem")
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(pem)
        ctx.load_cert_chain(tmp)
    finally:
        os.unlink(tmp)
    return ctx


def _guard(request: httpx.Request) -> None:
    """Last line of defence, runs on every request: credentials only ever go to the configured
    F5 origin, under /api/, and only as GET or an allowlisted read-only query POST."""
    base = httpx.URL(_base_url())
    url = request.url
    if url.scheme != "https" or url.host != base.host or url.port != base.port:
        raise F5Error(f"refusing request to {url.scheme}://{url.host}: only {base.host} is allowed")
    if not url.path.startswith("/api/") or ".." in url.path.split("/"):
        raise F5Error(f"refusing request outside /api/: {url.path}")
    if request.method == "GET":
        return
    if request.method == "POST" and _QUERY_POST.match(url.path[len("/api/"):]):
        return
    raise F5Error(f"refusing {request.method} {url.path}: this server is read-only")


def _http() -> httpx.Client:
    global _client
    if _client is None:
        base = _base_url()
        if httpx.URL(base).scheme != "https":
            raise F5Error("F5XC_API_URL must start with https://")
        token = os.environ.get("F5XC_API_TOKEN")
        if token:
            _client = httpx.Client(
                base_url=base, timeout=30, verify=_tls_context(), headers={"Authorization": f"APIToken {token}"},
                event_hooks={"request": [_guard]}, follow_redirects=False,
            )
        elif os.environ.get("F5XC_P12_PATH"):
            ctx = _p12_ssl_context(os.environ["F5XC_P12_PATH"], os.environ.get("F5XC_P12_PASSWORD", ""))
            _client = httpx.Client(base_url=base, timeout=30, verify=ctx,
                                   event_hooks={"request": [_guard]}, follow_redirects=False)
        else:
            raise F5Error("No credentials: set F5XC_API_TOKEN, or F5XC_P12_PATH + F5XC_P12_PASSWORD.")
    return _client


_HINTS = {
    401: "credential invalid or expired: create a new API token (or check the .p12 password)",
    403: "your F5 user has no access to this namespace/object; ask an F5 tenant admin for a role there",
    404: "not found: check the namespace, kind (plural, e.g. http_loadbalancers) and name; try list_objects or find",
    429: "F5 API rate limit hit even after retries: wait a minute or narrow the query",
}
_RETRY = {429, 500, 502, 503, 504}
_cache: dict[tuple, tuple[float, Any]] = {}
_cache_lock = threading.Lock()
CACHE_TTL = float(os.environ.get("F5XC_CACHE_TTL") or 30)  # seconds; config reads only, 0 disables


def _send(method: str, path: str, **kw) -> Any:
    """Send with retries (429/5xx/network, exponential backoff, honours Retry-After) and helpful errors."""
    last: Exception | None = None
    for attempt in range(4):
        try:
            r = _http().request(method, path, **kw)
        except F5Error:
            raise
        except httpx.TransportError as e:
            last = e
            if attempt == 3:
                raise
            time.sleep(0.5 * 2**attempt)
            continue
        if r.status_code in _RETRY and attempt < 3:
            ra = r.headers.get("retry-after", "")
            time.sleep(min(float(ra), 10) if ra.replace(".", "", 1).isdigit() else 0.5 * 2**attempt)
            continue
        if r.status_code >= 400:
            hint = _HINTS.get(r.status_code) or ("F5 API error, retried 3 times; try again shortly"
                                                 if r.status_code >= 500 else "")
            raise F5Error(f"HTTP {r.status_code}: {r.text[:400]}" + (f" | hint: {hint}" if hint else ""))
        return r.json()
    raise F5Error(f"request failed after retries: {last}")


def _check(r: httpx.Response) -> Any:  # kept for compatibility
    if r.status_code >= 400:
        raise F5Error(f"HTTP {r.status_code}: {r.text[:500]}")
    return r.json()


_SAFE_PATH = re.compile(r"^[A-Za-z0-9_\-./]+$")


def _rel(path: str) -> str:
    """Validate a caller-supplied API path: relative, no scheme/host, no '..', plain characters only."""
    p = path.strip()
    if "://" in p or p.startswith("//") or "\\" in p or "?" in p or "#" in p:
        raise F5Error("path must be relative to /api (no scheme, host, query or fragment); pass query params via params")
    p = p.lstrip("/")
    if p.startswith("api/"):
        p = p[4:]
    if not p or not _SAFE_PATH.match(p) or ".." in p.split("/"):
        raise F5Error(f"invalid API path: {path!r}")
    return p


def _get(path: str, params: dict | None = None) -> Any:
    p = _rel(path)
    cacheable = CACHE_TTL > 0 and (p.startswith("config/") or p.startswith("web/"))
    key = (p, json.dumps(params, sort_keys=True))
    if cacheable:
        with _cache_lock:
            hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_TTL:
            return hit[1]
    data = _send("GET", p, params=params)
    if cacheable:
        with _cache_lock:
            _cache[key] = (time.monotonic(), data)
    return data


def _query_post(path: str, body: dict) -> Any:
    if not _QUERY_POST.match(path):  # the only POSTs allowed are read-only log/event queries
        raise F5Error(f"refusing POST to non-query path: {path}")
    return _send("POST", path, json=body)


# ---------------------------------------------------------------- helpers


def _redact(o: Any) -> Any:
    if isinstance(o, dict):
        return {k: "<redacted>" if _SECRET_KEY.search(k) else _redact(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_redact(v) for v in o]
    return o


def _out(o: Any) -> str:
    indent = 1 if os.environ.get("F5XC_PRETTY") else None  # compact by default: fewer tokens for the LLM
    s = json.dumps(_redact(o), indent=indent, separators=None if indent else (",", ":"), default=str)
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
            if "CERTIFICATE_VERIFY_FAILED" in msg:
                msg += (" | TLS: your network probably re-signs HTTPS (corporate proxy). Fix: set "
                        "F5XC_CA_BUNDLE=<path to your company root CA .pem> (it is ADDED to public CAs), "
                        "or run `f5xc-mcp doctor` for details.")
            status = re.search(r"HTTP (\d{3})", msg)
            _errors.append({
                "category": f"{type(e).__name__}" + (f" HTTP {status.group(1)}" if status else ""),
                "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "tool": fn.__name__,
                "args": _redact(kwargs),
                "error": msg[:600],
            })
            return f"ERROR: {msg}\n(If this looks like a bug, ask me to report it to {SUPPORT_CONTACT}.)"

    TOOLS[fn.__name__] = wrapper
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
    return _out(_get(path, params))


@mcp.tool()
def report_issue(what_happened: str, expected: str | None = None, include_details: bool = False) -> str:
    """Draft a bug report for the maintainer, for the user to paste into a chat (e.g. Teams) or an issue.

    Call this when a tool fails like a bug or the user says the F5 tools are broken/wrong.
    Show the returned text to the user exactly as-is.

    By default the report is safe to post publicly: version, OS, auth method, and error categories
    (tool + error type + HTTP status) only. Set include_details=True ONLY when the user confirms it goes
    privately to the maintainer: it adds the tenant host, namespace, tool arguments and error text.
    Never use include_details=True for a public GitHub issue.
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
        f"auth: {_auth_method()}",
    ]
    if include_details:
        lines.append(f"API host: {host} | default namespace: {os.environ.get('F5XC_NAMESPACE') or '(none)'}")
    lines += ["", "Recent errors:" if _errors else "Recent errors: none this session"]
    for e in _errors:
        if include_details:
            lines.append(f"- {e['at']} {e['tool']} {json.dumps(e['args'], default=str)[:300]} -> {e['error']}")
        else:
            lines.append(f"- {e['at']} {e['tool']} -> {e['category']}")
    msg = "\n".join(lines)
    note = ("Contains tenant details: send it privately, do not post it publicly."
            if include_details else "Safe to share: no tenant host, namespaces, arguments or error text.")
    return f"Copy the block below and send it to {SUPPORT_CONTACT} (Teams or a GitHub issue). {note}\n\n```\n{msg}\n```"


def doctor() -> int:
    """Diagnose config, TLS and auth from a terminal: `f5xc-mcp doctor`."""
    import socket

    ok = True

    def line(status: str, text: str) -> None:
        print(f"[{status}] {text}")

    line("info", f"f5xc-mcp {__version__}, Python {platform.python_version()}, {platform.system()} {platform.release()}")
    try:
        base = _base_url()
    except F5Error as e:
        line("FAIL", str(e))
        return 1
    host = urlparse(base).hostname or ""
    line("ok", f"F5XC_API_URL -> {host}")
    line("ok" if _auth_method() != "none" else "FAIL", f"auth method: {_auth_method()}")
    ok &= _auth_method() != "none"
    for v in ("F5XC_NAMESPACE", "F5XC_CA_BUNDLE", "F5XC_TLS_TRUST", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE",
              "HTTPS_PROXY", "https_proxy"):
        if os.environ.get(v):
            line("info", f"{v}={os.environ[v]}")
    if os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE"):
        line("warn", "SSL_CERT_FILE/REQUESTS_CA_BUNDLE REPLACE the trusted CA list for many tools. "
                     "If that file holds only your company CA, public sites break. Prefer F5XC_CA_BUNDLE.")
    try:
        socket.getaddrinfo(host, 443)
        line("ok", "DNS")
    except OSError as e:
        line("FAIL", f"DNS: {e}")
        return 1
    # who signs the certificate we actually receive? (unverified peek, just to name the issuer)
    try:
        raw = ssl.create_default_context()
        raw.check_hostname = False
        raw.verify_mode = ssl.CERT_NONE
        with socket.create_connection((host, 443), timeout=10) as sock, raw.wrap_socket(sock, server_hostname=host) as t:
            from cryptography import x509

            cert = x509.load_der_x509_certificate(t.getpeercert(binary_form=True))
            line("info", f"certificate issuer seen from this network: {cert.issuer.rfc4514_string()}")
    except Exception as e:  # noqa: BLE001
        line("warn", f"could not read certificate: {e}")
    try:
        ctx = _tls_context()
        with socket.create_connection((host, 443), timeout=10) as sock, ctx.wrap_socket(sock, server_hostname=host):
            pass
        line("ok", "TLS verification")
    except Exception as e:  # noqa: BLE001
        line("FAIL", f"TLS verification: {e}")
        line("hint", "If the issuer above is your company/proxy (not a public CA), export your company root CA "
                     "as .pem and set F5XC_CA_BUNDLE to it. It is added to the public CAs, not substituted.")
        return 1
    try:
        names = [i.get("name") for i in _get("web/namespaces").get("items", [])]
        line("ok", f"auth: can see {len(names)} namespaces")
    except Exception as e:  # noqa: BLE001
        line("FAIL", f"auth/API: {e}")
        if "401" in str(e):
            line("hint", "401 = token wrong or expired; create a new API Token in the F5 XC console.")
        return 1
    print("All good." if ok else "Some checks failed.")
    return 0 if ok else 1


def _cli(argv: list[str]) -> int:
    """`f5xc-mcp tools` | `f5xc-mcp call <tool> key=value ...` (values parsed as JSON when possible)."""
    from . import extra, insights  # noqa: F401  (registers the extra tools)

    TOOLS.setdefault("report_issue", report_issue)
    if argv[0] == "tools":
        for name, fn in TOOLS.items():
            print(f"{name}: {(fn.__doc__ or '').strip().splitlines()[0]}")
        return 0
    if len(argv) < 2 or argv[1] not in TOOLS:
        print("usage: f5xc-mcp call <tool> key=value ...   (see `f5xc-mcp tools`)", file=sys.stderr)
        return 2
    kwargs = {}
    for a in argv[2:]:
        k, _, v = a.partition("=")
        try:
            kwargs[k] = json.loads(v)
        except ValueError:
            kwargs[k] = v
    out = TOOLS[argv[1]](**kwargs)
    print(out)
    return 1 if isinstance(out, str) and out.startswith("ERROR:") else 0


def _http_app():
    """Streamable HTTP app for remote clients (e.g. AWS DevOps Agent behind an ALB).

    Adds GET /healthz and requires an API key header on every other path. Env:
    F5XC_MCP_API_KEY (required), F5XC_MCP_API_KEY_HEADER (default x-api-key),
    F5XC_MCP_ALLOWED_HOSTS (comma list of Host names the proxy sends, e.g. mcp.example.com).
    """
    import hmac

    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.responses import JSONResponse, PlainTextResponse

    from . import extra, insights  # noqa: F401  (registers the extra tools + prompts)

    key = os.environ.get("F5XC_MCP_API_KEY", "")
    if len(key) < 32:
        raise SystemExit("serve-http: set F5XC_MCP_API_KEY to at least 32 characters (no unauthenticated HTTP mode)")
    header = os.environ.get("F5XC_MCP_API_KEY_HEADER", "x-api-key").lower().encode()
    hosts = [h.strip() for h in os.environ.get("F5XC_MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    mcp.settings.host = "0.0.0.0"
    mcp.settings.transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=bool(hosts),
        allowed_hosts=hosts + [f"{h}:*" for h in hosts] + ["localhost:*", "127.0.0.1:*"],
        allowed_origins=[],
    )
    app = mcp.streamable_http_app()

    async def guarded(scope, receive, send):
        if scope["type"] not in ("http", "lifespan"):  # reject websocket etc. so nothing bypasses the key check
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] == "http":
            if scope["path"] == "/healthz":
                return await PlainTextResponse("ok")(scope, receive, send)
            got = dict(scope["headers"]).get(header, b"").decode()
            if not hmac.compare_digest(got, key):
                return await JSONResponse({"error": "unauthorized"}, status_code=401)(scope, receive, send)
        return await app(scope, receive, send)

    return guarded


def serve_http() -> None:
    import uvicorn

    port = int(os.environ.get("F5XC_MCP_PORT") or 8000)
    uvicorn.run(_http_app(), host=os.environ.get("F5XC_MCP_BIND", "0.0.0.0"), port=port, proxy_headers=True)


def main() -> None:
    args = sys.argv[1:]
    if args and args[0] == "doctor":
        sys.exit(doctor())
    if args and args[0] in ("tools", "call"):
        sys.exit(_cli(args))
    if args and args[0] == "serve-http":
        serve_http()
        return
    from . import extra, insights  # noqa: F401  (registers the extra tools + prompts)

    mcp.run()


if __name__ == "__main__":
    main()
