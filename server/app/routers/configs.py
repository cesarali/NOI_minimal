from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..configs.editor import (
    save_as_new_config,
    save_as_new_with_metadata,
    update_config,
    update_metadata,
)
from ..configs.loader import (
    get_agent,
    get_chat_engine,
    get_museum,
    list_agents,
    list_chat_engines,
    list_museums,
)

router = APIRouter()


class MetadataUpdateRequest(BaseModel):
    metadata: dict[str, Any] = Field(default_factory=dict)


class ConfigUpdateRequest(BaseModel):
    config: dict[str, Any] = Field(default_factory=dict)


def _ensure_edit_enabled() -> None:
    if os.getenv("NOI_CONFIG_EDIT_ENABLED", "").lower() != "true":
        raise HTTPException(
            status_code=403,
            detail="Config editing disabled. Set NOI_CONFIG_EDIT_ENABLED=true.",
        )


@router.get("/agents")
def get_agents():
    return {"items": [item.model_dump(mode="json") for item in list_agents()]}


@router.get("/chat_engines")
def get_chat_engines():
    return {"items": [item.model_dump(mode="json") for item in list_chat_engines()]}


@router.get("/museums")
def get_museums():
    return {"items": [item.model_dump(mode="json") for item in list_museums()]}


@router.get("/agents/{config_id}")
def get_agent_config(config_id: str):
    cfg = get_agent(config_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail="Agent config not found")
    return cfg.model_dump(mode="json")


@router.get("/chat_engines/{config_id}")
def get_chat_engine_config(config_id: str):
    cfg = get_chat_engine(config_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail="Chat engine config not found")
    return cfg.model_dump(mode="json")


@router.get("/museums/{config_id}")
def get_museum_config(config_id: str):
    cfg = get_museum(config_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail="Museum config not found")
    return cfg.model_dump(mode="json")


@router.patch("/{kind}/{config_id}/metadata")
def patch_config_metadata(kind: str, config_id: str, body: MetadataUpdateRequest):
    _ensure_edit_enabled()
    try:
        return update_metadata(kind=kind, config_id=config_id, metadata_obj=body.metadata)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Config not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/{kind}/{config_id}")
def put_config(kind: str, config_id: str, body: ConfigUpdateRequest):
    _ensure_edit_enabled()
    try:
        return update_config(kind=kind, config_id=config_id, config_obj=body.config)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Config not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{kind}/{config_id}/save_as_new")
def save_config_as_new(kind: str, config_id: str, body: ConfigUpdateRequest):
    _ensure_edit_enabled()
    try:
        created_id, cfg = save_as_new_config(
            kind=kind,
            source_id=config_id,
            config_obj=body.config,
        )
        return {"created_id": created_id, "config": cfg}
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Config not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{kind}/{config_id}/metadata/save_as_new")
def save_config_metadata_as_new(kind: str, config_id: str, body: MetadataUpdateRequest):
    _ensure_edit_enabled()
    try:
        created_id, cfg = save_as_new_with_metadata(
            kind=kind,
            source_id=config_id,
            metadata_obj=body.metadata,
        )
        return {"created_id": created_id, "config": cfg}
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Config not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
