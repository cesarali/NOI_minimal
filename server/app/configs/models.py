from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Literal

from pydantic import BaseModel, Field, ConfigDict

Source = Literal["artbench", "wikidata", "join"]
StreamType = Literal["mcp_v2", "mcp", "free"]


class ConfigEnvelope(BaseModel):
    id: str
    name: str
    description: str
    version: str
    enabled: bool
    tags: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    metadata: Dict[str, Any] = Field(default_factory=dict)


class AgentConfig(ConfigEnvelope):
    kind: Literal["agent"] = "agent"
    provider: Literal["openai_responses"]
    model: str
    temperature: float
    system_prompt_base: str
    strict_tools: bool = False
    max_output_tokens: int | None = None


class ChatTimeouts(BaseModel):
    provider_timeout_ms: int | None = None


class ChatDefaults(BaseModel):
    stream: StreamType = "mcp_v2"


class ChatEngineConfig(ConfigEnvelope):
    kind: Literal["chat_engine"] = "chat_engine"
    max_iters: int = 8
    sse_chunk_size: int = 500
    debug_traces: bool = False
    quote_tool_lists_verbatim: bool = True
    assistant_style_suffix: str = ""
    timeouts: ChatTimeouts = Field(default_factory=ChatTimeouts)
    defaults: ChatDefaults = Field(default_factory=ChatDefaults)


class ToolOverride(BaseModel):
    description_override: str | None = None
    parameter_overrides: Dict[str, Any] | None = None


class MuseumConfig(ConfigEnvelope):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["museum"] = "museum"
    backend: Literal["noi_museum", "barberini_backend"]
    museum_id: str
    allowed_sources: list[Source] = Field(default_factory=lambda: ["artbench", "wikidata", "join"])
    enabled_tools: list[str] = Field(default_factory=list)
    default_tool_args: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    tool_overrides: Dict[str, ToolOverride] = Field(default_factory=dict)
    domain_prompt_snippet: str = ""


class ConfigListItem(BaseModel):
    id: str
    name: str
    description: str
    enabled: bool
    version: str


class RuntimeConfig(BaseModel):
    agent: AgentConfig
    chat_engine: ChatEngineConfig
    museum: MuseumConfig
    resolved_prompt: str
    effective_tools: list[dict[str, Any]]


class ConfigIndexDefaults(BaseModel):
    agent_id: str
    chat_engine_id: str
    museum_id: str


class ConfigIndex(BaseModel):
    defaults: ConfigIndexDefaults
