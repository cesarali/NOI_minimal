# mcp_v2

## Purpose
`mcp_v2` defines museum-agnostic tool contracts and a concrete NOI museum backend.

## Ownership
- `MuseumBackend`: canonical tool names + schemas + execution dispatcher.
- `NOIMuseum`: concrete tool implementations backed by Mongo helpers.
- `build_mcp_server(...)`: adapter that exposes the same backend as a FastMCP server.

## IO Contract
- Tool outputs use MCP-style payloads (`{"content": [{"type": "text", "text": ...}]}`) with optional image parts when available.
- Canonical tool schemas are defined once and reused by both chat v2 and MCP v2.

## Smoke Test
```bash
curl "http://localhost:8000/api/mcp/v2/mcp-tools"
curl -X POST "http://localhost:8000/api/mcp/v2/mcp-call/search-by-title" \
  -H "Content-Type: application/json" \
  -d '{"title":"monet","source":"join","limit":3,"page":1}'
```
