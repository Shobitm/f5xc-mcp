"""Investigation tools: timelines, origin health, security overview, search and reference resolution."""

from __future__ import annotations

import concurrent.futures as cf
import datetime as dt
import ipaddress
import json
import statistics
from typing import Any

from .extra import _lb_query, _multi_agg
from .server import _get, _loads, _ns, _out, _query_post, _tool, _window

_FMT = "%Y-%m-%dT%H:%M:%SZ"


def _auto_step(minutes: int) -> str:
    if minutes <= 60:
        return "1m"
    if minutes <= 360:
        return "5m"
    if minutes <= 1440:
        return "15m"
    return "1h"


def _pool(fn, items, workers: int = 8) -> list:
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(fn, items))


# ---------------------------------------------------------------- timeline


@_tool
def traffic_timeline(
    lb: str | None = None,
    query: str | None = None,
    minutes: int = 60,
    step: str | None = None,
    split_field: str = "RSP_CODE_CLASS",
    source: str = "access_logs",
    start_time: str | None = None,
    end_time: str | None = None,
    namespace: str | None = None,
) -> str:
    """Requests over time, split by a field (default response class 2xx/4xx/5xx). Answers "when did
    it start / stop?". step: 1m, 5m, 15m, 1h (auto from the window if omitted).
    source="security_events" plots security events instead (split e.g. by SEC_EVENT_NAME)."""
    ns = _ns(namespace)
    s, e = _window(minutes, start_time, end_time)
    span = int((dt.datetime.strptime(e, _FMT) - dt.datetime.strptime(s, _FMT)).total_seconds() // 60)
    step = step or _auto_step(span)
    path = "app_security/events" if source == "security_events" else "access_logs"
    body = {
        "namespace": ns, "query": _lb_query(lb, query), "start_time": s, "end_time": e, "scroll": False, "limit": 1,
        "aggs": {"t": {"date_aggregation": {"field": "@timestamp", "step": step, "sub_aggs": {
            "s": {"field_aggregation": {"field": split_field, "topk": 6}}}}}},
    }
    resp = _query_post(f"data/namespaces/{ns}/{path}", body)
    buckets = (((resp.get("aggs") or {}).get("t") or {}).get("date_aggregation") or {}).get("buckets") or []
    rows = []
    for b in buckets:
        t = dt.datetime.fromtimestamp(int(b.get("time", 0)) / 1000, dt.timezone.utc).strftime(_FMT)
        sub = (((b.get("sub_aggs") or {}).get("s") or {}).get("field_aggregation") or {}).get("buckets") or []
        rows.append({"t": t, "total": int(b.get("count", 0)), **{x["key"]: int(x["count"]) for x in sub}})
    peak = max(rows, key=lambda r: r["total"], default=None)
    return _out({"window": {"start": s, "end": e, "step": step}, "split": split_field,
                 "peak": peak, "series": rows})


# ---------------------------------------------------------------- origins


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    vals = sorted(vals)
    return round(vals[min(len(vals) - 1, int(round(p * (len(vals) - 1))))], 3)


@_tool
def origin_health(lb: str | None = None, query: str | None = None, minutes: int = 15, top: int = 5,
                  namespace: str | None = None) -> str:
    """Are the backends (origins) healthy? Per origin (DST): requests, response classes, upstream
    error details (response_timeout, upstream_reset..., no_healthy_upstream) and latency
    (p50/p95 time-to-first-byte from origin and total duration, sampled from up to 200 log lines)."""
    ns = _ns(namespace)
    s, e = _window(minutes, None, None)
    q = _lb_query(lb, query)
    overall = _multi_agg(ns, "access_logs", q, ["DST", "RSP_CODE_DETAILS", "RSP_CODE_CLASS"], s, e, max(top, 10))

    def per_origin(dst: str) -> dict:
        sel = q[:-1] + ("," if q != "{}" else "") + f'dst="{dst}"}}'
        d = _multi_agg(ns, "access_logs", sel, ["RSP_CODE_CLASS", "RSP_CODE_DETAILS"], s, e, 6)
        return {"origin": dst, "requests": d["total_hits"], "classes": {b["key"]: b["count"] for b in d["RSP_CODE_CLASS"]},
                "details": {b["key"]: b["count"] for b in d["RSP_CODE_DETAILS"] if b["key"] != "via_upstream"}}

    origins = _pool(per_origin, [b["key"] for b in overall["DST"][:top]])
    # latency sample
    sample = _query_post(f"data/namespaces/{ns}/access_logs", {"namespace": ns, "query": q, "start_time": s,
                                                               "end_time": e, "scroll": False, "limit": 200})
    lat: dict[str, dict[str, list[float]]] = {}
    for x in _loads(sample.get("logs")):
        if not isinstance(x, dict):
            continue
        d = lat.setdefault(x.get("dst", "?"), {"ttfb": [], "dur": []})
        for key, bucket in (("time_to_first_upstream_rx_byte", "ttfb"), ("duration_with_no_data_tx_delay", "dur")):
            try:
                d[bucket].append(float(x[key]))
            except (KeyError, TypeError, ValueError):
                pass
    for o in origins:
        d = lat.get(o["origin"], {"ttfb": [], "dur": []})
        o["latency_s"] = {"samples": len(d["dur"]), "ttfb_p50": _pct(d["ttfb"], .5), "ttfb_p95": _pct(d["ttfb"], .95),
                          "total_p50": _pct(d["dur"], .5), "total_p95": _pct(d["dur"], .95),
                          "total_max": round(max(d["dur"]), 3) if d["dur"] else None}
        err = sum(v for k, v in o["classes"].items() if k == "5xx")
        o["error_rate_5xx"] = round(err / o["requests"], 4) if o["requests"] else None
    return _out({"window": {"start": s, "end": e}, "total": overall["total_hits"],
                 "response_details": overall["RSP_CODE_DETAILS"], "origins": origins,
                 "note": "via_upstream = origin answered; response_timeout/upstream_reset/no_healthy_upstream = origin trouble"})


# ---------------------------------------------------------------- security


SEC_FIELDS = ["SEC_EVENT_NAME", "ACTION", "ATTACK_TYPE", "VIOLATION", "SIGNATURE_ID", "BOT_CLASSIFICATION",
              "BOT_NAME", "THREAT_CAMPAIGN", "SRC_IP", "COUNTRY"]


@_tool
def security_overview(lb: str | None = None, query: str | None = None, minutes: int = 60, topk: int = 8,
                      namespace: str | None = None) -> str:
    """One-call security picture: event types (WAF, rate limiting, policy, malicious user, bot),
    allow vs block, top attack types, WAF violations and signature IDs, bot classes/names, threat
    campaigns, top source IPs and countries, plus the most-BLOCKED clients."""
    ns = _ns(namespace)
    s, e = _window(minutes, None, None)
    q = _lb_query(lb, query)
    allq = _multi_agg(ns, "app_security/events", q, SEC_FIELDS, s, e, topk)
    bq = q[:-1] + ("," if q != "{}" else "") + 'action="block"}'
    blocked = _multi_agg(ns, "app_security/events", bq, ["SRC_IP", "SEC_EVENT_NAME", "COUNTRY"], s, e, topk)
    return _out({"window": {"start": s, "end": e}, "events": allq.pop("total_hits"), **allq,
                 "blocked": {"total": blocked.pop("total_hits"), **blocked},
                 "note": "action=allow on WAF events usually means the firewall is in monitoring/report mode"})


# ---------------------------------------------------------------- find


FIND_KINDS = ["http_loadbalancers", "tcp_loadbalancers", "origin_pools", "ip_prefix_sets", "service_policys",
              "rate_limiters", "rate_limiter_policys", "app_firewalls", "healthchecks"]


def _paths(o: Any, needle: str, ip: Any, prefix: str = "") -> list[str]:
    """Return JSON paths whose key/value contains `needle` (or whose CIDR/IP contains `ip`)."""
    hits: list[str] = []
    if isinstance(o, dict):
        for k, v in o.items():
            hits += _paths(v, needle, ip, f"{prefix}.{k}" if prefix else k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            hits += _paths(v, needle, ip, f"{prefix}[{i}]")
    elif o is not None:
        sv = str(o)
        if needle in sv.lower():
            hits.append(f"{prefix}={sv[:120]}")
        elif ip is not None:
            try:
                net = ipaddress.ip_network(sv, strict=False)
                if ip in net and net.prefixlen > 0:
                    hits.append(f"{prefix}={sv} (contains {ip})")
            except ValueError:
                pass
    return hits


@_tool
def find(text: str, namespace: str | None = "all", kinds: list[str] | None = None, limit: int = 50) -> str:
    """Search config across namespaces: which LB serves a domain, which object references a name,
    which prefix set / blocked or trusted list / origin contains an IP (CIDR-aware).
    Searches names and full specs of: http/tcp load balancers, origin pools, IP prefix sets, service
    policies, rate limiters, rate limiter policies, app firewalls, health checks."""
    needle = text.strip().lower()
    try:
        ip = ipaddress.ip_address(needle)
    except ValueError:
        ip = None
    namespaces = ([i.get("name") for i in _get("web/namespaces").get("items", [])]
                  if namespace in (None, "all") else [_ns(namespace)])
    jobs = [(ns, k) for ns in namespaces for k in (kinds or FIND_KINDS)]

    def scan(job: tuple[str, str]) -> tuple[list[dict], str | None]:
        ns, kind = job
        try:
            items = _get(f"config/namespaces/{ns}/{kind}", {"report_fields": ""}).get("items", [])
        except Exception as ex:  # noqa: BLE001 - 403/404 for a kind or namespace is normal
            return [], f"{ns}/{kind}: {str(ex)[:80]}"
        out = []
        for i in items:
            name = i.get("name", "")
            where = (["name"] if needle in name.lower() else []) + _paths(i.get("get_spec") or {}, needle, ip)
            if where:
                out.append({"namespace": ns, "kind": kind, "name": name, "matches": where[:5]})
        return out, None

    results, skipped = [], []
    for found, err in _pool(scan, jobs):
        results += found
        if err and "403" not in err and "404" not in err:
            skipped.append(err)
    return _out({"query": text, "searched": len(jobs), "matched": len(results), "results": results[:limit],
                 "errors": skipped[:10]})


# ---------------------------------------------------------------- explain_lb


_REF_KIND = {
    "pool": "origin_pools", "pools": "origin_pools", "app_firewall": "app_firewalls",
    "rate_limiter": "rate_limiters", "rate_limiters": "rate_limiters", "ref_rate_limiter": "rate_limiters",
    "policies": "service_policys", "ref_policy": "service_policys", "ref_prefix_set": "ip_prefix_sets",
    "rate_limiter_policy": "rate_limiter_policys", "policy": "rate_limiter_policys",
    "ip_prefix_set": "ip_prefix_sets", "prefix_sets": "ip_prefix_sets", "ref": "ip_prefix_sets",
    "healthcheck": "healthchecks", "user_identification": "user_identifications",
}


def _collect_refs(o: Any, parent: str = "", path: str = "", out: dict | None = None) -> dict:
    """Find {name, namespace[, tenant]} references; infer the kind from the parent key."""
    out = {} if out is None else out
    if isinstance(o, dict):
        if "name" in o and "namespace" in o and len(o) <= 5 and not isinstance(o["name"], dict):
            kind = _REF_KIND.get(parent)
            if kind:
                key = (kind, o.get("namespace") or "", o["name"])
                out.setdefault(key, []).append(path)
            return out
        for k, v in o.items():
            _collect_refs(v, k, f"{path}.{k}" if path else k, out)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            _collect_refs(v, parent, f"{path}[{i}]", out)
    return out


def _brief(kind: str, spec: dict) -> dict:
    if kind == "origin_pools":
        servers = []
        for srv in spec.get("origin_servers") or []:
            for t, v in srv.items():
                if t != "labels" and isinstance(v, dict):
                    servers.append(f"{t}:{v.get('ip') or v.get('dns_name') or v.get('service_name') or v.get('name') or '?'}")
        return {"servers": servers, "port": spec.get("port"), "tls": "use_tls" in spec,
                "healthchecks": [h.get("name") for h in spec.get("healthcheck") or []],
                "lb_algorithm": spec.get("loadbalancer_algorithm")}
    if kind == "app_firewalls":
        mode = "blocking" if "blocking" in spec else "monitoring" if "monitoring" in spec else "?"
        return {"mode": mode, "settings": [k for k in spec if k not in ("blocking", "monitoring")][:12]}
    if kind == "rate_limiters":
        return {"limits": spec.get("limits"), "user_identification": spec.get("user_identification")}
    if kind == "ip_prefix_sets":
        p = spec.get("prefix") or spec.get("ipv4_prefixes") or []
        return {"prefixes": len(p), "sample": [x if isinstance(x, str) else x.get("ipv4_prefix") for x in p[:10]]}
    if kind == "service_policys":
        rules = (spec.get("rule_list") or {}).get("rules") or []
        return {"algo": spec.get("algo"), "rules": len(rules),
                "mode": [k for k in spec if k in ("allow_all_requests", "deny_all_requests", "allow_list", "deny_list", "rule_list")]}
    if kind == "rate_limiter_policys":
        return {"rules": len((spec.get("rules") or [])), "server_name": spec.get("server_name")}
    return {"keys": list(spec)[:10]}


@_tool
def explain_lb(name: str, namespace: str | None = None) -> str:
    """Resolve everything an HTTP load balancer depends on, in one tree: origin pools (servers,
    ports, health checks), app firewalls (mode, per route), rate limiters and rate-limiter policies
    (limits), service policies, IP prefix sets, and where each is referenced (route/rule path)."""
    ns = _ns(namespace)
    lb = _get(f"config/namespaces/{ns}/http_loadbalancers/{name}")
    refs = _collect_refs(lb.get("spec") or {})
    # one level deeper: pools -> healthchecks, policies -> prefix sets
    def fetch(key: tuple[str, str, str]) -> tuple[tuple, dict]:
        kind, rns, rname = key
        try:
            obj = _get(f"config/namespaces/{rns or ns}/{kind}/{rname}")
            return key, {"spec": obj.get("spec") or {}}
        except Exception as ex:  # noqa: BLE001
            return key, {"error": str(ex)[:150]}

    fetched = dict(_pool(fetch, list(refs)))
    for key, val in list(fetched.items()):
        for sub, paths in _collect_refs(val.get("spec") or {}).items():
            if sub not in refs:
                refs[sub] = [f"{key[0]}/{key[2]}:{p}" for p in paths]
    missing = [k for k in refs if k not in fetched]
    fetched.update(dict(_pool(fetch, missing)))
    tree: dict[str, list] = {}
    for (kind, rns, rname), paths in sorted(refs.items()):
        val = fetched.get((kind, rns, rname), {})
        entry = {"name": f"{rns or ns}/{rname}", "used_at": sorted(set(paths))[:6] + (["..."] if len(set(paths)) > 6 else [])}
        entry.update({"error": val["error"]} if "error" in val else _brief(kind, val.get("spec") or {}))
        tree.setdefault(kind, []).append(entry)
    s = lb.get("spec") or {}
    return _out({"lb": f"{ns}/{name}", "domains": s.get("domains"), "routes": len(s.get("routes") or []),
                 "depends_on": tree})
