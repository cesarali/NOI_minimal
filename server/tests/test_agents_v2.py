"""Tests for v2 provider adapter schema conversion safety."""

from __future__ import annotations

import os

from app.agents_v2.openai_responses_agent import OpenAIResponsesAgent


def test_openai_provider_tools_preserve_required_only():
    canonical = [
        {
            "name": "demo-tool",
            "description": "demo",
            "parameters": {
                "type": "object",
                "properties": {
                    "required_arg": {"type": "string"},
                    "optional_arg": {"type": "number", "default": 3},
                },
                "required": ["required_arg"],
            },
        }
    ]

    agent = OpenAIResponsesAgent(client=None)
    tools = agent.provider_tools(canonical)

    assert len(tools) == 1
    tool = tools[0]
    assert tool["type"] == "function"
    assert tool["name"] == "demo-tool"
    assert tool["strict"] is False

    params = tool["parameters"]
    assert params["required"] == ["required_arg"]
    assert "optional_arg" in params["properties"]
    assert params["additionalProperties"] is False


def test_openai_provider_tools_do_not_mutate_canonical_schema():
    canonical = [
        {
            "name": "demo-tool",
            "description": "demo",
            "parameters": {
                "type": "object",
                "properties": {
                    "required_arg": {"type": "string"},
                    "optional_arg": {"type": "number", "default": 3},
                },
                "required": ["required_arg"],
            },
        }
    ]

    original_required = list(canonical[0]["parameters"]["required"])

    agent = OpenAIResponsesAgent(client=None)
    tools = agent.provider_tools(canonical)

    tools[0]["parameters"]["required"].append("optional_arg")

    assert canonical[0]["parameters"]["required"] == original_required


def test_openai_provider_tools_strict_toggle_via_env():
    canonical = [
        {
            "name": "demo-tool",
            "description": "demo",
            "parameters": {
                "type": "object",
                "properties": {"arg": {"type": "string"}},
                "required": ["arg"],
            },
        }
    ]

    os.environ["OPENAI_MCP_STRICT_TOOLS"] = "1"
    try:
        agent = OpenAIResponsesAgent(client=None)
        tools = agent.provider_tools(canonical)
        assert tools[0]["strict"] is True
    finally:
        os.environ.pop("OPENAI_MCP_STRICT_TOOLS", None)
