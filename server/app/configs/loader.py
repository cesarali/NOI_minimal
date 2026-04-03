from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, TypeVar

from pydantic import BaseModel

from ..mcp_v2.barberini_backend import BarberiniBackend
from ..mcp_v2.museum_base import MuseumBackend
from .models import (
    AgentConfig,
    ChatEngineConfig,
    ConfigIndex,
    ConfigListItem,
    MuseumConfig,
)

logger = logging.getLogger("noi.configs")

T = TypeVar("T", bound=BaseModel)


def _canonical_tool_names_for_backend(backend: str) -> set[str]:
    if backend == "noi_museum":
        return set(MuseumBackend.canonical_tool_names())
    if backend == "barberini_backend":
        return {
            str(schema.get("name"))
            for schema in BarberiniBackend.canonical_tool_schemas()
            if isinstance(schema.get("name"), str)
        }
    raise ValueError(f"Unsupported museum backend: {backend}")


@dataclass(frozen=True)
class ConfigBundle:
    agents: dict[str, AgentConfig]
    chat_engines: dict[str, ChatEngineConfig]
    museums: dict[str, MuseumConfig]
    defaults: ConfigIndex


def _config_root() -> Path:
    return Path(__file__).resolve().parents[2] / "configurations"


def _read_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        payload = json.load(f)
    if not isinstance(payload, dict):
        raise ValueError(f"Config file must contain JSON object: {path}")
    return payload


def _load_kind(folder: Path, model_type: type[T], kind_name: str) -> dict[str, T]:
    out: dict[str, T] = {}
    if not folder.exists():
        return out

    for path in sorted(folder.glob("*.json")):
        payload = _read_json(path)
        parsed = model_type.model_validate(payload)
        if parsed.id in out:
            raise ValueError(f"Duplicate {kind_name} config id='{parsed.id}'")
        out[parsed.id] = parsed
    return out


def _validate_museum_references(museums: dict[str, MuseumConfig]) -> None:
    canonical_sources = set(MuseumBackend.canonical_sources())

    for museum in museums.values():
        canonical_names = _canonical_tool_names_for_backend(museum.backend)
        unknown_enabled = [name for name in museum.enabled_tools if name not in canonical_names]
        if unknown_enabled:
            raise ValueError(
                f"Museum '{museum.id}' has unknown enabled_tools: {unknown_enabled}"
            )

        unknown_overrides = [
            name for name in museum.tool_overrides.keys() if name not in canonical_names
        ]
        if unknown_overrides:
            raise ValueError(
                f"Museum '{museum.id}' has unknown tool_overrides keys: {unknown_overrides}"
            )

        bad_sources = [source for source in museum.allowed_sources if source not in canonical_sources]
        if bad_sources:
            raise ValueError(f"Museum '{museum.id}' has unsupported sources: {bad_sources}")


def _must_have_enabled(configs: dict[str, BaseModel], kind: str) -> None:
    if not any(getattr(cfg, "enabled", False) for cfg in configs.values()):
        raise ValueError(f"At least one enabled {kind} config is required")


@lru_cache(maxsize=1)
def load_config_bundle() -> ConfigBundle:
    root = _config_root()

    index = ConfigIndex.model_validate(_read_json(root / "index.json"))
    agents = _load_kind(root / "agents", AgentConfig, "agent")
    chat_engines = _load_kind(root / "chat_engines", ChatEngineConfig, "chat_engine")
    museums = _load_kind(root / "museums", MuseumConfig, "museum")

    _must_have_enabled(agents, "agent")
    _must_have_enabled(chat_engines, "chat_engine")
    _must_have_enabled(museums, "museum")

    _validate_museum_references(museums)

    if index.defaults.agent_id not in agents:
        raise ValueError("Default agent_id in index.json does not exist")
    if index.defaults.chat_engine_id not in chat_engines:
        raise ValueError("Default chat_engine_id in index.json does not exist")
    if index.defaults.museum_id not in museums:
        raise ValueError("Default museum_id in index.json does not exist")

    return ConfigBundle(
        agents=agents,
        chat_engines=chat_engines,
        museums=museums,
        defaults=index,
    )


def list_agents() -> list[ConfigListItem]:
    bundle = load_config_bundle()
    return [
        ConfigListItem(
            id=cfg.id,
            name=cfg.name,
            description=cfg.description,
            enabled=cfg.enabled,
            version=cfg.version,
        )
        for cfg in bundle.agents.values()
        if cfg.enabled
    ]


def list_chat_engines() -> list[ConfigListItem]:
    bundle = load_config_bundle()
    return [
        ConfigListItem(
            id=cfg.id,
            name=cfg.name,
            description=cfg.description,
            enabled=cfg.enabled,
            version=cfg.version,
        )
        for cfg in bundle.chat_engines.values()
        if cfg.enabled
    ]


def list_museums() -> list[ConfigListItem]:
    bundle = load_config_bundle()
    return [
        ConfigListItem(
            id=cfg.id,
            name=cfg.name,
            description=cfg.description,
            enabled=cfg.enabled,
            version=cfg.version,
        )
        for cfg in bundle.museums.values()
        if cfg.enabled
    ]


def get_agent(config_id: str) -> AgentConfig | None:
    return load_config_bundle().agents.get(config_id)


def get_chat_engine(config_id: str) -> ChatEngineConfig | None:
    return load_config_bundle().chat_engines.get(config_id)


def get_museum(config_id: str) -> MuseumConfig | None:
    return load_config_bundle().museums.get(config_id)
