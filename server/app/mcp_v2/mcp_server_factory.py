from __future__ import annotations

from typing import Any, Callable, Protocol

from mcp.server.fastmcp import FastMCP


class MCPToolBackend(Protocol):
    def tool_schemas(self) -> list[dict[str, Any]]: ...

    def execute(self, tool_name: str, args: dict[str, Any] | None = None) -> dict[str, Any]: ...


def _python_tool_name(canonical_name: str) -> str:
    return canonical_name.replace("-", "_")


def _build_tool_handler(museum: MCPToolBackend, canonical_name: str) -> Callable[..., dict[str, Any]]:
    def _handler(**kwargs: Any) -> dict[str, Any]:
        return museum.execute(canonical_name, kwargs)

    _handler.__name__ = _python_tool_name(canonical_name)
    _handler.__doc__ = f"Auto-generated MCP wrapper for {canonical_name}."
    return _handler


def build_mcp_server(museum: MCPToolBackend) -> FastMCP:
    """Build a FastMCP server instance from canonical museum tool schemas."""
    mcp = FastMCP("NOI Museum MCP v2")

    for schema in museum.tool_schemas():
        name = schema.get("name")
        if not isinstance(name, str) or not name:
            continue
        mcp.tool()(_build_tool_handler(museum, name))

    return mcp
