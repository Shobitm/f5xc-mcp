# Client setup

The fastest setup is to paste `https://github.com/Shobitm/f5xc-mcp` into your agent and ask it to install the MCP server. Agents in this repo follow the [install guide](../llms-install.md).

For manual setup, install [uv](https://docs.astral.sh/uv/) and check `uvx --version`. Merge the `f5xc` entry into your existing configuration. Keep real credentials in private user settings or inject them from your environment, especially if the config file is tracked by Git. Restart or reload the client after setup and call `list_namespaces` to verify the connection.

## Environment variables

| Variable | Value |
| --- | --- |
| `F5XC_API_URL` | Required tenant console URL, such as `https://<tenant>.console.ves.volterra.io`. |
| `F5XC_API_TOKEN` | Personal API token. Takes precedence over `.p12` authentication. |
| `F5XC_P12_PATH`, `F5XC_P12_PASSWORD` | For certificate authentication, replace the token entry with these two entries. |
| `F5XC_NAMESPACE` | Optional default, such as `my-namespace`. |
| `F5XC_CA_BUNDLE` | Optional path to an additional CA in PEM format. |
| `F5XC_TLS_TRUST` | `system` (default) or `certifi` for bundled public roots. See [TLS troubleshooting](troubleshooting.md#corporate-tls-inspection). |
| `F5XC_PRETTY` | Set to `1` to indent JSON. Leave unset for compact output. |
| `F5XC_MCP_SUPPORT_CONTACT` | Optional name or destination for `report_issue` drafts. |
| `UV_SYSTEM_CERTS`, `UV_NATIVE_TLS` | Set both to `1` so current and older uv releases use OS certificates for downloads. |

## Claude Code

Supply `F5XC_API_TOKEN` in the environment that launches Claude Code. The single quotes preserve the reference for Claude Code to expand. [Claude Code MCP configuration](https://code.claude.com/docs/en/mcp)

```sh
claude mcp add f5xc --scope user \
  -e 'F5XC_API_URL=https://<tenant>.console.ves.volterra.io' \
  -e 'F5XC_API_TOKEN=${F5XC_API_TOKEN}' \
  -e F5XC_NAMESPACE=my-namespace \
  -e UV_SYSTEM_CERTS=1 -e UV_NATIVE_TLS=1 \
  -- uvx --refresh --from https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip f5xc-mcp
```

## Codex CLI

Add to `~/.codex/config.toml`. [Codex MCP configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

```toml
[mcp_servers.f5xc]
command = "uvx"
args = ["--refresh", "--from", "https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip", "f5xc-mcp"]

[mcp_servers.f5xc.env]
F5XC_API_URL = "https://<tenant>.console.ves.volterra.io"
F5XC_API_TOKEN = "<your-token>"
F5XC_NAMESPACE = "my-namespace"
UV_SYSTEM_CERTS = "1"
UV_NATIVE_TLS = "1"
```

## Cursor, Claude Desktop, Windsurf, Cline, and Gemini CLI

These clients share the `mcpServers` JSON format. Use the same snippet in the location for your client.

| Client | Configuration |
| --- | --- |
| Cursor | `~/.cursor/mcp.json`. [Cursor MCP configuration](https://cursor.com/docs/mcp) |
| Claude Desktop | macOS `~/Library/Application Support/Claude/claude_desktop_config.json`, Windows `%APPDATA%\Claude\claude_desktop_config.json`. [Claude Desktop local servers](https://modelcontextprotocol.io/docs/develop/connect-local-servers) |
| Windsurf | `~/.codeium/windsurf/mcp_config.json`. |
| Cline | Open the MCP settings JSON from the extension’s MCP Servers panel, or use `~/.cline/data/settings/cline_mcp_settings.json` for the CLI. [Cline MCP configuration](https://docs.cline.bot/mcp/mcp-overview) |
| Gemini CLI | `~/.gemini/settings.json`. [Gemini CLI MCP configuration](https://geminicli.com/docs/tools/mcp-server/) |

```json
{
  "mcpServers": {
    "f5xc": {
      "command": "uvx",
      "args": ["--refresh", "--from", "https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip", "f5xc-mcp"],
      "env": {
        "F5XC_API_URL": "https://<tenant>.console.ves.volterra.io",
        "F5XC_API_TOKEN": "<your-token>",
        "F5XC_NAMESPACE": "my-namespace",
        "UV_SYSTEM_CERTS": "1",
        "UV_NATIVE_TLS": "1"
      }
    }
  }
}
```

## VS Code / GitHub Copilot

For editor-managed MCP configuration, add to `.vscode/mcp.json`. Supply `F5XC_API_TOKEN` in the environment that launches VS Code. If your Copilot harness uses native configuration, use the same entry under `mcpServers` in `~/.copilot/mcp-config.json` and use `${F5XC_API_TOKEN}` for the token reference. [VS Code MCP configuration reference](https://code.visualstudio.com/docs/agents/reference/mcp-configuration)

```json
{
  "servers": {
    "f5xc": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--refresh", "--from", "https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip", "f5xc-mcp"],
      "env": {
        "F5XC_API_URL": "https://<tenant>.console.ves.volterra.io",
        "F5XC_API_TOKEN": "${env:F5XC_API_TOKEN}",
        "F5XC_NAMESPACE": "my-namespace",
        "UV_SYSTEM_CERTS": "1",
        "UV_NATIVE_TLS": "1"
      }
    }
  }
}
```

## Hermes

Add to `~/.hermes/config.yaml`. [Hermes MCP configuration](https://hermes-agent.nousresearch.com/docs/reference/mcp-config-reference)

```yaml
mcp_servers:
  f5xc:
    command: uvx
    args: ["--refresh", "--from", "https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip", "f5xc-mcp"]
    env:
      F5XC_API_URL: "https://<tenant>.console.ves.volterra.io"
      F5XC_API_TOKEN: "<your-token>"
      F5XC_NAMESPACE: "my-namespace"
      UV_SYSTEM_CERTS: "1"
      UV_NATIVE_TLS: "1"
```

## No MCP support / scripts / CI

Set the same environment variables in your shell or CI job and inject the credential from your secret store. Install once, then use `tools`, `call <tool> key=value`, or `doctor`.

```sh
export UV_SYSTEM_CERTS=1 UV_NATIVE_TLS=1
uv tool install --from https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip f5xc-mcp
f5xc-mcp tools
f5xc-mcp call traffic_overview lb=my-lb namespace=my-namespace minutes=15
f5xc-mcp doctor
```

For one-off runs, replace `f5xc-mcp` with `uvx --from https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip f5xc-mcp`.

In Windows PowerShell, use `$env:NAME = 'value'` before running the command. Supply the token or `.p12` credentials in the same process environment.

```powershell
$env:F5XC_API_URL = 'https://<tenant>.console.ves.volterra.io'
$env:F5XC_NAMESPACE = 'my-namespace'
$env:UV_SYSTEM_CERTS = '1'
$env:UV_NATIVE_TLS = '1'
uvx --refresh --from https://github.com/Shobitm/f5xc-mcp/archive/refs/heads/main.zip f5xc-mcp doctor
```

## Remote server (Streamable HTTP)

For clients that connect over the network instead of starting a local process — for example AWS DevOps Agent, or a shared team server behind a load balancer — run:

```bash
F5XC_API_URL=https://<tenant>.console.ves.volterra.io \
F5XC_API_TOKEN=<read-only token> \
F5XC_MCP_API_KEY=$(openssl rand -hex 32) \
F5XC_MCP_ALLOWED_HOSTS=mcp-f5xc.example.com \
F5XC_MCP_PORT=8087 \
uvx --from "git+https://github.com/Shobitm/f5xc-mcp" f5xc-mcp serve-http
```

- MCP endpoint: `http://<host>:<port>/mcp` (put TLS in front, e.g. an ALB or reverse proxy).
- `GET /healthz` returns `ok` without auth, for load-balancer health checks.
- Every other request must send the key in `x-api-key` (change with `F5XC_MCP_API_KEY_HEADER`). There is no unauthenticated HTTP mode: the server refuses to start without `F5XC_MCP_API_KEY`.
- `F5XC_MCP_ALLOWED_HOSTS` is the Host name(s) your proxy forwards; requests with any other Host are rejected (421). Leave it unset only for local testing.
- Use a dedicated read-only service credential, not a personal token: anyone with the API key acts with that token's roles.

Minimal Dockerfile:

```dockerfile
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "git+https://github.com/Shobitm/f5xc-mcp@v0.5.0"
USER nobody
EXPOSE 8087
ENV F5XC_MCP_PORT=8087
CMD ["f5xc-mcp", "serve-http"]
```

## Pin a version

The default launch command refreshes `main` at startup. To pin a release, replace the archive URL with `https://github.com/Shobitm/f5xc-mcp/archive/refs/tags/vX.Y.Z.zip` using an existing tag and remove `--refresh` from the command or args list.
