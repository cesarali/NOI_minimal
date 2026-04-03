from __future__ import annotations

from typing import Any, Protocol


class LLMAgent(Protocol):
    """Provider adapter contract consumed by chat_v2 engine."""

    def system_messages(self, museum_id: str) -> list[dict[str, Any]]:
        """Return default system messages for the selected museum/backend."""

    def provider_tools(self, canonical_schemas: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Convert canonical tool schemas to provider-specific tool definitions."""

    def create_response(
        self,
        *,
        input_items: list[Any],
        tools: list[dict[str, Any]],
        model: str,
        temperature: float,
    ) -> Any:
        """Execute one provider call in the tool loop."""
