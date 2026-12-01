# Tool reference

## Table of contents

- [Which tool should I use?](#which-tool-should-i-use)
- Configuration: [`list_namespaces`](#list_namespaces), [`list_objects`](#list_objects), [`get_object`](#get_object), [`lb_summary`](#lb_summary)
- Traffic: [`traffic_overview`](#traffic_overview), [`compare_windows`](#compare_windows), [`ip_lookup`](#ip_lookup), [`access_log_aggregate`](#access_log_aggregate), [`access_log_search`](#access_log_search)
- Security and operations: [`security_events`](#security_events), [`audit_logs`](#audit_logs), [`alerts`](#alerts), [`cert_expiry`](#cert_expiry)
- Other: [`raw_get`](#raw_get), [`report_issue`](#report_issue), [MCP prompts](#mcp-prompts)

## Which tool should I use?

| Question | Tool |
| --- | --- |
| Which namespaces can my credentials see? | [`list_namespaces`](#list_namespaces) |
| What objects of this kind exist? | [`list_objects`](#list_objects) |
| What is this object's current configuration? | [`get_object`](#get_object) |
| How is this HTTP load balancer routed and protected? | [`lb_summary`](#lb_summary) |
| What does traffic on this LB look like right now? | [`traffic_overview`](#traffic_overview) |
| What changed compared with the same time yesterday? | [`compare_windows`](#compare_windows) |
| What did this client IP hit or trigger? | [`ip_lookup`](#ip_lookup) |
| Which values account for the most matching requests? | [`access_log_aggregate`](#access_log_aggregate) |
| What do individual requests look like? | [`access_log_search`](#access_log_search) |
| What security events fired, and how often? | [`security_events`](#security_events) |
| Who changed this object and when? | [`audit_logs`](#audit_logs) |
| What alerts are active? | [`alerts`](#alerts) |
| Which LB certificates need attention? | [`cert_expiry`](#cert_expiry) |
| How do I read an API endpoint directly? | [`raw_get`](#raw_get) |
| How do I collect details for a tool bug? | [`report_issue`](#report_issue) |

Run `f5xc-mcp call <tool> key=value ...`. The CLI parses each value as JSON when possible and otherwise uses it as text. For example, `minutes=60` is an integer, `active_only=false` is a boolean, and `'params={"report_fields":""}'` is an object. Quote selector arguments as shown below. When a tool takes `namespace`, omitting it uses `F5XC_NAMESPACE` and requires that variable to be set. `None` denotes an omitted optional value. Output snippets are illustrative excerpts. See the [query guide](queries.md) for selectors, windows, and field names.

## `list_namespaces`

Lists the names of namespaces visible to your credentials.

**Use it when** you need a namespace for another tool.

| Name | Default | Meaning |
| --- | --- | --- |
| — | — | No parameters. |

**Prompt** “Which namespaces can I see?”

```sh
f5xc-mcp call list_namespaces
```

```json
["my-namespace"]
```

## `list_objects`

Lists names, labels, and descriptions for configuration objects of one kind.

**Use it when** you need object names before fetching a specific configuration.

| Name | Default | Meaning |
| --- | --- | --- |
| `kind` | Required | API collection name, such as `http_loadbalancers`, `origin_pools`, or `rate_limiters`. |
| `namespace` | `None` | Namespace to list. Use `shared` for shared objects. |

**Prompt** “List the HTTP load balancers in my-namespace.”

```sh
f5xc-mcp call list_objects kind=http_loadbalancers namespace=my-namespace
```

```json
[{"name":"my-lb","labels":{},"description":""}]
```

## `get_object`

Returns an object's metadata, spec, and creation and modification timestamps.

**Use it when** you need to inspect the current configuration of a named object.

| Name | Default | Meaning |
| --- | --- | --- |
| `kind` | Required | API collection name. |
| `name` | Required | Object name. |
| `namespace` | `None` | Namespace containing the object. |

**Prompt** “Show the configuration and timestamps for my-lb in my-namespace.”

```sh
f5xc-mcp call get_object kind=http_loadbalancers name=my-lb namespace=my-namespace
```

```json
{"metadata":{"name":"my-lb"},"spec":{"domains":["example.com"]},"created":"2026-01-01T00:00:00Z","modified":"2026-01-02T00:00:00Z"}
```

## `lb_summary`

Summarizes an HTTP load balancer's routing, protection, certificate, and last modification.

**Use it when** you want a quick view of domains, VIPs, pools, routes, WAF, rate limiting, service policies, bot defense, or client IP settings.

| Name | Default | Meaning |
| --- | --- | --- |
| `name` | Required | HTTP load balancer name. |
| `namespace` | `None` | Namespace containing the LB. |

**Prompt** “Summarize routing and protection for my-lb in my-namespace.”

```sh
f5xc-mcp call lb_summary name=my-lb namespace=my-namespace
```

```json
{"name":"my-lb","namespace":"my-namespace","domains":["example.com"],"vip":["203.0.113.10"],"routes":2,"waf":"disabled"}
```

## `traffic_overview`

Returns request totals, requests per minute, and top response classes and codes, IPs, paths, hosts, countries, ASNs, and methods.

**Use it when** you need a quick traffic snapshot for an LB or selector.

| Name | Default | Meaning |
| --- | --- | --- |
| `lb` | `None` | HTTP LB name used to build a `vh_name` selector. |
| `query` | `None` | Label selector. A nonempty value overrides `lb`. Omitting both uses `{}`. |
| `minutes` | `15` | Window length when `start_time` is omitted. |
| `start_time` | `None` | Explicit UTC start. |
| `end_time` | `None` | Explicit UTC end. Omission uses current UTC time. |
| `topk` | `10` | Maximum buckets per field. |
| `namespace` | `None` | Namespace to search. |

**Prompt** “Summarize traffic for my-lb in my-namespace over the last 15 minutes.”

```sh
f5xc-mcp call traffic_overview lb=my-lb namespace=my-namespace minutes=15
```

```json
{"total_hits":900,"requests_per_min":60.0,"RSP_CODE":[{"key":"200","count":880}]}
```

## `compare_windows`

Compares two equal-length traffic windows for one access-log field and sorts buckets by largest count increase.

**Use it when** you want to find which IPs, paths, or status codes grew during a spike. A bucket outside either window's top-k is treated as zero in that window.

| Name | Default | Meaning |
| --- | --- | --- |
| `field` | `SRC_IP` | Uppercase access-log field to group by. |
| `lb` | `None` | HTTP LB name used to build a `vh_name` selector. |
| `query` | `None` | Label selector. A nonempty value overrides `lb`. Omitting both uses `{}`. |
| `minutes` | `15` | Length of each window. The current window ends now. |
| `baseline_minutes_ago` | `1440` | How many minutes ago the baseline window ends. |
| `topk` | `20` | Maximum buckets fetched per window and maximum rows returned. |
| `namespace` | `None` | Namespace to search. |

**Prompt** “Which source IPs grew the most on my-lb in my-namespace over the last 15 minutes compared with the same time yesterday?”

```sh
f5xc-mcp call compare_windows field=SRC_IP lb=my-lb namespace=my-namespace minutes=15 baseline_minutes_ago=1440
```

```json
{"field":"SRC_IP","total_now":900,"total_baseline":600,"total_ratio":1.5,"rows":[{"key":"203.0.113.10","now":180,"baseline":30,"delta":150,"ratio":6.0}]}
```

## `ip_lookup`

Summarizes a client's access logs and security events using up to ten buckets per field.

**Use it when** you want to see which LBs, hosts, and paths an IP hit, its response codes and geography, and what security events it triggered. A failed security query appears under `security_events.error` alongside the traffic results.

| Name | Default | Meaning |
| --- | --- | --- |
| `ip` | Required | Client IP matched against `src_ip`. |
| `minutes` | `60` | Lookback in minutes. |
| `namespace` | `None` | Namespace to search. |

**Prompt** “What did 203.0.113.10 hit or trigger in my-namespace in the last hour?”

```sh
f5xc-mcp call ip_lookup ip=203.0.113.10 namespace=my-namespace minutes=60
```

```json
{"ip":"203.0.113.10","traffic":{"total_hits":120},"security_events":{"total_hits":2}}
```

## `access_log_aggregate`

Returns matching request totals and top-k counts for one access-log field.

**Use it when** you need counts grouped by IP, host, path, response code, or another access-log field.

| Name | Default | Meaning |
| --- | --- | --- |
| `field` | Required | Uppercase access-log field to group by. |
| `query` | `{}` | Label selector. `{}` applies no label filters. |
| `minutes` | `15` | Window length when `start_time` is omitted. |
| `start_time` | `None` | Explicit UTC start. |
| `end_time` | `None` | Explicit UTC end. Omission uses current UTC time. |
| `topk` | `20` | Maximum buckets returned. |
| `namespace` | `None` | Namespace to search. |

**Prompt** “Show the top source IPs receiving 429s on my-lb in my-namespace over the last hour.”

```sh
f5xc-mcp call access_log_aggregate namespace=my-namespace field=SRC_IP minutes=60 \
  'query={vh_name="ves-io-http-loadbalancer-my-lb",rsp_code="429"}'
```

```json
{"total_hits":42,"buckets":[{"key":"203.0.113.10","count":30}]}
```

## `access_log_search`

Returns matching request totals and individual access-log entries.

**Use it when** you need to inspect the fields of specific requests.

| Name | Default | Meaning |
| --- | --- | --- |
| `query` | `{}` | Label selector. `{}` applies no label filters. |
| `minutes` | `15` | Window length when `start_time` is omitted. |
| `start_time` | `None` | Explicit UTC start. |
| `end_time` | `None` | Explicit UTC end. Omission uses current UTC time. |
| `limit` | `50` | Maximum entries requested, capped at `200`. |
| `namespace` | `None` | Namespace to search. |

**Prompt** “Show up to 10 recent access logs for 203.0.113.10 in my-namespace.”

```sh
f5xc-mcp call access_log_search namespace=my-namespace limit=10 'query={src_ip="203.0.113.10"}'
```

```json
{"total_hits":1,"logs":[{"src_ip":"203.0.113.10","authority":"example.com","req_path":"/api","rsp_code":"200"}]}
```

## `security_events`

Returns matching security-event totals and either individual events or top-k counts by field.

**Use it when** you need to investigate WAF, bot, rate-limit, or service-policy events.

| Name | Default | Meaning |
| --- | --- | --- |
| `query` | `{}` | Label selector. `{}` applies no label filters. |
| `minutes` | `60` | Window length when `start_time` is omitted. |
| `start_time` | `None` | Explicit UTC start. |
| `end_time` | `None` | Explicit UTC end. Omission uses current UTC time. |
| `limit` | `50` | Maximum raw events requested, capped at `200`. |
| `aggregate_field` | `None` | Uppercase security-event field to group by. Omit for raw events. |
| `topk` | `20` | Maximum buckets when aggregating. |
| `namespace` | `None` | Namespace to search. |

**Prompt** “Count security events by name for my-lb in my-namespace over the last hour.”

```sh
f5xc-mcp call security_events namespace=my-namespace aggregate_field=SEC_EVENT_NAME minutes=60 \
  'query={vh_name="ves-io-http-loadbalancer-my-lb"}'
```

```json
{"total_hits":12,"buckets":[{"key":"WAF","count":8}]}
```

## `audit_logs`

Returns an audit trail of console and API activity, newest first.

**Use it when** you need to trace configuration changes to a user and time. With `changes_only=true`, the tool keeps PUT, DELETE, PATCH, and POST requests it classifies as writes.

| Name | Default | Meaning |
| --- | --- | --- |
| `minutes` | `1440` | Lookback in minutes. |
| `object_filter` | `None` | API path substring, sent as a `req_path` regex. |
| `user` | `None` | Case-insensitive substring of the audit user field, filtered locally. |
| `changes_only` | `True` | Filter to likely writes. Set `false` to include reads and queries. |
| `limit` | `50` | Maximum entries returned after filtering, capped at `200`. The API request asks for up to `500` records. |
| `namespace` | `None` | Namespace to search. |

**Prompt** “Who changed my-lb in my-namespace in the last 24 hours?”

```sh
f5xc-mcp call audit_logs namespace=my-namespace object_filter=my-lb minutes=1440
```

```json
{"scanned":9,"matched":1,"entries":[{"time":"2026-01-02T00:00:00Z","user":"my-user","method":"PUT","path":"/api/config/namespaces/my-namespace/http_loadbalancers/my-lb","rsp_code":"200"}]}
```

## `alerts`

Lists namespace alerts with their severity, description, start time, and active state.

**Use it when** you want to check for current security, origin health, or certificate alerts.

| Name | Default | Meaning |
| --- | --- | --- |
| `namespace` | `None` | Namespace to check. |
| `active_only` | `True` | Keep active alerts only. Set `false` to include all alerts returned by the endpoint. |

**Prompt** “Show active alerts in my-namespace.”

```sh
f5xc-mcp call alerts namespace=my-namespace active_only=true
```

```json
{"count":1,"alerts":[{"alert":"my-alert","severity":"warning","active":true}]}
```

## `cert_expiry`

Lists certificate state and expiry for HTTP load balancers, earliest reported expiry first.

**Use it when** you want to identify upcoming expirations or invalid certificate states. The tool uses the first reported expiry per LB and lists namespaces whose LB listing failed under `skipped_namespaces`.

| Name | Default | Meaning |
| --- | --- | --- |
| `namespace` | `None` | Namespace to check. Pass `all` for every visible namespace. |
| `warn_days` | `30` | Sets `attention` when `days_left` is below this threshold. A reported state other than `CertificateValid` also sets `attention`. |

**Prompt** “Check HTTP load balancer certificates in my-namespace with a 30-day warning threshold.”

```sh
f5xc-mcp call cert_expiry namespace=my-namespace warn_days=30
```

```json
{"load_balancers":[{"namespace":"my-namespace","lb":"my-lb","domains":["example.com"],"state":"CertificateValid","days_left":12,"attention":true}],"skipped_namespaces":{}}
```

## `raw_get`

Makes a read-only GET request to a path under `/api` and returns the response payload.

**Use it when** you know the API path and need fields beyond those returned by the dedicated tools.

| Name | Default | Meaning |
| --- | --- | --- |
| `path` | Required | API-relative path. A leading slash and an `api/` prefix are optional. |
| `params` | `None` | URL query parameters as an object. Pass a quoted JSON object in the CLI. |

**Prompt** “Read the raw API response for my-rate-limiter in my-namespace.”

```sh
f5xc-mcp call raw_get path=config/namespaces/my-namespace/rate_limiters/my-rate-limiter
```

```json
{"metadata":{"name":"my-rate-limiter","namespace":"my-namespace"}}
```

## `report_issue`

Drafts a copyable bug report with runtime details and up to five recent tool errors from the current process.

**Use it when** a tool appears to fail or return incorrect results. The draft includes the configured API host, authentication method, and default namespace.

| Name | Default | Meaning |
| --- | --- | --- |
| `what_happened` | Required | Observed error or incorrect behavior. |
| `expected` | `None` | Expected behavior, included when provided. |

**Prompt** “Draft a bug report. Alerts returned a parsing error. I expected an alert list.”

```sh
f5xc-mcp call report_issue 'what_happened=Alerts returned a parsing error.' 'expected=An alert list.'
```

```text
Subject: f5xc-mcp issue

What happened: Alerts returned a parsing error.
Expected: An alert list.
```

## MCP prompts

In clients that support MCP prompts, the optional `namespace` argument defaults to an empty string.

- `investigate_spike(lb, namespace)` guides a traffic spike or error surge investigation, including a comparison with yesterday.
- `review_protection(lb, namespace)` guides a review of LB protection, security events, alerts, and certificate expiry.
- `who_changed(object_name, namespace)` looks back seven days for changes and asks for the object's current configuration.
