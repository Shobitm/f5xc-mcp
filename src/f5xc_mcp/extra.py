"""Higher-level read-only tools and MCP prompts (built on the primitives in server.py)."""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any

from .server import _buckets, _get, _loads, _ns, _out, _query_post, _tool, _window, mcp

_FMT = "%Y-%m-%dT%H:%M:%SZ"
OVERVIEW_FIELDS = ["RSP_CODE_CLASS", "RSP_CODE", "SRC_IP", "REQ_PATH", "AUTHORITY", "COUNTRY", "ASN", "METHOD"]


def _lb_query(lb: str | None, query: str | None) -> str:
    if query:
        return query
    return f'{{vh_name="ves-io-http-loadbalancer-{lb}"}}' if lb else "{}"


def _multi_agg(ns: str, path: str, query: str, fields: list[str], start: str, end: str, topk: int) -> dict:
    body = {
        "namespace": ns, "query": query, "start_time": start, "end_time": end, "scroll": False, "limit": 1,
        "aggs": {f: {"field_aggregation": {"field": f, "topk": topk}} for f in fields},
    }
    resp = _query_post(f"data/namespaces/{ns}/{path}", body)
    out: dict[str, Any] = {"total_hits": int(resp.get("total_hits") or 0)}
    for f in fields:
        out[f] = _buckets({"aggs": {"a": (resp.get("aggs") or {}).get(f) or {}}})
    return out


def _ts(t: dt.datetime) -> str:
    return t.strftime(_FMT)


# ---------------------------------------------------------------- traffic


@_tool
def traffic_overview(
    lb: str | None = None,
    query: str | None = None,
    minutes: int = 15,
    start_time: str | None = None,
    end_time: str | None = None,
    topk: int = 10,
    namespace: str | None = None,
) -> str:
    """One-call picture of traffic: total, requests/min, and top response codes, source IPs, paths,
    hosts, countries, ASNs and methods.

    lb: HTTP load balancer name (builds the vh_name selector), or pass a raw label-selector `query`.
    Start here for "what is happening on <lb>?".
    """
    ns = _ns(namespace)
    s, e = _window(minutes, start_time, end_time)
    out = _multi_agg(ns, "access_logs", _lb_query(lb, query), OVERVIEW_FIELDS, s, e, topk)
    span = (dt.datetime.strptime(e, _FMT) - dt.datetime.strptime(s, _FMT)).total_seconds() / 60 or 1
    out = {"window": {"start": s, "end": e}, "requests_per_min": round(out["total_hits"] / span, 1), **out}
    return _out(out)


@_tool
def compare_windows(
    field: str = "SRC_IP",
    lb: str | None = None,
    query: str | None = None,
    minutes: int = 15,
    baseline_minutes_ago: int = 1440,
    topk: int = 20,
    namespace: str | None = None,
) -> str:
    """What changed? Compare the last `minutes` against the same-length window `baseline_minutes_ago`
    earlier (default: same time yesterday), for one access-log field (SRC_IP, RSP_CODE, REQ_PATH,
    COUNTRY, ASN, AUTHORITY...). Sorted by biggest increase. Use for spikes and surges.
    """
    ns = _ns(namespace)
    q = _lb_query(lb, query)
    now = dt.datetime.now(dt.timezone.utc)
    cur = _multi_agg(ns, "access_logs", q, [field], _ts(now - dt.timedelta(minutes=minutes)), _ts(now), topk)
    b_end = now - dt.timedelta(minutes=baseline_minutes_ago)
    base = _multi_agg(ns, "access_logs", q, [field], _ts(b_end - dt.timedelta(minutes=minutes)), _ts(b_end), topk)
    c = {b["key"]: b["count"] for b in cur[field]}
    b = {x["key"]: x["count"] for x in base[field]}
    rows = [
        {"key": k, "now": c.get(k, 0), "baseline": b.get(k, 0), "delta": c.get(k, 0) - b.get(k, 0),
         "ratio": round(c.get(k, 0) / b[k], 2) if b.get(k) else None}
        for k in set(c) | set(b)
    ]
    rows.sort(key=lambda r: r["delta"], reverse=True)
    return _out({
        "field": field, "total_now": cur["total_hits"], "total_baseline": base["total_hits"],
        "total_ratio": round(cur["total_hits"] / base["total_hits"], 2) if base["total_hits"] else None,
        "note": "keys only in the top-k of one window may be undercounted in the other",
        "rows": rows[: topk],
    })


@_tool
def ip_lookup(ip: str, minutes: int = 60, namespace: str | None = None) -> str:
    """Everything about one client IP: total requests, which load balancers/hosts/paths it hit,
    response codes, country/ASN, and security events (WAF, rate limit, policy) it triggered."""
    ns = _ns(namespace)
    s, e = _window(minutes, None, None)
    q = f'{{src_ip="{ip}"}}'
    traffic = _multi_agg(ns, "access_logs", q, ["VH_NAME", "AUTHORITY", "RSP_CODE", "REQ_PATH", "COUNTRY", "ASN"], s, e, 10)
    try:
        sec = _multi_agg(ns, "app_security/events", q, ["SEC_EVENT_NAME", "SEC_EVENT_TYPE", "VH_NAME"], s, e, 10)
    except Exception as ex:  # noqa: BLE001
        sec = {"error": str(ex)[:300]}
    return _out({"ip": ip, "window": {"start": s, "end": e}, "traffic": traffic, "security_events": sec})


# ---------------------------------------------------------------- config


def _refs(v: Any) -> Any:
    """Shrink object references ({name, namespace, tenant, kind}) to 'ns/name'."""
    if isinstance(v, dict):
        if "name" in v and "namespace" in v and len(v) <= 5:
            return f"{v.get('namespace') or '?'}/{v['name']}"
        return {k: _refs(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_refs(x) for x in v]
    return v


def _waf_summary(s: dict) -> dict:
    """WAF can be attached LB-wide (app_firewall) or per route; report both."""
    per_route: dict[str, int] = {}
    for r in s.get("routes") or []:
        for t in json.dumps(r).split('"app_firewall": ')[1:]:
            try:
                ref = json.loads(t[: t.index("}") + 1])
                key = f"{ref.get('namespace') or '?'}/{ref.get('name')}"
                per_route[key] = per_route.get(key, 0) + 1
            except (ValueError, AttributeError):
                pass
    return {
        "lb_wide": _refs(s.get("app_firewall")) if "app_firewall" in s else ("disabled" if "disable_waf" in s else None),
        "per_route": [{"firewall": k, "routes": v} for k, v in per_route.items()],
        "routes_total": len(s.get("routes") or []),
    }


@_tool
def lb_summary(name: str, namespace: str | None = None) -> str:
    """Compact security/routing digest of one HTTP load balancer: domains, state, VIP, certificate,
    origin pools, routes, WAF, rate limiting, service policies, bot defense, IP reputation,
    trusted/blocked clients, client-IP source, last modified. Prefer this over get_object for LBs."""
    ns = _ns(namespace)
    d = _get(f"config/namespaces/{ns}/http_loadbalancers/{name}")
    s = d.get("spec") or {}
    sm = d.get("system_metadata") or {}

    def pick(*keys: str) -> dict:
        return {k: _refs(s[k]) for k in keys if k in s}

    cert = s.get("auto_cert_info") or {}
    summary = {
        "name": name, "namespace": ns,
        "modified": sm.get("modification_timestamp"), "modified_by": sm.get("modifier") or sm.get("creator_id"),
        "domains": s.get("domains"), "state": s.get("state"),
        "vip": [i.get("ip_address") for i in s.get("dns_info") or []],
        "certificate": {
            "state": s.get("cert_state"), "expires": s.get("downstream_tls_certificate_expiration_timestamps"),
            "issuer": cert.get("auto_cert_issuer"),
        },
        "default_pools": _refs([p.get("pool") for p in s.get("default_route_pools") or []]),
        "routes": len(s.get("routes") or []),
        "waf": _waf_summary(s),
        "rate_limit": pick("api_rate_limit", "rate_limit", "disable_rate_limit"),
        "service_policies": pick("active_service_policies", "service_policies_from_namespace", "no_service_policies"),
        "bot_defense": "disabled" if "disable_bot_defense" in s else _refs(s.get("bot_defense")),
        "ip_reputation": "enabled" if "enable_ip_reputation" in s else "disabled",
        "malicious_user_detection": "enabled" if "enable_malicious_user_detection" in s else "disabled",
        "client_ip_source": pick("user_id_client_ip", "user_identification", "enable_trust_client_ip_headers",
                                 "disable_trust_client_ip_headers"),
        "blocked_clients": [c.get("ip_prefix") or c.get("as_number") or c.get("metadata", {}).get("name")
                            for c in s.get("blocked_clients") or []],
        "trusted_clients": [c.get("ip_prefix") or c.get("as_number") or c.get("metadata", {}).get("name")
                            for c in s.get("trusted_clients") or []],
        "ddos": pick("l7_ddos_protection", "ddos_mitigation_rules"),
    }
    return _out(summary)


@_tool
def cert_expiry(namespace: str | None = None, warn_days: int = 30) -> str:
    """Certificate state and expiry for every HTTP load balancer, in one namespace or (namespace="all")
    every namespace you can see. Flags anything expiring within `warn_days` or not CertificateValid."""
    if namespace == "all":
        names = [i.get("name") for i in _get("web/namespaces").get("items", [])]
    else:
        names = [_ns(namespace)]
    now = dt.datetime.now(dt.timezone.utc)
    rows, errors = [], {}
    for ns in names:
        try:
            items = _get(f"config/namespaces/{ns}/http_loadbalancers", {"report_fields": ""}).get("items", [])
        except Exception as e:  # noqa: BLE001
            errors[ns] = str(e)[:150]
            continue
        for i in items:
            s = i.get("get_spec") or {}
            exp = (s.get("downstream_tls_certificate_expiration_timestamps") or [None])[0]
            days = None
            if exp:
                days = (dt.datetime.fromisoformat(exp.replace("Z", "+00:00")) - now).days
            state = s.get("cert_state")
            rows.append({
                "namespace": ns, "lb": i.get("name"), "domains": s.get("domains"), "state": state,
                "expires": exp, "days_left": days,
                "attention": bool((days is not None and days < warn_days) or (state and state != "CertificateValid")),
            })
    rows.sort(key=lambda r: (r["days_left"] is None, r["days_left"] or 0))
    return _out({"load_balancers": rows, "skipped_namespaces": errors})


# ---------------------------------------------------------------- audit & alerts

_READ_POST = re.compile(r"/(metrics|access_logs|app_security|audit_logs|alerts|graph|data|status|evaluate|"
                        r"suggest|query|list|get_|search|top|report|validate|api_endpoints|swagger)", re.I)


@_tool
def audit_logs(
    minutes: int = 1440,
    object_filter: str | None = None,
    user: str | None = None,
    changes_only: bool = True,
    limit: int = 50,
    namespace: str | None = None,
) -> str:
    """Who did what in the F5 XC console/API (audit trail). Default: configuration changes
    (create/replace/delete) in the last 24h, newest first.

    object_filter: substring of the API path, e.g. a kind ("rate_limiter") or object name ("my-lb").
    user: substring of the user email. changes_only=False also shows reads/queries.
    """
    ns = _ns(namespace)
    s, e = _window(minutes, None, None)
    q = f'{{req_path=~".*{re.escape(object_filter)}.*"}}' if object_filter else "{}"
    resp = _query_post(f"data/namespaces/{ns}/audit_logs",
                       {"namespace": ns, "query": q, "start_time": s, "end_time": e, "scroll": False, "limit": 500})
    rows = []
    for x in _loads(resp.get("logs")):
        if not isinstance(x, dict):
            continue
        method, path = x.get("method", ""), (x.get("req_path") or "").split("?")[0]
        if changes_only and not (method in ("PUT", "DELETE", "PATCH") or (method == "POST" and not _READ_POST.search(path))):
            continue
        if user and user.lower() not in (x.get("user") or "").lower():
            continue
        rows.append({"time": x.get("time") or x.get("@timestamp"), "user": x.get("user"), "method": method,
                     "path": path, "rsp_code": x.get("rsp_code"), "src_ip": x.get("src_ip")})
    rows.sort(key=lambda r: r["time"] or "", reverse=True)
    return _out({"window": {"start": s, "end": e}, "scanned": resp.get("total_hits"), "matched": len(rows),
                 "entries": rows[: min(limit, 200)]})


@_tool
def alerts(namespace: str | None = None, active_only: bool = True) -> str:
    """Current F5 XC alerts (security, origin health, certificates, etc.) for a namespace."""
    ns = _ns(namespace)
    raw = _get(f"data/namespaces/{ns}/alerts").get("data") or "[]"
    items = json.loads(raw) if isinstance(raw, str) else raw
    rows = []
    for a in items or []:
        lab, ann = a.get("labels") or {}, a.get("annotations") or {}
        active = (a.get("endsAt") or "").startswith("0001") or (a.get("status") or {}).get("state") == "active"
        if active_only and not active:
            continue
        rows.append({"alert": lab.get("alertname"), "severity": lab.get("severity"), "group": lab.get("group"),
                     "description": ann.get("description"), "since": a.get("startsAt"), "active": active})
    return _out({"count": len(rows), "alerts": rows})


# ---------------------------------------------------------------- prompts (clients that support MCP prompts)


@mcp.prompt()
def investigate_spike(lb: str, namespace: str = "") -> str:
    """Investigate a traffic spike or error surge on a load balancer."""
    ns = f' in namespace "{namespace}"' if namespace else ""
    return (f'Investigate unusual traffic on HTTP load balancer "{lb}"{ns} using the f5xc tools:\n'
            "1. traffic_timeline (last 2h) to see when it started, then traffic_overview for the last 15 minutes.\n"
            "2. compare_windows on SRC_IP, then REQ_PATH and RSP_CODE, against yesterday.\n"
            "3. ip_lookup on the top 1-3 new or grown source IPs.\n"
            "4. origin_health to rule origin problems in or out, and explain_lb to see rate limiting / WAF / policies.\n"
            "5. alerts and audit_logs (last 24h) for related alerts or recent config changes.\n"
            "Finish with: what changed, who/what is the source, impact (4xx/5xx), and read-only recommendations.")


@mcp.prompt()
def review_protection(lb: str, namespace: str = "") -> str:
    """Review the security posture of a load balancer (WAF, rate limits, bot, policies, certificate)."""
    ns = f' in namespace "{namespace}"' if namespace else ""
    return (f'Review the protection of HTTP load balancer "{lb}"{ns}: run lb_summary, then security_events '
            "(last 24h, aggregate_field=SEC_EVENT_NAME), alerts, and cert_expiry. Report gaps (no WAF, no rate "
            "limit, blocked/trusted client lists, client IP source), with evidence and suggested next steps.")


@mcp.prompt()
def who_changed(object_name: str, namespace: str = "") -> str:
    """Find who changed an F5 XC object and when."""
    ns = f' in namespace "{namespace}"' if namespace else ""
    return (f'Use audit_logs with object_filter="{object_name}"{ns} (last 7 days: minutes=10080) to list who '
            "changed it and when, then get_object to show its current config.")
