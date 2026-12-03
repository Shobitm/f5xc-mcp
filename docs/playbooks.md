# Investigation playbooks

Use these steps in any MCP client or run each example with `f5xc-mcp call` before the tool name. Use the same namespace, load balancer, and time window when comparing results. Start with summaries and short windows (typically 5–60 minutes), then narrow the selector before requesting individual records. [Tool reference](tools.md) · [Query syntax](queries.md)

## Traffic spike or 429 surge

1. `traffic_timeline lb=my-lb namespace=my-namespace minutes=120` — find when it started and peaked.
2. `traffic_overview lb=my-lb namespace=my-namespace minutes=15` — check request volume, requests per minute, and the mix of 429s, other 4xx, and 5xx responses.
3. `compare_windows lb=my-lb namespace=my-namespace minutes=15 field=RSP_CODE` — compare with the same time yesterday. Repeat with `field=SRC_IP` and `field=REQ_PATH` to find the biggest increases. Buckets outside either window’s top-k can skew deltas.
4. `access_log_aggregate namespace=my-namespace minutes=15 field=SRC_IP 'query={vh_name="ves-io-http-loadbalancer-my-lb",rsp_code="429"}'` — for a 429 surge, find sources receiving the most 429s. Repeat with `field=REQ_PATH` if needed.
5. `ip_lookup ip=203.0.113.10 namespace=my-namespace minutes=15` — inspect a leading source’s paths, status codes, and security events. Substitute a source from the previous results.

## Is my rate limit working?

1. `explain_lb name=my-lb namespace=my-namespace` — see the referenced rate limiters and their limits in one call (or `lb_summary` for the inline settings). and how client identity is determined.
2. `access_log_aggregate namespace=my-namespace minutes=15 field=RSP_CODE_DETAILS 'query={vh_name="ves-io-http-loadbalancer-my-lb",rsp_code="429"}'` — check response details for the source of the 429s.
3. `security_events namespace=my-namespace minutes=15 aggregate_field=SEC_EVENT_TYPE 'query={vh_name="ves-io-http-loadbalancer-my-lb"}'` — look for rate-limit events in the same window. Correlate them with 429s. If traffic did not reach the configured threshold or the source of the 429s is unclear, report enforcement as unverified.

## WAF and security events review

1. `security_overview lb=my-lb namespace=my-namespace minutes=60` — one call for event types, allow/block, attack types, violations, signatures, bots and top blocked clients. The steps below drill into detail.
2. `lb_summary name=my-lb namespace=my-namespace` — identify the WAF policy and related bot and service policies.
3. `security_events namespace=my-namespace minutes=60 aggregate_field=SEC_EVENT_TYPE 'query={vh_name="ves-io-http-loadbalancer-my-lb"}'` — identify the main event types and volumes.
4. `security_events namespace=my-namespace minutes=60 aggregate_field=SEC_EVENT_NAME 'query={vh_name="ves-io-http-loadbalancer-my-lb",sec_event_type="waf_sec_event"}'` — find the most frequent WAF event names. If you need disposition, rerun with `limit=10` in place of `aggregate_field` and inspect event actions where available.

## Errors or slowness: origin or edge?

1. `origin_health lb=my-lb namespace=my-namespace minutes=15` — per-origin 5xx rate, upstream error details and latency p50/p95.
2. `traffic_timeline lb=my-lb namespace=my-namespace minutes=120 split_field=RSP_CODE_DETAILS` — when the errors began and which kind.
3. `explain_lb name=my-lb namespace=my-namespace` — origin servers, ports and health checks behind the failing origin.
4. Edge decisions (`blocked_by_waf`, `ext_authz_denied`, `route_not_found`, rate-limit 429s) are not origin failures; follow the WAF or rate-limit playbook instead.

## Where is this domain / IP / object used?

1. `find text=shop.example.com` (or an IP, CIDR-aware, or an object name) — every LB, pool, prefix set, policy or limiter that contains it, with the matching spec path.
2. `explain_lb name=<matched-lb>` to see the rest of that LB's dependencies.

## Who changed an object?

1. `audit_logs namespace=my-namespace object_filter=/http_loadbalancers/my-lb minutes=60` — look for the actor, UTC time, method, exact path, and response code. Widen the window if needed. Count successful responses as evidence of changes and note failed attempts separately.
2. `get_object kind=http_loadbalancers name=my-lb namespace=my-namespace` — compare the current configuration and modification time with the audit entries. If needed, use `lb_summary name=my-lb namespace=my-namespace` for a compact view of the current LB settings.

## One suspicious IP

1. `ip_lookup ip=203.0.113.10 namespace=my-namespace minutes=30` — check volume, LBs and paths hit, response codes, and associated security events. Check `security_events.error` for gaps in event coverage.
2. `access_log_search namespace=my-namespace minutes=30 limit=10 'query={src_ip="203.0.113.10"}'` — if you need individual requests, look for repeated paths, status codes, and timing in a small sample.
3. `lb_summary name=my-lb namespace=my-namespace` — for an affected LB, check client IP settings and trusted clients when interpreting the source address.

## Certificate expiry sweep

1. `cert_expiry namespace=all warn_days=30` — prioritize entries marked `attention` and check `days_left` and certificate state. Record any `skipped_namespaces` as coverage gaps.
2. `lb_summary name=my-lb namespace=my-namespace` — confirm each flagged LB’s certificate state, expiry, and affected domains. Treat missing expiry values as unknown.

## Morning health check

1. `alerts namespace=my-namespace` — review active alerts by severity, description, and start time. Repeat for each namespace in scope.
2. `cert_expiry namespace=all` — check upcoming expiries, unhealthy states, and skipped namespaces.
3. `traffic_overview lb=my-lb namespace=my-namespace minutes=15 topk=5` — check request volume and response codes for each LB in scope. Use `compare_windows lb=my-lb namespace=my-namespace minutes=15 field=RSP_CODE` if a change needs quantifying.

## Present findings

State what changed, the likely source, and the observed impact. Include the namespace, LB or object, UTC window, and the tool output that supports each claim, such as request counts, status codes, or a timestamped audit entry. Label inferences and coverage gaps. Give read-only recommendations, such as which policy, alert, or time window to review next.
