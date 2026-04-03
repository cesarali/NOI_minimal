"""Smoke tests for parallel v2 chat and MCP endpoints."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from app.configs import loader


def _sample_artbench_title() -> str:
    from app.core.db import get_artbench_points

    artbench = get_artbench_points()
    doc = artbench.find_one(
        {"filename": {"$exists": True, "$ne": ""}},
        projection={"_id": 0, "filename": 1, "artwork_key": 1},
    )
    assert doc, "Expected at least one ArtBench document in Mongo"
    return str(doc.get("filename") or doc.get("artwork_key") or "")


def test_v2_mcp_tools_discovery(client):
    r = client.get("/api/mcp/v2/mcp-tools")
    assert r.status_code == 200, r.text
    data = r.json()
    assert "tools" in data and isinstance(data["tools"], list)
    assert "search-by-title" in data["tools"]
    assert "sources" in data and isinstance(data["sources"], list)


def test_v2_mcp_call_search_by_title(client):
    title = _sample_artbench_title()
    r = client.post(
        "/api/mcp/v2/mcp-call/search-by-title",
        json={"title": title, "source": "artbench", "limit": 1, "page": 1},
    )
    assert r.status_code == 200, r.text
    payload = r.json()
    if isinstance(payload, dict):
        assert "content" in payload
    else:
        assert isinstance(payload, list)
        assert payload


def test_v2_chat_stream_mcp_greeter_wire_compat(client):
    r = client.get("/api/chat/stream_mcp_v2", params={"role": "greeter"})
    assert r.status_code == 200, r.text
    assert r.headers.get("content-type", "").startswith("text/event-stream")
    text = r.text
    assert "data: Hello! I'm the NOI copilot (tool-enabled)." in text
    assert "data: [DONE]" in text


def test_v2_chat_stream_mcp_missing_input(client):
    r = client.get("/api/chat/stream_mcp_v2")
    assert r.status_code == 200, r.text
    text = r.text
    assert "data: [error] No input provided" in text
    assert "data: [DONE]" in text


def test_v2_chat_stream_mcp_greeter_uses_agent_metadata(client, monkeypatch, tmp_path):
    source_root = Path(__file__).resolve().parents[1] / "configurations"
    target_root = tmp_path / "configurations"
    shutil.copytree(source_root, target_root)

    agent_path = target_root / "agents" / "openai_default.json"
    with agent_path.open("r", encoding="utf-8") as f:
        payload = json.load(f)
    payload["metadata"] = {
        **payload.get("metadata", {}),
        "greeter_lines": ["Configured greeter line one.", "Configured greeter line two."],
    }
    with agent_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
        f.write("\n")

    monkeypatch.setattr(loader, "_config_root", lambda: target_root)
    loader.load_config_bundle.cache_clear()

    r = client.get("/api/chat/stream_mcp_v2", params={"role": "greeter"})
    assert r.status_code == 200, r.text
    text = r.text
    assert "data: Configured greeter line one." in text
    assert "data: Configured greeter line two." in text
    assert "data: [DONE]" in text
