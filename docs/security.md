# Security and data handling

## Read-only API access

The server sends `GET` requests and limits `POST` requests to read-only queries under `data/namespaces/<namespace>/`. The `_query_post` helper checks each path against an anchored regex before sending the request. The allowlist contains `access_logs`, `app_security/events`, their `/aggregation` variants, and `audit_logs`. `raw_get` uses `GET`. The tools do not create, modify, or delete F5 XC objects.

## Credentials

- Keep credentials in your local client configuration or process environment. Use a personal token with an expiry and the least-privilege roles needed for the relevant namespaces.
- The server uses the configured token or `.p12` secret for F5 authentication. It does not log those credential values or read them into `report_issue`. The report includes the auth method, API hostname, default namespace, and recent error details. Keep credentials out of issue descriptions, tool arguments, and any diagnostic text you share.
- For `.p12` auth, the server decodes the key and certificate chain in memory, writes a short-lived PEM temp file with mode `0600`, loads it into the TLS context, and deletes the temp file immediately afterward, including on failure.

## Tool output and data flow

- JSON tool output recursively redacts values under secret-like keys such as `token`, `password`, `private_key`, `api_key`, and `blindfold`. Redaction matches key names. Free-text fields and diagnostic messages can still contain sensitive data.
- Serialized JSON output is capped at roughly 150 KB by default (150,000 characters before the truncation notice; configurable with `F5XC_MAX_CHARS`). Use narrow windows and aggregates to reduce the data returned.
- F5 API results flow through the local server to the MCP client and can be sent to whichever LLM the client uses. Configuration, traffic and security logs, IP addresses, and audit identities may remain visible after redaction. Follow your organization’s data policy when choosing a client, model, and queries.

## Remote (HTTP) mode

`f5xc-mcp serve-http` exposes the same read-only tools over Streamable HTTP. It always requires an API key header (`F5XC_MCP_API_KEY`), checks it in constant time, and can pin the accepted Host names (`F5XC_MCP_ALLOWED_HOSTS`). The F5 token stays server-side; clients only hold the API key. Bind the F5 token to read-only roles, because every holder of the API key acts with that token's permissions.
