from __future__ import annotations

from fastapi import APIRouter, Query

from ..configs.resolver import build_museum_from_config, resolve_runtime_config
from ..mcp_v2.mcp_server_factory import build_mcp_server

router = APIRouter()


@router.post("/mcp-call/{tool_name}")
async def mcp_call(tool_name: str, body: dict, museum_id: str | None = Query(default=None)):
    runtime = resolve_runtime_config(agent_id=None, chat_engine_id=None, museum_id=museum_id)
    museum = build_museum_from_config(runtime.museum)
    mcp_server = build_mcp_server(museum)
    normalized = tool_name.replace("-", "_")
    return await mcp_server.call_tool(normalized, body)


@router.get("/mcp-tools")
def mcp_tools(museum_id: str | None = Query(default=None)):
    runtime = resolve_runtime_config(agent_id=None, chat_engine_id=None, museum_id=museum_id)
    museum = build_museum_from_config(runtime.museum)
    sources = runtime.museum.allowed_sources
    museum_sources = getattr(museum, "sources", None)
    if callable(museum_sources):
        try:
            resolved = museum_sources()
            if isinstance(resolved, list):
                sources = resolved
        except Exception:
            pass
    return {
        "tools": museum.tool_names(),
        "sources": sources,
        "museum_id": runtime.museum.id,
    }
