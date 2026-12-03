# Access-log and security-event queries

## Label selectors

Use `{label="value",other=~"regex"}`. `=` matches an exact value, `=~` matches a regular expression, and comma-separated clauses must all match. `{}` applies no label filters. In a shell, single-quote the whole selector argument to preserve its double quotes and regex characters.

An HTTP load balancer uses `{vh_name="ves-io-http-loadbalancer-<lb-name>"}`. `traffic_overview` and `compare_windows` build this selector from `lb=`. A nonempty `query=` overrides `lb=`, so include `vh_name` in the selector when combining an LB with other filters.

Pass `namespace=my-namespace` or set `F5XC_NAMESPACE` to the namespace you want to query. See the [tool reference](tools.md) for per-tool parameters and defaults.

## Time windows

- `minutes=60` looks back one hour from the current UTC time. `access_log_aggregate`, `access_log_search`, and `traffic_overview` default to 15 minutes. `security_events` defaults to 60.
- Those four tools also accept `start_time` and `end_time` in `YYYY-MM-DDTHH:MM:SSZ` UTC format. With only `end_time`, the tool counts back `minutes` from that end. With `start_time`, the start is fixed and `minutes` is ignored. An omitted end uses the current UTC time.
- `compare_windows` uses two relative windows of the same length. The current window ends now. The baseline ends `baseline_minutes_ago` before now, which defaults to `1440` for the same time yesterday.

## Aggregation fields

Pass uppercase field names to `field` or `aggregate_field`. Selector labels use their own names, such as `src_ip` and `rsp_code`.

| Query | Fields |
| --- | --- |
| Verified access-log fields | `AUTHORITY`, `RSP_CODE`, `RSP_CODE_CLASS`, `RSP_CODE_DETAILS`, `SRC_IP`, `REQ_PATH`, `API_ENDPOINT`, `METHOD`, `COUNTRY`, `ASN`, `VH_NAME`, `DST_SITE` |
| Verified invalid access-log fields | `AS_ORG`, `USER_AGENT` return `unknown value for enum`. |
| Security-event fields | `SEC_EVENT_NAME`, `SEC_EVENT_TYPE`, `ACTION`, `ATTACK_TYPE`, `VIOLATION`, `SIGNATURE_ID`, `BOT_CLASSIFICATION`, `BOT_NAME`, `THREAT_CAMPAIGN`, `SRC_IP`, `COUNTRY`, `VH_NAME`, `AUTHORITY` |
| Invalid security-event fields | `SIG_ID`, `VIOLATIONS`, `WAF_ACTION`, `APP_FIREWALL_NAME`, `REQ_PATH` |
| Extra access-log fields | `DST` (origin), `DST_INSTANCE`, `SRC_SITE` (F5 PoP). Invalid: `DST_IP`, `UPSTREAM_CLUSTER` |
| Time series | `traffic_timeline` uses `date_aggregation` with steps `1m`–`1h` and one split field (nested field aggregations are not supported by the API). |

## Limits and audit behavior

- JSON tool output is capped at about 150 KB by default (150,000 characters before the truncation notice; set `F5XC_MAX_CHARS` to change it). Narrow the time window or selector, or lower `limit` or `topk` to fit.
- Raw access logs and security events are capped at 200 entries per call. Aggregations return top-k buckets. `total_hits` is the overall matching count reported by the API, and bucket counts cover the returned keys. In comparisons, a key missing from either window's top-k is treated as zero there, which can skew its delta or ratio.
- The audit endpoint ignores label filters except the `req_path` regex. `audit_logs` builds that regex from `object_filter`. It fetches up to 500 records and filters locally by `changes_only` and `user` before returning up to 200 entries. `scanned` is the API's total-hit count and `matched` counts the fetched rows that passed local filters before applying the output limit.

## Cookbook

### 429s by source IP for an LB

“Which source IPs got the most 429s from my-lb in my-namespace over the last hour?”

```sh
f5xc-mcp call access_log_aggregate namespace=my-namespace field=SRC_IP minutes=60 \
  'query={vh_name="ves-io-http-loadbalancer-my-lb",rsp_code="429"}'
```

### Top paths for one IP

“Which paths did 203.0.113.10 hit most in my-namespace over the last hour?”

```sh
f5xc-mcp call access_log_aggregate namespace=my-namespace field=REQ_PATH minutes=60 \
  'query={src_ip="203.0.113.10"}'
```

### 5xx by response-code detail

“Break down 5xx responses from my-lb in my-namespace by response-code detail over the last 15 minutes.”

```sh
f5xc-mcp call access_log_aggregate namespace=my-namespace field=RSP_CODE_DETAILS minutes=15 \
  'query={vh_name="ves-io-http-loadbalancer-my-lb",rsp_code=~"5[0-9][0-9]"}'
```

### Traffic by country

“Which countries sent the most traffic to my-lb in my-namespace over the last hour?”

```sh
f5xc-mcp call access_log_aggregate namespace=my-namespace field=COUNTRY minutes=60 \
  'query={vh_name="ves-io-http-loadbalancer-my-lb"}'
```

### What changed since the same time yesterday?

“Which request paths grew the most on my-lb in my-namespace over the last 15 minutes compared with the same period yesterday?”

```sh
f5xc-mcp call compare_windows namespace=my-namespace lb=my-lb field=REQ_PATH minutes=15 baseline_minutes_ago=1440
```

### WAF hits by event name

“Count WAF hits on my-lb in my-namespace by event name over the last hour.”

```sh
f5xc-mcp call security_events namespace=my-namespace aggregate_field=SEC_EVENT_NAME minutes=60 \
  'query={vh_name="ves-io-http-loadbalancer-my-lb",sec_event_type="waf_sec_event"}'
```

### Who edited a rate limiter last week?

“Who changed my-rate-limiter in my-namespace in the past seven days?”

```sh
f5xc-mcp call audit_logs namespace=my-namespace object_filter=/rate_limiters/my-rate-limiter minutes=10080
```

### Raw logs for a fixed UTC window

“Show up to 20 requests to example.com under /api/ in my-namespace between 12:00 and 12:15 UTC on January 2, 2026.”

```sh
f5xc-mcp call access_log_search namespace=my-namespace limit=20 \
  start_time=2026-01-02T12:00:00Z end_time=2026-01-02T12:15:00Z \
  'query={authority="example.com",req_path=~"/api/.*"}'
```

### Raw security events for one IP

“Show up to 20 security events involving 203.0.113.10 in my-namespace over the last hour.”

```sh
f5xc-mcp call security_events namespace=my-namespace minutes=60 limit=20 'query={src_ip="203.0.113.10"}'
```

### Traffic overview for one LB

“Show the last 15 minutes of traffic on my-lb in my-namespace, with five leading buckets per field.”

```sh
f5xc-mcp call traffic_overview namespace=my-namespace lb=my-lb minutes=15 topk=5
```

### Most requested API endpoints

“Show the ten busiest API endpoints on my-lb in my-namespace over the last hour.”

```sh
f5xc-mcp call access_log_aggregate namespace=my-namespace field=API_ENDPOINT minutes=60 topk=10 \
  'query={vh_name="ves-io-http-loadbalancer-my-lb"}'
```
