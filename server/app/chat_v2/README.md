# chat_v2

## Purpose
`chat_v2` orchestrates the provider tool loop and SSE streaming for tool-enabled chat.

## Ownership
- `ChatEngine`: owns model/tool loop and SSE output.
- `logging.py`: owns correlation-id-based tracing helpers used by the engine.

## Boundary
- Chat engine executes tools through `MuseumBackend`.
- Chat engine does not own MCP server construction.

## Smoke Test
```bash
curl -N "http://localhost:8000/api/chat/stream_mcp_v2?role=greeter"
curl -N --get "http://localhost:8000/api/chat/stream_mcp_v2" --data-urlencode "text=Find 3 Monet artworks with image URLs"
```

## Greeter Customization
- Greeter lines are loaded from selected config metadata in this order:
  1) `agent.metadata.greeter_lines` (or `agent.metadata.greeter_text`)
  2) `chat_engine.metadata.greeter_lines` (or `chat_engine.metadata.greeter_text`)
  3) built-in defaults
