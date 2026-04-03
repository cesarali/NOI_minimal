from __future__ import annotations

import logging
import os
import re
import uuid
from typing import Any, Iterable, List, Optional


def _resolve_log_level() -> int:
    level_name = os.getenv("NOI_CHAT_LOG_LEVEL", "INFO").upper()
    level = logging.getLevelName(level_name)
    return level if isinstance(level, int) else logging.INFO


def get_logger(name: str = "noi.chat.v2") -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(_resolve_log_level())
    return logger


def new_cid() -> str:
    return uuid.uuid4().hex[:8]


def log_with_cid(logger: logging.Logger, cid: str, level: int, msg: str, *args: Any) -> None:
    logger.log(level, "[cid=%s] " + msg, cid, *args)


def truncate(text: Any, max_len: int) -> str:
    if text is None:
        return ""
    value = str(text)
    if len(value) <= max_len:
        return value
    return value[:max_len] + "..."


def single_line(text: str) -> str:
    return text.replace("\n", "\\n")


def normalize_chat_output(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = re.sub(r"https?://artbench\.com/api/v2/images/", "/api/v2/images/", normalized)
    if os.getenv("NOI_CHAT_PLAIN_IMAGES", "") == "1":
        normalized = re.sub(r"!\[[^\]]*\]\(([^)]+)\)", r"Image: \1", normalized)
    return normalized


def chunk_text(text: str, max_len: int = 500) -> List[str]:
    if text == "":
        return [""]
    return [text[i : i + max_len] for i in range(0, len(text), max_len)]


def iter_sse_events(chunks: List[str]) -> Iterable[str]:
    for chunk in chunks:
        for line in chunk.split("\n"):
            yield f"data: {line}\n"
        yield "\n"


def last_message_previews(items: List[Any], count: int = 2) -> List[str]:
    previews: List[str] = []
    for item in reversed(items):
        content = None
        role = None
        if isinstance(item, dict):
            role = item.get("role")
            content = item.get("content")
        else:
            role = getattr(item, "role", None)
            content = getattr(item, "content", None)

        if role and content:
            if isinstance(content, str):
                preview_text = content
            elif isinstance(content, list):
                parts: List[str] = []
                for part in content:
                    if isinstance(part, dict):
                        text = part.get("text")
                        if isinstance(text, str):
                            parts.append(text)
                preview_text = " ".join(parts)
            else:
                preview_text = str(content)

            if preview_text:
                previews.append(single_line(truncate(preview_text, 200)))
                if len(previews) >= count:
                    break

    return list(reversed(previews))


def extract_mcp_text(result: Any) -> str:
    if isinstance(result, dict):
        content = result.get("content")
        if isinstance(content, list):
            texts: List[str] = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    text = part.get("text")
                    if isinstance(text, str) and text:
                        texts.append(text)
            if texts:
                return "\n".join(texts)
    return ""


def estimate_output_size(obj: Any) -> int:
    if obj is None:
        return 0
    if isinstance(obj, str):
        return len(obj)
    if isinstance(obj, bytes):
        return len(obj)
    if isinstance(obj, dict):
        total = 0
        for key, value in obj.items():
            total += estimate_output_size(key)
            total += estimate_output_size(value)
        return total
    if isinstance(obj, (list, tuple)):
        return sum(estimate_output_size(value) for value in obj)
    return len(str(obj))


def parse_total_from_text(text: str) -> Optional[int]:
    match = re.search(r"Total\s*=\s*(\d+)", text)
    if match:
        try:
            return int(match.group(1))
        except ValueError:
            return None
    return None


def get_item_attr(item: Any, key: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)
