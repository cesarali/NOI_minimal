from __future__ import annotations

import logging
from copy import deepcopy
from typing import Any, Dict, Protocol

from ..mcp_v2.barberini_backend import BarberiniBackend
from ..mcp_v2.noi_museum import NOIMuseum
from .loader import load_config_bundle
from .models import AgentConfig, ChatEngineConfig, MuseumConfig, RuntimeConfig

logger = logging.getLogger("noi.configs")


class MuseumRuntimeBackend(Protocol):
    def tool_schemas(self) -> list[dict[str, Any]]: ...

    def tool_names(self) -> list[str]: ...

    def execute(self, tool_name: str, args: Dict[str, Any] | None = None) -> Dict[str, Any]: ...


def _build_tool_schemas_for_config(
    *,
    canonical_schemas: list[dict[str, Any]],
    config: MuseumConfig,
) -> list[dict[str, Any]]:
    schemas = []
    enabled = set(config.enabled_tools)
    for schema in canonical_schemas:
        name = schema.get("name")
        if not isinstance(name, str) or name not in enabled:
            continue

        next_schema = deepcopy(schema)
        override = config.tool_overrides.get(name)
        if override is not None:
            if override.description_override:
                next_schema["description"] = override.description_override
            if override.parameter_overrides and isinstance(next_schema.get("parameters"), dict):
                next_schema["parameters"].update(deepcopy(override.parameter_overrides))
        schemas.append(next_schema)
    return schemas


def _coerce_source_arg(payload: dict[str, Any], allowed_sources: list[str]) -> None:
    source = payload.get("source")
    if not isinstance(source, str):
        return

    allowed = [s for s in allowed_sources if isinstance(s, str)]
    if allowed and source not in allowed:
        payload["source"] = allowed[0]
    if not allowed:
        payload.pop("source", None)


class ConfiguredNOIMuseum(NOIMuseum):
    def __init__(self, config: MuseumConfig):
        super().__init__()
        self.config = config
        self._tool_schemas = _build_tool_schemas_for_config(
            canonical_schemas=NOIMuseum.canonical_tool_schemas(),
            config=config,
        )

    def tool_schemas(self) -> list[dict[str, Any]]:
        return deepcopy(self._tool_schemas)

    def sources(self) -> list[str]:
        return list(self.config.allowed_sources)

    def execute(self, tool_name: str, args: Dict[str, Any] | None = None) -> Dict[str, Any]:
        normalized = (tool_name or "").replace("_", "-")
        if normalized not in set(self.config.enabled_tools):
            return self._mcp_error(f"Tool disabled by museum config: {tool_name}")

        payload = dict(self.config.default_tool_args.get(normalized, {}))
        if isinstance(args, dict):
            payload.update(args)

        _coerce_source_arg(payload, self.config.allowed_sources)
        return super().execute(normalized, payload)


class ConfiguredBarberiniBackend(BarberiniBackend):
    def __init__(self, config: MuseumConfig):
        super().__init__()
        self.config = config
        self._tool_schemas = _build_tool_schemas_for_config(
            canonical_schemas=BarberiniBackend.canonical_tool_schemas(),
            config=config,
        )

    def tool_schemas(self) -> list[dict[str, Any]]:
        return deepcopy(self._tool_schemas)

    def sources(self) -> list[str]:
        return list(self.config.allowed_sources)

    def execute(self, tool_name: str, args: Dict[str, Any] | None = None) -> Dict[str, Any]:
        normalized = (tool_name or "").replace("_", "-")
        if normalized not in set(self.config.enabled_tools):
            return self._mcp_error(f"Tool disabled by museum config: {tool_name}")

        payload = dict(self.config.default_tool_args.get(normalized, {}))
        if isinstance(args, dict):
            payload.update(args)

        _coerce_source_arg(payload, self.config.allowed_sources)
        return super().execute(normalized, payload)


def _known_tool_names_for_backend(backend: str) -> set[str]:
    if backend == "noi_museum":
        return set(NOIMuseum.canonical_tool_names())
    if backend == "barberini_backend":
        return {
            str(schema.get("name"))
            for schema in BarberiniBackend.canonical_tool_schemas()
            if isinstance(schema.get("name"), str)
        }
    raise ValueError(f"Unsupported museum backend: {backend}")


def _resolve_with_fallback(
    items: dict[str, Any],
    selected_id: str | None,
    default_id: str,
    kind: str,
) -> Any:
    selected = items.get(selected_id or "") if selected_id else None
    if selected and getattr(selected, "enabled", False):
        return selected

    if selected_id:
        logger.warning("Invalid or disabled %s_id='%s'; using default '%s'", kind, selected_id, default_id)

    default = items[default_id]
    if not getattr(default, "enabled", False):
        for cfg in items.values():
            if getattr(cfg, "enabled", False):
                return cfg
    return default


def resolve_runtime_config(
    *,
    agent_id: str | None,
    chat_engine_id: str | None,
    museum_id: str | None,
) -> RuntimeConfig:
    bundle = load_config_bundle()

    agent = _resolve_with_fallback(
        bundle.agents,
        agent_id,
        bundle.defaults.defaults.agent_id,
        "agent",
    )
    chat_engine = _resolve_with_fallback(
        bundle.chat_engines,
        chat_engine_id,
        bundle.defaults.defaults.chat_engine_id,
        "chat_engine",
    )
    museum = _resolve_with_fallback(
        bundle.museums,
        museum_id,
        bundle.defaults.defaults.museum_id,
        "museum",
    )

    resolved_prompt = "\n\n".join(
        part.strip()
        for part in [
            agent.system_prompt_base,
            museum.domain_prompt_snippet,
            chat_engine.assistant_style_suffix,
        ]
        if part and part.strip()
    )

    effective_tools = build_museum_from_config(museum).tool_schemas()

    return RuntimeConfig(
        agent=agent,
        chat_engine=chat_engine,
        museum=museum,
        resolved_prompt=resolved_prompt,
        effective_tools=effective_tools,
    )


def build_museum_from_config(config: MuseumConfig) -> MuseumRuntimeBackend:
    known = _known_tool_names_for_backend(config.backend)
    unknown = [name for name in config.tool_overrides.keys() if name not in known]
    if unknown:
        raise ValueError(f"Unknown tool overrides for museum '{config.id}': {unknown}")

    if config.backend == "noi_museum":
        return ConfiguredNOIMuseum(config)
    if config.backend == "barberini_backend":
        return ConfiguredBarberiniBackend(config)
    raise ValueError(f"Unsupported museum backend: {config.backend}")


def build_agent_kwargs(config: AgentConfig) -> dict[str, Any]:
    return {
        "system_prompt_base": config.system_prompt_base,
        "strict_tools": config.strict_tools,
    }
