from __future__ import annotations

from abc import ABC, abstractmethod
from copy import deepcopy
from typing import Any, Dict, List, Literal, Optional

Source = Literal["artbench", "wikidata", "join"]


_CANONICAL_TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {
        "name": "search-by-title",
        "description": "Search for artworks by title. Pagination supported with page. Optional source selects artbench/wikidata/join.",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "The title of the artwork to search for.",
                },
                "limit": {
                    "type": "number",
                    "description": "Results per page.",
                    "default": 10,
                },
                "page": {
                    "type": "number",
                    "description": "Page number.",
                    "default": 1,
                },
                "source": {
                    "type": "string",
                    "enum": ["artbench", "wikidata", "join"],
                    "description": "Which backend to query. join = wikidata + image_url when an artbench mapping exists.",
                    "default": "join",
                },
            },
            "required": ["title"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get-artwork-by-id",
        "description": "Get detailed info about a specific artwork by ID. Optional source selects artbench/wikidata/join.",
        "parameters": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "description": "Artwork identifier (artwork_key for artbench, QID for wikidata/join).",
                },
                "includeImage": {
                    "type": "boolean",
                    "description": "Whether to include base64 image if available.",
                    "default": True,
                },
                "source": {
                    "type": "string",
                    "enum": ["artbench", "wikidata", "join"],
                    "description": "Which backend to query.",
                    "default": "join",
                },
            },
            "required": ["id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "full-text-search",
        "description": "Search artworks whose metadata contains mention of the query term. Pagination supported with page. Optional source selects artbench/wikidata/join.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The term to search for.",
                },
                "limit": {
                    "type": "number",
                    "description": "Results per page.",
                    "default": 10,
                },
                "page": {
                    "type": "number",
                    "description": "Page number.",
                    "default": 1,
                },
                "source": {
                    "type": "string",
                    "enum": ["artbench", "wikidata", "join"],
                    "description": "Which backend to query.",
                    "default": "join",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search-for-artist",
        "description": "Search for artists by name. Optional source selects wikidata/artbench/join.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "The name of the artist to search for.",
                },
                "limit": {
                    "type": "number",
                    "description": "Results per page.",
                    "default": 10,
                },
                "page": {
                    "type": "number",
                    "description": "Page number.",
                    "default": 1,
                },
                "source": {
                    "type": "string",
                    "enum": ["artbench", "wikidata", "join"],
                    "description": "Which backend to query.",
                    "default": "wikidata",
                },
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get-artwork-by-artist",
        "description": "List artworks by artist id. Pagination supported with page. Optional source selects artbench/wikidata/join.",
        "parameters": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "description": "Artist identifier (artist_string for artbench, QID for wikidata/join).",
                },
                "limit": {
                    "type": "number",
                    "description": "Results per page.",
                    "default": 10,
                },
                "page": {
                    "type": "number",
                    "description": "Page number.",
                    "default": 1,
                },
                "source": {
                    "type": "string",
                    "enum": ["artbench", "wikidata", "join"],
                    "description": "Which backend to query.",
                    "default": "join",
                },
            },
            "required": ["id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search-by-medium",
        "description": "Search artworks by medium/material (wikidata/join only). Pagination supported with page.",
        "parameters": {
            "type": "object",
            "properties": {
                "medium": {
                    "type": "string",
                    "description": "Medium/material label to search for.",
                },
                "limit": {
                    "type": "number",
                    "description": "Results per page.",
                    "default": 10,
                },
                "page": {
                    "type": "number",
                    "description": "Page number.",
                    "default": 1,
                },
                "source": {
                    "type": "string",
                    "enum": ["wikidata", "join"],
                    "description": "Which backend to query.",
                    "default": "join",
                },
            },
            "required": ["medium"],
            "additionalProperties": False,
        },
    },
]


class MuseumBackend(ABC):
    """Canonical museum interface reused by chat and MCP adapters."""

    @classmethod
    def canonical_tool_schemas(cls) -> List[Dict[str, Any]]:
        return deepcopy(_CANONICAL_TOOL_SCHEMAS)

    @classmethod
    def canonical_tool_names(cls) -> List[str]:
        return [schema["name"] for schema in cls.canonical_tool_schemas()]

    @classmethod
    def canonical_sources(cls) -> List[str]:
        return ["artbench", "wikidata", "join"]

    def tool_schemas(self) -> List[Dict[str, Any]]:
        return self.canonical_tool_schemas()

    def tool_names(self) -> List[str]:
        return [
            str(schema.get("name"))
            for schema in self.tool_schemas()
            if isinstance(schema.get("name"), str)
        ]

    def sources(self) -> List[str]:
        return self.canonical_sources()

    def execute(self, tool_name: str, args: Dict[str, Any] | None = None) -> Dict[str, Any]:
        name = (tool_name or "").replace("_", "-")
        payload = args if isinstance(args, dict) else {}
        dispatch = {
            "search-by-title": self.search_by_title,
            "get-artwork-by-id": self.get_artwork_by_id,
            "full-text-search": self.full_text_search,
            "search-for-artist": self.search_for_artist,
            "get-artwork-by-artist": self.get_artwork_by_artist,
            "search-by-medium": self.search_by_medium,
        }
        fn = dispatch.get(name)
        if fn is None:
            return self._mcp_error(f"Unknown tool: {tool_name}")
        try:
            return fn(**payload)
        except Exception as exc:
            return self._mcp_error(f"Tool execution error in {name}: {exc}")

    @staticmethod
    def _mcp_error(message: str) -> Dict[str, Any]:
        return {"isError": True, "content": [{"type": "text", "text": message}]}

    @abstractmethod
    def search_by_title(
        self,
        *,
        title: str,
        limit: int = 10,
        page: int = 1,
        source: Source = "join",
    ) -> Dict[str, Any]: ...

    @abstractmethod
    def get_artwork_by_id(
        self,
        *,
        id: str,
        includeImage: bool = True,
        source: Source = "join",
    ) -> Dict[str, Any]: ...

    @abstractmethod
    def full_text_search(
        self,
        *,
        query: str,
        limit: int = 10,
        page: int = 1,
        source: Source = "join",
    ) -> Dict[str, Any]: ...

    @abstractmethod
    def search_for_artist(
        self,
        *,
        name: str,
        limit: int = 10,
        page: int = 1,
        source: Source = "wikidata",
    ) -> Dict[str, Any]: ...

    @abstractmethod
    def get_artwork_by_artist(
        self,
        *,
        id: str,
        limit: int = 10,
        page: int = 1,
        source: Source = "join",
    ) -> Dict[str, Any]: ...

    @abstractmethod
    def search_by_medium(
        self,
        *,
        medium: str,
        limit: int = 10,
        page: int = 1,
        source: Literal["wikidata", "join"] = "join",
    ) -> Dict[str, Any]: ...
