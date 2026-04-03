# agents_v2

## Purpose
`agents_v2` contains provider adapters that translate canonical museum tool schemas into provider-specific tool payloads.

## Ownership
- `LLMAgent` interface defines adapter capabilities.
- `OpenAIResponsesAgent` implements OpenAI Responses calls.

## Boundary
- Agents format tool schemas and call the provider.
- Agents do not execute tools and do not own MCP server state.
