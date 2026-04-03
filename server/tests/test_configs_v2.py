from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from app.configs import editor, loader
from app.configs.loader import list_agents, list_chat_engines, list_museums
from app.configs.models import AgentConfig, MuseumConfig
from app.configs.resolver import build_museum_from_config, resolve_runtime_config


def test_config_discovery_lists_enabled_items():
    agents = list_agents()
    chats = list_chat_engines()
    museums = list_museums()

    assert agents
    assert chats
    assert museums
    assert all(item.enabled for item in agents)
    assert all(item.enabled for item in chats)
    assert all(item.enabled for item in museums)


def test_invalid_agent_model_type_fails_validation():
    bad_payload = {
        "id": "bad-agent",
        "name": "Bad Agent",
        "description": "invalid",
        "version": "1.0.0",
        "enabled": True,
        "tags": [],
        "created_at": "2026-02-12T00:00:00Z",
        "updated_at": "2026-02-12T00:00:00Z",
        "provider": "openai_responses",
        "model": 42,
        "temperature": 0.2,
        "system_prompt_base": "x",
        "strict_tools": False,
        "max_output_tokens": None,
        "metadata": {},
    }

    with pytest.raises(Exception):
        AgentConfig.model_validate(bad_payload)


def test_unknown_museum_tool_override_fails_validation():
    payload = {
        "id": "museum-bad-override",
        "name": "Bad Museum",
        "description": "invalid",
        "version": "1.0.0",
        "enabled": True,
        "tags": [],
        "created_at": "2026-02-12T00:00:00Z",
        "updated_at": "2026-02-12T00:00:00Z",
        "backend": "noi_museum",
        "museum_id": "bad",
        "allowed_sources": ["artbench", "wikidata", "join"],
        "enabled_tools": ["search-by-title"],
        "default_tool_args": {},
        "tool_overrides": {
            "not-a-real-tool": {
                "description_override": "x",
            }
        },
        "domain_prompt_snippet": "x",
    }
    museum = MuseumConfig.model_validate(payload)

    with pytest.raises(ValueError):
        build_museum_from_config(museum)


def test_runtime_resolve_falls_back_to_default_for_invalid_ids():
    runtime = resolve_runtime_config(
        agent_id="missing-agent",
        chat_engine_id="missing-chat",
        museum_id="missing-museum",
    )

    assert runtime.agent.id == "openai_default"
    assert runtime.chat_engine.id == "chat_default"
    assert runtime.museum.id == "noi_default"


def test_tool_filtering_and_prompt_composition():
    runtime = resolve_runtime_config(
        agent_id="openai_default",
        chat_engine_id="chat_default",
        museum_id="noi_default",
    )

    assert runtime.resolved_prompt
    assert runtime.agent.system_prompt_base in runtime.resolved_prompt
    assert runtime.museum.domain_prompt_snippet in runtime.resolved_prompt
    assert runtime.chat_engine.assistant_style_suffix in runtime.resolved_prompt

    museum = build_museum_from_config(runtime.museum)
    tool_names = museum.tool_names()
    assert set(tool_names) == set(runtime.museum.enabled_tools)


def test_config_endpoints(client):
    for endpoint in ["/api/configs/agents", "/api/configs/chat_engines", "/api/configs/museums"]:
        resp = client.get(endpoint)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert "items" in data
        assert isinstance(data["items"], list)
        assert data["items"]


def test_config_detail_endpoints(client):
    checks = [
        ("/api/configs/agents/openai_default", "openai_default"),
        ("/api/configs/chat_engines/chat_default", "chat_default"),
        ("/api/configs/museums/noi_default", "noi_default"),
    ]
    for endpoint, expected_id in checks:
        resp = client.get(endpoint)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data.get("id") == expected_id


def _use_temp_config_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    source_root = Path(__file__).resolve().parents[1] / "configurations"
    target_root = tmp_path / "configurations"
    shutil.copytree(source_root, target_root)
    monkeypatch.setattr(loader, "_config_root", lambda: target_root)
    monkeypatch.setattr(editor, "_config_root", lambda: target_root)
    loader.load_config_bundle.cache_clear()
    return target_root


def test_patch_metadata_updates_existing_config(client, monkeypatch, tmp_path):
    _use_temp_config_root(monkeypatch, tmp_path)
    monkeypatch.setenv("NOI_CONFIG_EDIT_ENABLED", "true")

    before = client.get("/api/configs/agents/openai_default")
    assert before.status_code == 200
    before_data = before.json()

    resp = client.patch(
        "/api/configs/agents/openai_default/metadata",
        json={"metadata": {"owner": "qa", "note": "patched"}},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["metadata"] == {"owner": "qa", "note": "patched"}
    assert payload["updated_at"] != before_data["updated_at"]

    after = client.get("/api/configs/agents/openai_default")
    assert after.status_code == 200
    assert after.json()["metadata"] == {"owner": "qa", "note": "patched"}


def test_save_as_new_creates_enabled_config_and_lists_it(client, monkeypatch, tmp_path):
    root = _use_temp_config_root(monkeypatch, tmp_path)
    monkeypatch.setenv("NOI_CONFIG_EDIT_ENABLED", "true")

    resp = client.post(
        "/api/configs/chat_engines/chat_default/metadata/save_as_new",
        json={"metadata": {"owner": "qa", "tier": "beta"}},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()

    created_id = payload["created_id"]
    created_cfg = payload["config"]
    assert created_id.startswith("chat_default-copy")
    assert created_cfg["id"] == created_id
    assert created_cfg["enabled"] is True
    assert created_cfg["name"].startswith("Chat Default (")
    assert created_cfg["version"] == "1.0.0"
    assert created_cfg["metadata"] == {"owner": "qa", "tier": "beta"}

    created_path = root / "chat_engines" / f"{created_id}.json"
    assert created_path.exists()
    with created_path.open("r", encoding="utf-8") as f:
        saved = json.load(f)
    assert saved["id"] == created_id

    listing = client.get("/api/configs/chat_engines")
    assert listing.status_code == 200
    ids = {item["id"] for item in listing.json()["items"]}
    assert created_id in ids


def test_metadata_edit_requires_env_flag(client, monkeypatch, tmp_path):
    _use_temp_config_root(monkeypatch, tmp_path)
    monkeypatch.delenv("NOI_CONFIG_EDIT_ENABLED", raising=False)

    patch_resp = client.patch(
        "/api/configs/museums/noi_default/metadata",
        json={"metadata": {"owner": "qa"}},
    )
    assert patch_resp.status_code == 403

    create_resp = client.post(
        "/api/configs/museums/noi_default/metadata/save_as_new",
        json={"metadata": {"owner": "qa"}},
    )
    assert create_resp.status_code == 403


def test_metadata_edit_rejects_non_object_payload(client, monkeypatch, tmp_path):
    _use_temp_config_root(monkeypatch, tmp_path)
    monkeypatch.setenv("NOI_CONFIG_EDIT_ENABLED", "true")

    resp = client.patch(
        "/api/configs/agents/openai_default/metadata",
        json={"metadata": ["bad"]},
    )
    assert resp.status_code == 422


def test_put_config_updates_full_json(client, monkeypatch, tmp_path):
    _use_temp_config_root(monkeypatch, tmp_path)
    monkeypatch.setenv("NOI_CONFIG_EDIT_ENABLED", "true")

    before = client.get("/api/configs/agents/openai_default")
    assert before.status_code == 200
    cfg = before.json()
    cfg["description"] = "Updated full config description."
    cfg["temperature"] = 0.25
    cfg["metadata"] = {"owner": "qa", "greeter_lines": ["Line A", "Line B"]}

    resp = client.put(
        "/api/configs/agents/openai_default",
        json={"config": cfg},
    )
    assert resp.status_code == 200, resp.text
    updated = resp.json()
    assert updated["id"] == "openai_default"
    assert updated["description"] == "Updated full config description."
    assert updated["temperature"] == 0.25
    assert updated["metadata"]["owner"] == "qa"


def test_save_as_new_from_full_config(client, monkeypatch, tmp_path):
    root = _use_temp_config_root(monkeypatch, tmp_path)
    monkeypatch.setenv("NOI_CONFIG_EDIT_ENABLED", "true")

    source = client.get("/api/configs/chat_engines/chat_default")
    assert source.status_code == 200
    cfg = source.json()
    cfg["name"] = "Chat Default"
    cfg["description"] = "Full config save-as-new test."
    cfg["metadata"] = {"owner": "qa", "experiment": "full-editor"}

    resp = client.post(
        "/api/configs/chat_engines/chat_default/save_as_new",
        json={"config": cfg},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    created_id = payload["created_id"]
    created_cfg = payload["config"]
    assert created_id.startswith("chat_default-copy")
    assert created_cfg["id"] == created_id
    assert created_cfg["enabled"] is True
    assert created_cfg["description"] == "Full config save-as-new test."
    assert created_cfg["metadata"]["experiment"] == "full-editor"
    assert created_cfg["name"].startswith("Chat Default (")

    created_path = root / "chat_engines" / f"{created_id}.json"
    assert created_path.exists()
