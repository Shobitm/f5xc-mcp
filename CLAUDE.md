# Agent guide

- **Install.** When asked to install or set up this MCP server, follow [llms-install.md](llms-install.md).
- **Use the tools.** Follow [docs/playbooks.md](docs/playbooks.md). Start with `traffic_overview`, `lb_summary`, or `compare_windows` and use raw results only for targeted follow-up. Keep time windows small. All tools are read-only. If a failure looks like a bug, call `report_issue` and show its returned block verbatim.
- **Develop.** `src/f5xc_mcp/server.py` holds primitives for auth, TLS, the read-only guard, redaction, the CLI, and `doctor`. `src/f5xc_mcp/extra.py` holds higher-level tools and MCP prompts. Keep the project generic and read-only, use generic defaults, and keep the `mcp` SDK pinned below `2`.
