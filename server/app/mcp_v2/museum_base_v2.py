from __future__ import annotations

from abc import ABC, abstractmethod
from copy import deepcopy
from typing import Any, Dict, List


class MuseumBackendBeta(ABC):
    """
    Abstract backend for the NOI Questions Catalog.

    This class is intentionally tool-shaped: each method corresponds to one MCP tool
    (clustered to cover many catalog questions), and each method can implement fan-out,
    parsing, aggregation, caching, and evidence assembly behind the scenes.

    Contract:
      - `tool_schemas()`: Return canonical JSON Schema definitions consumable by the
        LLM provider adapter.
      - `execute(tool_name, args)`: Dispatch to the correct tool method and always
        return a JSON-serializable dictionary.
      - Tool outputs should include a `content` field compatible with the existing tool loop:
            {"content":[{"type":"text","text":"..."}], ...}
        and may also include structured fields such as `data`, `evidence`, and `debug`.
    """

    _CANONICAL_TOOL_SCHEMAS: List[
        Dict[str, Any]
    ] = []  # populated by subclass/module constant

    @classmethod
    def canonical_tool_schemas(cls) -> List[Dict[str, Any]]:
        return deepcopy(cls._CANONICAL_TOOL_SCHEMAS)

    def tool_schemas(self) -> List[Dict[str, Any]]:
        return self.canonical_tool_schemas()

    def tool_names(self) -> List[str]:
        return [
            str(s.get("name"))
            for s in self.tool_schemas()
            if isinstance(s.get("name"), str)
        ]

    def execute(
        self, tool_name: str, args: Dict[str, Any] | None = None
    ) -> Dict[str, Any]:
        name = (tool_name or "").replace("_", "-")
        payload = args if isinstance(args, dict) else {}

        dispatch = {
            "noi-agent-relations": self.noi_agent_relations,
            "noi-artwork-production-and-location": self.noi_artwork_production_and_location,
            "noi-provenance-ownership-analytics": self.noi_provenance_ownership_analytics,
            "noi-exhibition-analytics": self.noi_exhibition_analytics,
            "noi-auction-analytics": self.noi_auction_analytics,
            "noi-archival-and-publication-search": self.noi_archival_and_publication_search,
            "noi-portrait-and-social-roles": self.noi_portrait_and_social_roles,
            "noi-geo-mobility-and-places": self.noi_geo_mobility_and_places,
            "noi-cross-source-discrepancy-detection": self.noi_cross_source_discrepancy_detection,
            "noi-historical-event-alignment": self.noi_historical_event_alignment,
        }

        fn = dispatch.get(name)
        if fn is None:
            return self._mcp_error(f"Unknown tool: {tool_name}")

        try:
            return fn(**payload)
        except Exception as exc:
            return self._mcp_error(f"Tool execution error in {name}: {exc}")

    # -----------------------------
    # Helper utilities (optional)
    # -----------------------------

    @staticmethod
    def _mcp_text(text: str, *, data: Any | None = None) -> Dict[str, Any]:
        out: Dict[str, Any] = {"content": [{"type": "text", "text": text}]}
        if data is not None:
            out["data"] = data
        return out

    @staticmethod
    def _mcp_error(message: str) -> Dict[str, Any]:
        return {"isError": True, "content": [{"type": "text", "text": message}]}

    @staticmethod
    def _require_any(payload: Dict[str, Any], keys: List[str], *, what: str) -> None:
        if not any(payload.get(k) for k in keys):
            raise ValueError(f"Missing required input for {what}: need one of {keys}")

    # -----------------------------
    # Tool methods (abstract)
    # -----------------------------

    @abstractmethod
    def noi_agent_relations(self, *, task: str, **kwargs: Any) -> Dict[str, Any]:
        """Run agent-centric relationship analytics."""
        ...

    @abstractmethod
    def noi_artwork_production_and_location(
        self, *, task: str, **kwargs: Any
    ) -> Dict[str, Any]:
        """Analyze artwork production constraints and current location."""
        ...

    @abstractmethod
    def noi_provenance_ownership_analytics(
        self, *, task: str, **kwargs: Any
    ) -> Dict[str, Any]:
        """Parse provenance and build ownership analytics and ownership networks."""
        ...

    @abstractmethod
    def noi_exhibition_analytics(self, *, task: str, **kwargs: Any) -> Dict[str, Any]:
        """Run exhibition participation, thematic, and comparative analytics."""
        ...

    @abstractmethod
    def noi_auction_analytics(self, *, task: str, **kwargs: Any) -> Dict[str, Any]:
        """Retrieve auction data and analyze organizers, prices, and lots."""
        ...

    @abstractmethod
    def noi_archival_and_publication_search(
        self, *, task: str, **kwargs: Any
    ) -> Dict[str, Any]:
        """Search archival resources and publications, returning ranked evidence."""
        ...

    @abstractmethod
    def noi_portrait_and_social_roles(
        self, *, task: str, **kwargs: Any
    ) -> Dict[str, Any]:
        """Resolve role/profession queries and portrait-related relations."""
        ...

    @abstractmethod
    def noi_geo_mobility_and_places(
        self, *, task: str, **kwargs: Any
    ) -> Dict[str, Any]:
        """Run place, mobility, overlap, and place-network queries."""
        ...

    @abstractmethod
    def noi_cross_source_discrepancy_detection(
        self, *, task: str, **kwargs: Any
    ) -> Dict[str, Any]:
        """Detect cross-source mismatches such as title and ownership discrepancies."""
        ...

    @abstractmethod
    def noi_historical_event_alignment(
        self, *, task: str, **kwargs: Any
    ) -> Dict[str, Any]:
        """Align exhibitions and artworks with external historical event timelines."""
        ...
