# Install guide for AI agents

You are an AI coding agent (Claude Code, Cursor, Codex, Hermes, Claude Desktop, Cline, ...). Your user pasted this repo and wants the `f5xc` MCP server installed. Follow these steps; do the work yourself and only ask the user for the values in step 2.

## 1. Check prerequisites

- Run `uvx --version`. If missing, install uv: `brew install uv` (macOS) or `curl -LsSf https://astral.sh/uv/install.sh | sh` (Linux/macOS) or `powershell -c "irm https://astral.sh/uv/install.ps1 | iex"` (Windows). Ask before installing.

## 2. Ask the user for (in one message)

1. **F5 XC console URL**: `https://<tenant>.console.ves.volterra.io`.
2. **Their own API token**: created in the F5 XC console → Account → Personal Management → Credentials → Add Credentials → type *API Token*. If they don't have one, give them those steps and wait.
   (Alternative: a `.p12` API certificate path + password; then use `F5XC_P12_PATH` and `F5XC_P12_PASSWORD` instead of `F5XC_API_TOKEN`.)
3. **Default namespace** (optional), e.g. the one they use most.

Never print the token back, never write it into this repo or any git-tracked file, and never commit it.

## 2b. Run the doctor BEFORE registering

```
F5XC_API_URL=<url> F5XC_API_TOKEN=<token> UV_SYSTEM_CERTS=1 UV_NATIVE_TLS=1 uvx --refresh --from https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip f5xc-mcp doctor
```

(On Windows PowerShell set the variables with `$env:NAME="value"` first.) Pass the token via the environment only; don't echo it.

- `All good.` → continue to step 3.
- uvx itself fails to download with a certificate error → the network does TLS inspection and the company CA isn't in the OS store: ask the user for their company root CA (`.pem`), and only for this download run add `SSL_CERT_FILE=<a file containing BOTH the company CA and the public CAs>` (build it by concatenating the output of `python3 -m certifi` path's file with the company `.pem`). Never set a company-CA-only file globally.
- `[FAIL] TLS verification` and the issuer line names the company/proxy rather than a public CA → get the company root CA `.pem` from the user/IT, set `F5XC_CA_BUNDLE=<path>` (it is ADDED to public CAs), re-run doctor, and include `F5XC_CA_BUNDLE` in the env in step 3.
- `401` → token wrong/expired: have the user create a new one. `403` → their F5 user lacks access.
- Anything else → show the doctor output and suggest sending it to the maintainer.

Do NOT "fix" TLS by setting `SSL_CERT_FILE`/`REQUESTS_CA_BUNDLE` globally to a company-CA-only file and do NOT disable verification. Those break other tools or remove security.

## 3. Register the server with the client you are running in

The launch command is always:

```
uvx --refresh --from https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip f5xc-mcp
```

(`--refresh` = auto-update to the latest version on every start.) Env vars: `F5XC_API_URL`, `F5XC_API_TOKEN`, optional `F5XC_NAMESPACE`, optional `F5XC_CA_BUNDLE` (see step 2b). Always include `UV_SYSTEM_CERTS=1` and `UV_NATIVE_TLS=1` so uv trusts the OS certificate store (needed on corporate networks; harmless elsewhere).

**Claude Code**
```
claude mcp add f5xc --scope user -e F5XC_API_URL=<url> -e F5XC_API_TOKEN=<token> -e F5XC_NAMESPACE=<ns> -e UV_SYSTEM_CERTS=1 -e UV_NATIVE_TLS=1 -- uvx --refresh --from https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip f5xc-mcp
```

**Codex** — append to `~/.codex/config.toml`:
```toml
[mcp_servers.f5xc]
command = "uvx"
args = ["--refresh", "--from", "https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip", "f5xc-mcp"]
env = { F5XC_API_URL = "<url>", F5XC_API_TOKEN = "<token>", F5XC_NAMESPACE = "<ns>", UV_SYSTEM_CERTS = "1", UV_NATIVE_TLS = "1" }
```

**Cursor** (`~/.cursor/mcp.json`), **Claude Desktop** (`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS, `%APPDATA%\Claude\claude_desktop_config.json` on Windows), **Cline** and other JSON-config clients — merge into `mcpServers` (keep existing entries):
```json
{
  "mcpServers": {
    "f5xc": {
      "command": "uvx",
      "args": ["--refresh", "--from", "https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip", "f5xc-mcp"],
      "env": {
        "F5XC_API_URL": "<url>",
        "F5XC_API_TOKEN": "<token>",
        "F5XC_NAMESPACE": "<ns>",
        "UV_SYSTEM_CERTS": "1",
        "UV_NATIVE_TLS": "1"
      }
    }
  }
}
```

**Hermes** — add to `~/.hermes/config.yaml`:
```yaml
mcp_servers:
  f5xc:
    command: uvx
    args: ["--refresh", "--from", "https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip", "f5xc-mcp"]
    env:
      F5XC_API_URL: "<url>"
      F5XC_API_TOKEN: "<token>"
      F5XC_NAMESPACE: "<ns>"
      UV_SYSTEM_CERTS: "1"
      UV_NATIVE_TLS: "1"
```

Any other client: use its own MCP config format with the same command, args and env. If your client's format differs from the above, follow your client's documentation.

## 4. Verify

1. Tell the user to restart/reload the client (or run `/mcp` in Claude Code), then call the `list_namespaces` tool.
   - Namespaces listed → done. Suggest trying: "top source IPs on <load balancer> in the last 30 minutes".
   - `HTTP 401` → token wrong/expired. `HTTP 403` → their F5 user lacks access to that namespace.
   - Anything else → call `report_issue` and show the user the block to send to the maintainer.
