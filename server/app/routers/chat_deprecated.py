import json
import os
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from openai import OpenAI

router = APIRouter()


def _load_api_key() -> str | None:
    key = os.getenv("OPENAI_API_KEY") or os.getenv("OPEN_AI_KEY")
    if key:
        return key.strip()

    here = Path(__file__).resolve()
    server_dir = here.parents[3]  # .../server
    repo_root = here.parents[4] if len(here.parents) > 4 else server_dir.parent
    candidates = [
        Path.cwd() / "OPEN_AI_KEY.txt",
        server_dir / "OPEN_AI_KEY.txt",
        repo_root / "OPEN_AI_KEY.txt",
    ]

    for path in candidates:
        try:
            if path.is_file():
                return path.read_text().strip()
        except OSError:
            continue

    return None


@lru_cache(maxsize=1)
def _get_openai_client() -> OpenAI | None:
    api_key = _load_api_key()
    if not api_key:
        return None
    return OpenAI(api_key=api_key)


@router.get("/stream")
def chat_stream(
    body: str | None = Query(default=None),
    text: str | None = Query(default=None),
    role: str | None = Query(default=None),
):
    def gen():
        # ---- GREETER ----
        if role == "greeter":
            yield "data: Hello! I'm the NOI copilot.\n\n"
            yield "data: Ask me about Network of Impressionism workflows.\n\n"
            yield "data: [DONE]\n\n"
            return

        # ---- MESSAGE PREP ----
        if body:
            payload = json.loads(body)
            messages = payload.get("messages", [])
        elif text:
            messages = [
                {"role": "system", "content": "You are a helpful AI copilot."},
                {"role": "user", "content": text},
            ]
        else:
            yield "data: [error] No input provided\n\n"
            yield "data: [DONE]\n\n"
            return

        client = _get_openai_client()
        if client is None:
            yield "data: [error] OpenAI API key not configured\n\n"
            yield "data: [DONE]\n\n"
            return

        # ---- OPENAI CALL ----
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            temperature=0.3,
        )
        full = resp.choices[0].message.content
        # send full reply once
        yield f"data: {full}\n\n"
        yield "data: [DONE]\n\n"
        # Explicitly end generator
        return

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
