from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from ..agents_v2.openai_responses_agent import OpenAIResponsesAgent
from ..chat_v2.engine import ChatEngine
from ..chat_v2.logging import get_logger
from ..configs.resolver import (
    build_agent_kwargs,
    build_museum_from_config,
    resolve_runtime_config,
)

router = APIRouter()
logger = get_logger("noi.chat.v2")
DEFAULT_GREETER_LINES = [
    "Hello! I'm the NOI copilot (tool-enabled).",
    "I can search ArtBench/Wikidata/Joins via tools.",
]


def _coerce_greeter_lines(metadata: Any) -> list[str]:
    if not isinstance(metadata, dict):
        return []

    raw_lines = metadata.get("greeter_lines")
    if isinstance(raw_lines, list):
        out = [str(line).strip() for line in raw_lines if str(line).strip()]
        if out:
            return out

    raw_text = metadata.get("greeter_text")
    if isinstance(raw_text, str):
        out = [line.strip() for line in raw_text.splitlines() if line.strip()]
        if out:
            return out

    return []


@router.get("/stream_mcp_v2")
def chat_stream_mcp_v2(
    body: str | None = Query(default=None),
    text: str | None = Query(default=None),
    role: str | None = Query(default=None),
    agent_id: str | None = Query(default=None),
    chat_engine_id: str | None = Query(default=None),
    museum_id: str | None = Query(default=None),
):
    def gen():
        runtime = resolve_runtime_config(
            agent_id=agent_id,
            chat_engine_id=chat_engine_id,
            museum_id=museum_id,
        )

        if role == "greeter":
            lines = (
                _coerce_greeter_lines(runtime.agent.metadata)
                or _coerce_greeter_lines(runtime.chat_engine.metadata)
                or DEFAULT_GREETER_LINES
            )
            for line in lines:
                yield f"data: {line}\n\n"
            yield "data: [DONE]\n\n"
            return

        if body:
            payload = json.loads(body)
            inbound = payload.get("messages", [])
            conversation = []
            for item in inbound:
                if isinstance(item, dict) and item.get("role") in {"user", "assistant"}:
                    conversation.append(item)
            messages = [
                {"role": "system", "content": runtime.resolved_prompt},
                *conversation,
            ]
        elif text:
            messages = [
                {"role": "system", "content": runtime.resolved_prompt},
                {"role": "user", "content": text},
            ]
        else:
            yield "data: [error] No input provided\n\n"
            yield "data: [DONE]\n\n"
            return

        engine = ChatEngine(
            agent=OpenAIResponsesAgent(**build_agent_kwargs(runtime.agent)),
            museum=build_museum_from_config(runtime.museum),
            logger=logger,
        )

        for chunk in engine.run_sse(
            messages=list(messages),
            model=runtime.agent.model,
            temperature=runtime.agent.temperature,
            max_iters=runtime.chat_engine.max_iters,
            debug_traces=runtime.chat_engine.debug_traces,
            chunk_size=runtime.chat_engine.sse_chunk_size,
        ):
            yield chunk

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
