"""Phase 2 Connections: the MCP servers and skills a worker model reaches through the broker.

`config` reads `connections.toml`, `secrets` resolves `${secret:NAME}` references, `events`
defines the lifecycle and call events the broker records, and `registry` derives every
connection's state from those events (docs/phase2/design/connections.md, §3).
"""
