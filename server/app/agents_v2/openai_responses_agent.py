from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
from pathlib import Path
import os
from typing import Any

from openai import OpenAI

from .base import LLMAgent


def _load_api_key() -> str | None:
    key = os.getenv("OPENAI_API_KEY") or os.getenv("OPEN_AI_KEY")
    if key:
        return key.strip()

    here = Path(__file__).resolve()
    server_dir = here.parents[3]  # .../server
    repo_root = here.parents[4] if len(here.parents) > 4 else server_dir.parent
    candidates = [
        Path.cwd() / "OPEN_AI_KEY.txt",
        server_dir / "OPEN_AI_KEY.txt",
        repo_root / "OPEN_AI_KEY.txt",
    ]

    for path in candidates:
        try:
            if path.is_file():
                return path.read_text().strip()
        except OSError:
            continue
    return None


@lru_cache(maxsize=1)
def _get_openai_client() -> OpenAI | None:
    api_key = _load_api_key()
    if not api_key:
        return None
    return OpenAI(api_key=api_key)


class OpenAIResponsesAgent(LLMAgent):
    """OpenAI Responses API adapter for v2 chat tool-loop."""

    def __init__(
        self,
        client: OpenAI | None = None,
        *,
        system_prompt_base: str | None = None,
        strict_tools: bool | None = None,
    ) -> None:
        self._client = client
        self._system_prompt_base = system_prompt_base
        self._strict_tools = strict_tools

    def system_messages(self, museum_id: str) -> list[dict[str, Any]]:
        prompt = self._system_prompt_base or (
            "You are a helpful NOI copilot. Use tools to look up concrete "
            "artworks/artists when needed. When you call a tool that returns "
            "a list, quote it verbatim and then add a short explanation."
        )
        return [
            {
                "role": "system",
                "content": f"{prompt} Current museum backend: {museum_id}.",
            }
        ]

    def provider_tools(self, canonical_schemas: list[dict[str, Any]]) -> list[dict[str, Any]]:
        strict_tools = (
            self._strict_tools
            if self._strict_tools is not None
            else (os.getenv("OPENAI_MCP_STRICT_TOOLS", "") == "1")
        )
        tools: list[dict[str, Any]] = []
        for schema in canonical_schemas:
            name = schema.get("name")
            if not isinstance(name, str) or not name:
                continue

            params = deepcopy(schema.get("parameters") or {})
            if isinstance(params, dict) and params.get("type") == "object":
                params.setdefault("additionalProperties", False)

            tools.append(
                {
                    "type": "function",
                    "name": name,
                    "description": schema.get("description", ""),
                    "parameters": params,
                    # OpenAI strict mode currently requires all properties to be present in `required`.
                    # Keep strict disabled by default so optional args stay optional in canonical schemas.
                    "strict": strict_tools,
                }
            )
        return tools

    def create_response(
        self,
        *,
        input_items: list[Any],
        tools: list[dict[str, Any]],
        model: str,
        temperature: float,
    ) -> Any:
        client = self._client or _get_openai_client()
        if client is None:
            raise RuntimeError("OpenAI API key not configured")

        return client.responses.create(
            model=model,
            tools=tools,
            input=input_items,
            temperature=temperature,
        )
