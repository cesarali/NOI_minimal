from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .loader import _config_root, load_config_bundle
from .models import AgentConfig, ChatEngineConfig, MuseumConfig

_KIND_TO_FOLDER_AND_MODEL: dict[str, tuple[str, type[BaseModel]]] = {
    "agents": ("agents", AgentConfig),
    "chat_engines": ("chat_engines", ChatEngineConfig),
    "museums": ("museums", MuseumConfig),
}


def _kind_spec(kind: str) -> tuple[Path, type[BaseModel]]:
    spec = _KIND_TO_FOLDER_AND_MODEL.get(kind)
    if spec is None:
        raise ValueError(f"Unsupported config kind '{kind}'")
    folder_name, model_type = spec
    return _config_root() / folder_name, model_type


def _validate_payload(model_type: type[BaseModel], payload: dict[str, Any]) -> BaseModel:
    return model_type.model_validate(payload)


def _write_atomic(path: Path, payload: dict[str, Any]) -> None:
    tmp_path = path.with_suffix(".json.tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.write("\n")
    tmp_path.replace(path)


def _read_payload(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        payload = json.load(f)
    if not isinstance(payload, dict):
        raise ValueError(f"Config file must contain a JSON object: {path}")
    return payload


def _timestamp() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _date_tag() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def _file_for_id(folder: Path, config_id: str) -> Path:
    return folder / f"{config_id}.json"


def _next_copy_id(folder: Path, source_id: str) -> str:
    base = f"{source_id}-copy-{_date_tag()}"
    candidate = base
    index = 2
    while _file_for_id(folder, candidate).exists():
        candidate = f"{base}-{index}"
        index += 1
    return candidate


def _next_name(folder: Path, base_name: str) -> str:
    # Keep names human-readable and avoid collisions by date-tagging and optional index suffix.
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    candidate = f"{base_name} ({stamp})"
    existing = {
        _read_payload(path).get("name", "")
        for path in folder.glob("*.json")
    }
    if candidate not in existing:
        return candidate

    index = 2
    while True:
        with_idx = f"{candidate} #{index}"
        if with_idx not in existing:
            return with_idx
        index += 1


def _normalize_update_payload(
    kind: str,
    config_id: str,
    candidate_obj: dict[str, Any],
) -> tuple[Path, type[BaseModel], dict[str, Any]]:
    folder, model_type = _kind_spec(kind)
    path = _file_for_id(folder, config_id)
    if not path.exists():
        raise FileNotFoundError(f"Config not found: {kind}/{config_id}")

    existing = _read_payload(path)
    now = _timestamp()
    payload = dict(candidate_obj)
    payload["id"] = config_id
    payload["created_at"] = existing.get("created_at", now)
    payload["updated_at"] = now
    return folder, model_type, payload


def update_config(kind: str, config_id: str, config_obj: dict[str, Any]) -> dict[str, Any]:
    folder, model_type, payload = _normalize_update_payload(kind, config_id, config_obj)
    out_payload = _validate_payload(model_type, payload).model_dump(mode="json")
    _write_atomic(_file_for_id(folder, config_id), out_payload)
    load_config_bundle.cache_clear()
    load_config_bundle()
    return out_payload


def save_as_new_config(
    kind: str,
    source_id: str,
    config_obj: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    folder, model_type = _kind_spec(kind)
    source_path = _file_for_id(folder, source_id)
    if not source_path.exists():
        raise FileNotFoundError(f"Config not found: {kind}/{source_id}")

    created_id = _next_copy_id(folder, source_id)
    now = _timestamp()
    payload = dict(config_obj)
    payload["id"] = created_id
    payload["enabled"] = True
    payload["created_at"] = now
    payload["updated_at"] = now

    requested_name = str(payload.get("name") or "Config").strip()
    existing_names = {_read_payload(path).get("name", "") for path in folder.glob("*.json")}
    payload["name"] = _next_name(folder, requested_name) if requested_name in existing_names else requested_name

    out_payload = _validate_payload(model_type, payload).model_dump(mode="json")
    _write_atomic(_file_for_id(folder, created_id), out_payload)
    load_config_bundle.cache_clear()
    load_config_bundle()
    return created_id, out_payload


def update_metadata(kind: str, config_id: str, metadata_obj: dict[str, Any]) -> dict[str, Any]:
    folder, _ = _kind_spec(kind)
    path = _file_for_id(folder, config_id)
    if not path.exists():
        raise FileNotFoundError(f"Config not found: {kind}/{config_id}")
    payload = _read_payload(path)
    payload["metadata"] = metadata_obj
    return update_config(kind=kind, config_id=config_id, config_obj=payload)


def save_as_new_with_metadata(
    kind: str,
    source_id: str,
    metadata_obj: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    folder, _ = _kind_spec(kind)
    source_path = _file_for_id(folder, source_id)
    if not source_path.exists():
        raise FileNotFoundError(f"Config not found: {kind}/{source_id}")
    payload = _read_payload(source_path)
    payload["metadata"] = metadata_obj
    return save_as_new_config(kind=kind, source_id=source_id, config_obj=payload)
