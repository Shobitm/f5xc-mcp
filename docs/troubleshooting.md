# Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `uvx` download fails with a certificate error | uv cannot verify the network’s TLS certificate chain | Enable both uv TLS variables and check the OS trust store. |
| F5 API call returns `CERTIFICATE_VERIFY_FAILED` | F5 API TLS trust is missing a root CA | Run `doctor` and check the issuer. Use the OS trust store or add the CA with `F5XC_CA_BUNDLE`. |
| `HTTP 401` | Bad or expired token | Replace the token in your client environment. |
| `HTTP 403` | Missing role in the namespace | Check the namespace and request the least-privilege role needed to read it. |
| Empty results | Wrong namespace, time window, or selector | Check the scope and simplify the selector. |
| `uvx` command missing | uv is missing or outside the client’s `PATH` | Install uv or configure the full path to `uvx`. |
| `f5xc` is missing from the client | Config was not loaded or the process failed at startup | Restart the client and run its launch command by hand. |
| Output ends with `...[truncated ...]` | Output exceeded the size cap | Narrow the window or selector and lower `topk` or `limit`. |

## Corporate TLS inspection

- **uv downloads:** Set `UV_SYSTEM_CERTS=1` and `UV_NATIVE_TLS=1` so current and older uv releases can use the OS certificate store. Ask your administrator to install the inspection CA in that store if it is missing. [uv TLS certificates](https://docs.astral.sh/uv/concepts/authentication/certificates/)
- **F5 API requests:** The server defaults to the OS store via `truststore` when available. `F5XC_TLS_TRUST=certifi` uses bundled public roots. When `F5XC_CA_BUNDLE` is set, the server adds that PEM CA to the bundled public roots. This setting applies to the server’s F5 API connections.
- **CA overrides:** Never set `SSL_CERT_FILE` or `REQUESTS_CA_BUNDLE` to a company-CA-only file. These variables replace trusted roots for tools that honor them, removing public CAs. Keep certificate verification enabled.

## HTTP 401

Check the tenant URL and replace an invalid or expired token with a new personal token for that tenant. For `.p12` authentication, check the certificate, path, and password, and clear any stale `F5XC_API_TOKEN` because it takes precedence. Reload the client and run `doctor` again.

## HTTP 403

Check the namespace and the role assigned to your account. `list_namespaces` shows visibility, and the requested tool still needs permission to read its endpoint. A `cert_expiry namespace=all` sweep skips namespaces whose LB listing returns `403`, records them under `skipped_namespaces`, and continues with the rest.

## Empty results

Confirm the namespace in the call or in `F5XC_NAMESPACE`, then check the time window. Try the correct UTC bounds or a slightly wider window. Check exact selector labels and the load balancer’s `vh_name`. Start with the LB filter alone and add clauses one at a time. [Query examples](queries.md)

## `uvx` not found

Install uv and run `uvx --version`. If it works in your shell and the client still cannot find it, set the client’s `command` to the absolute path of `uvx` or `uvx.exe`. Reload the client. [Client setup](clients.md)

## Server missing from the client

Check the config location and syntax, then restart or reload the client. Run the same launch command by hand with the same environment and inspect startup errors. A healthy stdio process may sit silently waiting for a client. Stop it with `Ctrl+C` and run `doctor` separately to test the API connection.

## Truncated output

Keep the namespace and selector specific, shorten the time window, and reduce `topk` for aggregations or `limit` for individual records. Prefer compact JSON and use summaries such as `traffic_overview` before requesting raw entries. The truncation marker can make the output invalid JSON.

## Run `doctor`

Load the same environment variables used by the client, then run `f5xc-mcp doctor` or use the same `uvx` launch command with `doctor` appended.

1. Check the reported API host, auth method, and configured namespace or CA overrides.
2. Resolve any `[FAIL] DNS` first. The issuer line shows the certificate presented on the diagnostic connection. Check `[FAIL] TLS verification` for trust failures.
3. Check `[FAIL] auth/API` for API errors. `auth: can see … namespaces` and `All good.` confirm the namespace-listing check succeeded. Check the specific namespace separately if a tool still returns `403`.

## Report a bug

Ask your assistant to “report the F5 tool issue” so it calls `report_issue` and shows the returned block verbatim. Paste the block to the maintainer or open a [GitHub issue](https://github.com/Shobitm/f5xc-mcp/issues). Include what happened and what you expected. Review diagnostic details before sharing them publicly. For standalone CLI use, run `f5xc-mcp call report_issue 'what_happened=Describe the failure' 'expected=Describe the expected result'`. Each CLI run starts a new process, so describe the prior error in your own words.
