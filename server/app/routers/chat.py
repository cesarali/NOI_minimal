# server/app/routers/chat.py
from __future__ import annotations
import logging

import base64
import json
import os
import re
import uuid
from functools import lru_cache
from pathlib import Path
from time import perf_counter
from typing import Any, Dict, Iterable, List, Literal, Optional, Tuple
from urllib.parse import unquote

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from openai import OpenAI
from openai import BadRequestError

from ..core.db import (
    get_artbench_points,
    get_artwork_edges,
    get_artwork_entities,
    get_entities,
)
from ..core.images import _resolve_image_path


def _resolve_log_level() -> int:
    level_name = os.getenv("NOI_CHAT_LOG_LEVEL", "INFO").upper()
    level = logging.getLevelName(level_name)
    return level if isinstance(level, int) else logging.INFO


logger = logging.getLogger("noi.chat.mcp")
logger.setLevel(_resolve_log_level())

router = APIRouter()

Source = Literal["artbench", "wikidata", "join"]


# -----------------------------------------------------------------------------
# OpenAI client (same as before)
# -----------------------------------------------------------------------------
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


# -----------------------------------------------------------------------------
# Tool schemas (OpenAI Responses API)
# NOTE: names match TOOLS.md ("search-by-title", etc.)
# We add OPTIONAL "source" to let you pick artbench/wikidata/join.
# -----------------------------------------------------------------------------
OPENAI_TOOLS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "name": "search-by-title",
        "description": "Search for artworks by title. Pagination supported with page. Optional source selects artbench/wikidata/join.",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "The title of the artwork to search for.",
                },
                "limit": {
                    "type": "number",
                    "description": "Results per page.",
                    "default": 10,
                },
                "page": {"type": "number", "description": "Page number.", "default": 1},
                "source": {
                    "type": "string",
                    "enum": ["artbench", "wikidata", "join"],
                    "description": "Which backend to query. join = wikidata + image_url when an artbench mapping exists.",
                    "default": "join",
                },
            },
            "required": ["title"],
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "get-artwork-by-id",
        "description": "Get detailed info about a specific artwork by ID. Optional source selects artbench/wikidata/join.",
        "parameters": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "description": "Artwork identifier (artwork_key for artbench, QID for wikidata/join).",
                },
                "includeImage": {
                    "type": "boolean",
                    "description": "Whether to include base64 image if available.",
                    "default": True,
                },
                "source": {
                    "type": "string",
                    "enum": ["artbench", "wikidata", "join"],
                    "description": "Which backend to query.",
                    "default": "join",
                },
            },
            "required": ["id"],
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "full-text-search",
        "description": "Search artworks whose metadata contains mention of the query term. Pagination supported with page. Optional source selects artbench/wikidata/join.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "The term to search for."},
                "limit": {
                    "type": "number",
                    "description": "Results per page.",
                    "default": 10,
                },
                "page": {"type": "number", "description": "Page number.", "default": 1},
                "source": {
                    "type": "string",
                    "enum": ["artbench", "wikidata", "join"],
                    "description": "Which backend to query.",
                    "default": "join",
                },
            },
            "required": ["query"],
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "search-for-artist",
        "description": "Search for artists by name. Optional source selects wikidata/artbench/join.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "The name of the artist to search for.",
                },
                "limit": {
                    "type": "number",
                    "description": "Results per page.",
                    "default": 10,
                },
                "page": {"type": "number", "description": "Page number.", "default": 1},
                "source": {
                    "type": "string",
                    "enum": ["artbench", "wikidata", "join"],
                    "description": "Which backend to query.",
                    "default": "wikidata",
                },
            },
            "required": ["name"],
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "get-artwork-by-artist",
        "description": "List artworks by artist id. Pagination supported with page. Optional source selects artbench/wikidata/join.",
        "parameters": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "description": "Artist identifier (artist_string for artbench, QID for wikidata/join).",
                },
                "limit": {
                    "type": "number",
                    "description": "Results per page.",
                    "default": 10,
                },
                "page": {"type": "number", "description": "Page number.", "default": 1},
                "source": {
                    "type": "string",
                    "enum": ["artbench", "wikidata", "join"],
                    "description": "Which backend to query.",
                    "default": "join",
                },
            },
            "required": ["id"],
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "search-by-medium",
        "description": "Search artworks by medium/material (wikidata/join only). Pagination supported with page.",
        "parameters": {
            "type": "object",
            "properties": {
                "medium": {
                    "type": "string",
                    "description": "Medium/material label to search for.",
                },
                "limit": {
                    "type": "number",
                    "description": "Results per page.",
                    "default": 10,
                },
                "page": {"type": "number", "description": "Page number.", "default": 1},
                "source": {
                    "type": "string",
                    "enum": ["wikidata", "join"],
                    "description": "Which backend to query.",
                    "default": "join",
                },
            },
            "required": ["medium"],
        },
        "strict": True,
    },
]

for t in OPENAI_TOOLS:
    params = t.get("parameters")
    if isinstance(params, dict) and params.get("type") == "object":
        params.setdefault("additionalProperties", False)
        params["required"] = list((params.get("properties") or {}).keys())

if OPENAI_TOOLS:
    logger.debug(
        "Normalized first tool schema: %s", json.dumps(OPENAI_TOOLS[0], indent=2)
    )


# -----------------------------------------------------------------------------
# Tool implementation helpers
# -----------------------------------------------------------------------------
def _truncate(text: Any, max_len: int) -> str:
    if text is None:
        return ""
    s = str(text)
    if len(s) <= max_len:
        return s
    return s[:max_len] + "..."


def _single_line(text: str) -> str:
    return text.replace("\n", "\\n")


def _normalize_chat_output(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = re.sub(
        r"https?://artbench\.com/api/v2/images/",
        "/api/v2/images/",
        normalized,
    )
    if os.getenv("NOI_CHAT_PLAIN_IMAGES", "") == "1":
        normalized = re.sub(r"!\[[^\]]*\]\(([^)]+)\)", r"Image: \1", normalized)
    return normalized


def _chunk_text(text: str, max_len: int = 500) -> List[str]:
    if text == "":
        return [""]
    return [text[i : i + max_len] for i in range(0, len(text), max_len)]


def _iter_sse_events(chunks: List[str]) -> Iterable[str]:
    for chunk in chunks:
        for line in chunk.split("\n"):
            yield f"data: {line}\n"
        yield "\n"


def _last_message_previews(items: List[Any], count: int = 2) -> List[str]:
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
                previews.append(_single_line(_truncate(preview_text, 200)))
                if len(previews) >= count:
                    break
    return list(reversed(previews))


def _extract_mcp_text(result: Any) -> str:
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


def _estimate_output_size(obj: Any) -> int:
    if obj is None:
        return 0
    if isinstance(obj, str):
        return len(obj)
    if isinstance(obj, bytes):
        return len(obj)
    if isinstance(obj, dict):
        total = 0
        for k, v in obj.items():
            total += _estimate_output_size(k)
            total += _estimate_output_size(v)
        return total
    if isinstance(obj, (list, tuple)):
        return sum(_estimate_output_size(v) for v in obj)
    return len(str(obj))


def _parse_total_from_text(text: str) -> Optional[int]:
    m = re.search(r"Total\s*=\s*(\d+)", text)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            return None
    return None


def _get_item_attr(item: Any, key: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def _paginate(limit: int, page: int) -> Tuple[int, int]:
    lim = max(1, min(int(limit), 100))
    pg = max(1, int(page))
    return (pg - 1) * lim, lim


def _rx(q: str) -> Dict[str, Any]:
    return {"$regex": re.escape(q), "$options": "i"}


def _score_text_match(haystack: str, needle: str) -> float:
    h = (haystack or "").lower()
    n = (needle or "").lower().strip()
    if not h or not n:
        return 0.0
    if h == n:
        return 1000.0
    if h.startswith(n):
        return 250.0
    if n in h:
        return 100.0 + 50.0 * (len(n) / max(1, len(h)))
    return 1.0


def _infer_title_from_filename(filename: Optional[str]) -> str:
    if not filename:
        return ""
    stem = Path(filename).stem
    parts = stem.split("_", 1)
    if len(parts) == 2:
        stem = parts[1]
    return stem.replace("-", " ").strip()


def _image_url(artwork_key: str) -> str:
    # Prefer relative URL so it works behind reverse proxies too.
    return f"/api/v2/images/{artwork_key}"


def _mcp_error(msg: str) -> Dict[str, Any]:
    return {"isError": True, "content": [{"type": "text", "text": msg}]}


def _mcp_text(text: str) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


def _format_list(results: List[Dict[str, Any]], page_info: Dict[str, Any]) -> str:
    lines: List[str] = []
    for i, r in enumerate(results, start=1):
        lines.append(f"{i}. Title: {r.get('Title', '')}")
        if "Artwork ID" in r:
            lines.append(f"   Artwork ID: {r.get('Artwork ID', '')}")
        if "Artist ID" in r:
            lines.append(f"   Artist ID: {r.get('Artist ID', '')}")
        if "Thumbnail alt text" in r and r.get("Thumbnail alt text"):
            lines.append(f"   Thumbnail alt text: {r.get('Thumbnail alt text', '')}")
        if "Score" in r:
            lines.append(f"   Score: {r.get('Score', '')}")
        if r.get("Image URL"):
            lines.append(f"   Image URL: {r.get('Image URL')}")
    lines.append(
        f"Pagination Info: Total={page_info.get('Total')} | "
        f"Total Pages={page_info.get('Total Pages')} | "
        f"Current Page={page_info.get('Current Page')}"
    )
    return "\n".join(lines)


def _read_image_base64(
    rel_path: str, image_root: Optional[str]
) -> Optional[tuple[str, str]]:
    img_path = _resolve_image_path(rel_path, image_root)
    if img_path is None or not img_path.exists():
        return None

    max_bytes = int(os.getenv("NOI_MCP_MAX_B64_BYTES", "6000000"))  # ~6MB
    data = img_path.read_bytes()
    if len(data) > max_bytes:
        return None

    ext = img_path.suffix.lower()
    mime = (
        "image/jpeg"
        if ext in [".jpg", ".jpeg"]
        else ("image/png" if ext == ".png" else "application/octet-stream")
    )
    return (base64.b64encode(data).decode("ascii"), mime)


# -----------------------------------------------------------------------------
# Tool functions (names in dispatch map)
# -----------------------------------------------------------------------------
def tool_search_by_title(
    *, title: str, limit: int = 10, page: int = 1, source: Source = "join"
) -> Dict[str, Any]:
    try:
        skip, lim = _paginate(limit, page)

        if source == "artbench":
            artbench = get_artbench_points()
            q = {"filename": _rx(title)}
            total = artbench.count_documents(q)
            cur = (
                artbench.find(
                    q,
                    projection={
                        "_id": 0,
                        "artwork_key": 1,
                        "filename": 1,
                        "meta.alt_text": 1,
                    },
                )
                .skip(skip)
                .limit(lim * 5)
            )

            rows: List[Dict[str, Any]] = []
            for d in cur:
                ak = d.get("artwork_key")
                if not ak:
                    continue
                fn = d.get("filename") or ""
                t = _infer_title_from_filename(fn) or fn or ak
                alt = (d.get("meta") or {}).get("alt_text") or ""
                s = _score_text_match(t, title)
                rows.append(
                    {
                        "Title": t,
                        "Artwork ID": ak,
                        "Thumbnail alt text": alt,
                        "Score": float(s),
                        "Image URL": _image_url(ak),
                    }
                )
            rows.sort(key=lambda x: x["Score"], reverse=True)
            rows = rows[:lim]

            total_pages = max(1, (total + lim - 1) // lim)
            return _mcp_text(
                _format_list(
                    rows,
                    {"Total": total, "Total Pages": total_pages, "Current Page": page},
                )
            )

        # wikidata / join
        artwork_entities = get_artwork_entities()
        q = {
            "$or": [{"profile.label": _rx(title)}, {"profile.description": _rx(title)}]
        }
        total = artwork_entities.count_documents(q)
        cur = (
            artwork_entities.find(
                q,
                projection={
                    "_id": 1,
                    "profile.label": 1,
                    "profile.description": 1,
                    "artwork_key": 1,
                },
            )
            .skip(skip)
            .limit(lim * 5)
        )

        rows = []
        for d in cur:
            qid = str(d.get("_id"))
            label = ((d.get("profile") or {}).get("label")) or ""
            desc = ((d.get("profile") or {}).get("description")) or ""
            s = max(_score_text_match(label, title), _score_text_match(desc, title))
            ak = d.get("artwork_key") or ""
            rows.append(
                {
                    "Title": label,
                    "Artwork ID": qid,
                    "Thumbnail alt text": "",
                    "Score": float(s),
                    "Image URL": _image_url(ak) if (source == "join" and ak) else "",
                }
            )
        rows.sort(key=lambda x: x["Score"], reverse=True)
        rows = rows[:lim]

        total_pages = max(1, (total + lim - 1) // lim)
        return _mcp_text(
            _format_list(
                rows, {"Total": total, "Total Pages": total_pages, "Current Page": page}
            )
        )
    except Exception as e:
        return _mcp_error(f"Error in search-by-title: {e}")


def tool_get_artwork_by_id(
    *, id: str, includeImage: bool = True, source: Source = "join"
) -> Dict[str, Any]:
    try:
        if source == "artbench":
            artbench = get_artbench_points()
            artwork_key = unquote(id)
            doc = artbench.find_one(
                {"artwork_key": artwork_key}, projection={"_id": 0, "embedding.vec": 0}
            )
            if not doc:
                return _mcp_error("Artwork not found in artbench_points.")

            filename = doc.get("filename")
            title = _infer_title_from_filename(filename) or filename or artwork_key
            meta = doc.get("meta") or {}

            text_lines = [
                f"Title: {title}",
                f"Artwork ID: {artwork_key}",
                f"Artist: {doc.get('artist_string') or ''}",
                f"Class Name: {doc.get('class_name') or ''}",
                f"Dataset: {doc.get('dataset') or ''}",
                f"Split: {doc.get('split_folder') or ''}",
                f"Thumbnail alt text: {meta.get('alt_text') or ''}",
                f"Image URL: {_image_url(artwork_key)}",
            ]

            out: Dict[str, Any] = {
                "content": [{"type": "text", "text": "\n".join(text_lines)}]
            }
            if includeImage and doc.get("rel_path"):
                b64 = _read_image_base64(doc["rel_path"], doc.get("image_root"))
                if b64:
                    data, mime = b64
                    out["content"].append(
                        {"type": "image", "data": data, "mimeType": mime}
                    )
            return out

        # wikidata/join
        artwork_entities = get_artwork_entities()
        qid = unquote(id)
        wd = artwork_entities.find_one({"_id": qid}, projection={"_id": 0})
        if not wd:
            return _mcp_error("Wikidata artwork not found in artwork_entities.")

        profile = wd.get("profile") or {}
        ak = wd.get("artwork_key") or ""

        text_lines = [
            f"Artwork ID: {qid}",
            f"Title: {profile.get('label') or ''}",
            f"Description: {profile.get('description') or ''}",
            f"Inception: {profile.get('inception') or []}",
            f"Creator Labels: {profile.get('creator_labels') or []}",
            f"Material Labels: {profile.get('material_labels') or []}",
            f"Collection Labels: {profile.get('collection_labels') or []}",
            f"Location Labels: {profile.get('location_labels') or []}",
            f"Country Labels: {profile.get('country_labels') or []}",
        ]
        if source == "join" and ak:
            text_lines.append(f"Image URL: {_image_url(ak)}")

        return _mcp_text("\n".join(text_lines))
    except Exception as e:
        return _mcp_error(f"Error in get-artwork-by-id: {e}")


def tool_full_text_search(
    *, query: str, limit: int = 10, page: int = 1, source: Source = "join"
) -> Dict[str, Any]:
    try:
        skip, lim = _paginate(limit, page)

        if source == "artbench":
            artbench = get_artbench_points()
            qrx = _rx(query)
            q = {
                "$or": [
                    {"filename": qrx},
                    {"class_name": qrx},
                    {"artist_string": qrx},
                    {"meta.artist": qrx},
                ]
            }
            total = artbench.count_documents(q)
            cur = (
                artbench.find(
                    q,
                    projection={
                        "_id": 0,
                        "artwork_key": 1,
                        "filename": 1,
                        "meta.alt_text": 1,
                        "artist_string": 1,
                    },
                )
                .skip(skip)
                .limit(lim * 5)
            )

            rows: List[Dict[str, Any]] = []
            for d in cur:
                ak = d.get("artwork_key")
                if not ak:
                    continue
                fn = d.get("filename") or ""
                artist = d.get("artist_string") or ""
                t = _infer_title_from_filename(fn) or fn or ak
                alt = (d.get("meta") or {}).get("alt_text") or ""
                s = max(
                    _score_text_match(t, query),
                    _score_text_match(artist, query),
                    _score_text_match(fn, query),
                )
                rows.append(
                    {
                        "Title": t,
                        "Artwork ID": ak,
                        "Thumbnail alt text": alt,
                        "Score": float(s),
                        "Image URL": _image_url(ak),
                    }
                )
            rows.sort(key=lambda x: x["Score"], reverse=True)
            rows = rows[:lim]

            total_pages = max(1, (total + lim - 1) // lim)
            return _mcp_text(
                _format_list(
                    rows,
                    {"Total": total, "Total Pages": total_pages, "Current Page": page},
                )
            )

        # wikidata/join
        artwork_entities = get_artwork_entities()
        q = {
            "$or": [{"profile.label": _rx(query)}, {"profile.description": _rx(query)}]
        }
        total = artwork_entities.count_documents(q)
        cur = (
            artwork_entities.find(
                q,
                projection={
                    "_id": 1,
                    "profile.label": 1,
                    "profile.description": 1,
                    "artwork_key": 1,
                },
            )
            .skip(skip)
            .limit(lim * 5)
        )

        rows: List[Dict[str, Any]] = []
        for d in cur:
            qid = str(d.get("_id"))
            label = ((d.get("profile") or {}).get("label")) or ""
            desc = ((d.get("profile") or {}).get("description")) or ""
            s = max(_score_text_match(label, query), _score_text_match(desc, query))
            ak = d.get("artwork_key") or ""
            rows.append(
                {
                    "Title": label,
                    "Artwork ID": qid,
                    "Thumbnail alt text": "",
                    "Score": float(s),
                    "Image URL": _image_url(ak) if (source == "join" and ak) else "",
                }
            )
        rows.sort(key=lambda x: x["Score"], reverse=True)
        rows = rows[:lim]

        total_pages = max(1, (total + lim - 1) // lim)
        return _mcp_text(
            _format_list(
                rows, {"Total": total, "Total Pages": total_pages, "Current Page": page}
            )
        )
    except Exception as e:
        return _mcp_error(f"Error in full-text-search: {e}")


def tool_search_for_artist(
    *, name: str, limit: int = 10, page: int = 1, source: Source = "wikidata"
) -> Dict[str, Any]:
    try:
        skip, lim = _paginate(limit, page)

        if source == "artbench":
            artbench = get_artbench_points()
            cur = artbench.aggregate(
                [
                    {"$match": {"artist_string": _rx(name)}},
                    {"$group": {"_id": "$artist_string", "count": {"$sum": 1}}},
                    {"$sort": {"count": -1}},
                    {"$skip": skip},
                    {"$limit": lim},
                ]
            )
            rows = [
                {"Title": d["_id"], "Artist ID": d["_id"], "Score": float(d["count"])}
                for d in cur
            ]
            total = len(rows)
            total_pages = max(1, (total + lim - 1) // lim)
            return _mcp_text(
                _format_list(
                    rows,
                    {"Total": total, "Total Pages": total_pages, "Current Page": page},
                )
            )

        entities = get_entities()
        q = {"type": "artist", "label": _rx(name)}
        # For wikidata entities, we don't have a clean total without another count; do it anyway for stability.
        total = entities.count_documents(q)
        cur = (
            entities.find(q, projection={"_id": 1, "label": 1})
            .skip(skip)
            .limit(lim * 5)
        )

        rows = []
        for d in cur:
            lbl = d.get("label") or ""
            rows.append(
                {
                    "Title": lbl,
                    "Artist ID": str(d.get("_id")),
                    "Score": float(_score_text_match(lbl, name)),
                }
            )
        rows.sort(key=lambda x: x["Score"], reverse=True)
        rows = rows[:lim]

        total_pages = max(1, (total + lim - 1) // lim)
        return _mcp_text(
            _format_list(
                rows, {"Total": total, "Total Pages": total_pages, "Current Page": page}
            )
        )
    except Exception as e:
        return _mcp_error(f"Error in search-for-artist: {e}")


def tool_get_artwork_by_artist(
    *, id: str, limit: int = 10, page: int = 1, source: Source = "join"
) -> Dict[str, Any]:
    try:
        skip, lim = _paginate(limit, page)

        if source == "artbench":
            artbench = get_artbench_points()
            q = {"artist_string": id}
            total = artbench.count_documents(q)
            cur = (
                artbench.find(
                    q,
                    projection={
                        "_id": 0,
                        "artwork_key": 1,
                        "filename": 1,
                        "meta.alt_text": 1,
                    },
                )
                .skip(skip)
                .limit(lim)
            )

            rows: List[Dict[str, Any]] = []
            for d in cur:
                ak = d.get("artwork_key")
                if not ak:
                    continue
                fn = d.get("filename") or ""
                t = _infer_title_from_filename(fn) or fn or ak
                alt = (d.get("meta") or {}).get("alt_text") or ""
                rows.append(
                    {
                        "Title": t,
                        "Artwork ID": ak,
                        "Thumbnail alt text": alt,
                        "Score": 1.0,
                        "Image URL": _image_url(ak),
                    }
                )
            total_pages = max(1, (total + lim - 1) // lim)
            return _mcp_text(
                _format_list(
                    rows,
                    {"Total": total, "Total Pages": total_pages, "Current Page": page},
                )
            )

        # wikidata/join: creator edges (artwork_edges relation="creator", dst_id=artist_qid)
        artwork_edges = get_artwork_edges()
        artwork_entities = get_artwork_entities()

        artist_qid = unquote(id)
        edge_cur = artwork_edges.find(
            {"relation": "creator", "dst_id": artist_qid},
            projection={"_id": 0, "src_id": 1},
        )
        src_ids = [e["src_id"] for e in edge_cur if e.get("src_id")]

        total = len(src_ids)
        page_src = src_ids[skip : skip + lim]
        docs = list(
            artwork_entities.find(
                {"_id": {"$in": page_src}},
                projection={"_id": 1, "profile.label": 1, "artwork_key": 1},
            )
        )
        by_id = {str(d["_id"]): d for d in docs}

        rows: List[Dict[str, Any]] = []
        for qid in page_src:
            d = by_id.get(qid, {})
            label = ((d.get("profile") or {}).get("label")) or ""
            ak = d.get("artwork_key") or ""
            rows.append(
                {
                    "Title": label,
                    "Artwork ID": qid,
                    "Thumbnail alt text": "",
                    "Score": 1.0,
                    "Image URL": _image_url(ak) if (source == "join" and ak) else "",
                }
            )

        total_pages = max(1, (total + lim - 1) // lim)
        return _mcp_text(
            _format_list(
                rows, {"Total": total, "Total Pages": total_pages, "Current Page": page}
            )
        )
    except Exception as e:
        return _mcp_error(f"Error in get-artwork-by-artist: {e}")


def tool_search_by_medium(
    *,
    medium: str,
    limit: int = 10,
    page: int = 1,
    source: Literal["wikidata", "join"] = "join",
) -> Dict[str, Any]:
    try:
        skip, lim = _paginate(limit, page)
        artwork_entities = get_artwork_entities()

        q = {"profile.material_labels": _rx(medium)}
        total = artwork_entities.count_documents(q)
        cur = (
            artwork_entities.find(
                q,
                projection={
                    "_id": 1,
                    "profile.label": 1,
                    "profile.material_labels": 1,
                    "artwork_key": 1,
                },
            )
            .skip(skip)
            .limit(lim * 5)
        )

        rows: List[Dict[str, Any]] = []
        for d in cur:
            qid = str(d.get("_id"))
            label = ((d.get("profile") or {}).get("label")) or ""
            mats = (d.get("profile") or {}).get("material_labels") or []
            s = _score_text_match(" ".join(mats), medium)
            ak = d.get("artwork_key") or ""
            rows.append(
                {
                    "Title": label,
                    "Artwork ID": qid,
                    "Thumbnail alt text": "",
                    "Score": float(s),
                    "Image URL": _image_url(ak) if (source == "join" and ak) else "",
                }
            )

        rows.sort(key=lambda x: x["Score"], reverse=True)
        rows = rows[:lim]

        total_pages = max(1, (total + lim - 1) // lim)
        return _mcp_text(
            _format_list(
                rows, {"Total": total, "Total Pages": total_pages, "Current Page": page}
            )
        )
    except Exception as e:
        return _mcp_error(f"Error in search-by-medium: {e}")


TOOL_DISPATCH = {
    "search-by-title": tool_search_by_title,
    "get-artwork-by-id": tool_get_artwork_by_id,
    "full-text-search": tool_full_text_search,
    "search-for-artist": tool_search_for_artist,
    "get-artwork-by-artist": tool_get_artwork_by_artist,
    "search-by-medium": tool_search_by_medium,
}


# -----------------------------------------------------------------------------
# Existing chat endpoint (NO TOOLS) - unchanged
# -----------------------------------------------------------------------------
@router.get("/stream")
def chat_stream(
    body: str | None = Query(default=None),
    text: str | None = Query(default=None),
    role: str | None = Query(default=None),
):
    def gen():
        if role == "greeter":
            yield "data: Hello! I'm the NOI copilot.\n\n"
            yield "data: Ask me about Network of Impressionism workflows.\n\n"
            yield "data: [DONE]\n\n"
            return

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

        resp = client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL_PLAIN", "gpt-4o-mini"),
            messages=messages,
            temperature=0.3,
        )
        full = resp.choices[0].message.content or ""
        chunks = _chunk_text(full, 500)
        for event in _iter_sse_events(chunks):
            yield event
        yield "data: [DONE]\n\n"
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


# -----------------------------------------------------------------------------
# NEW parallel chat endpoint (WITH MCP-style tools)
# -----------------------------------------------------------------------------
@router.get("/stream_mcp")
def chat_stream_mcp(
    body: str | None = Query(default=None),
    text: str | None = Query(default=None),
    role: str | None = Query(default=None),
):
    def gen():
        cid = uuid.uuid4().hex[:8]
        debug_traces = os.getenv("NOI_CHAT_DEBUG_TRACES", "") == "1"

        def _log(level: int, msg: str, *args: Any) -> None:
            logger.log(level, "[cid=%s] " + msg, cid, *args)

        if role == "greeter":
            yield "data: Hello! I'm the NOI copilot (tool-enabled).\n\n"
            yield "data: I can search ArtBench/Wikidata/Joins via tools.\n\n"
            yield "data: [DONE]\n\n"
            return

        if body:
            payload = json.loads(body)
            messages = payload.get("messages", [])
        elif text:
            messages = [
                {
                    "role": "system",
                    "content": "You are a helpful NOI copilot. Use tools to look up concrete artworks/artists when needed. When you call a tool that returns a list, you must quote the returned list verbatim in your final answer, then add a short explanation",
                },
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

        model = os.getenv("OPENAI_MODEL_MCP", "gpt-4o-mini")
        temperature = float(os.getenv("OPENAI_TEMP_MCP", "0.3"))
        max_iters = int(os.getenv("OPENAI_MCP_MAX_ITERS", "8"))

        last_user = ""
        for msg in reversed(messages):
            if isinstance(msg, dict) and msg.get("role") == "user":
                content = msg.get("content")
                if isinstance(content, str):
                    last_user = content
                break
        _log(
            logging.INFO,
            "Inbound request model=%s temperature=%s max_iters=%s messages=%s last_user=%s",
            model,
            temperature,
            max_iters,
            len(messages),
            _single_line(_truncate(last_user, 200)) if last_user else "<none>",
        )

        # Responses API tool loop
        input_list: List[Any] = list(messages)

        last_msgs = _last_message_previews(input_list, 2)
        _log(
            logging.INFO,
            "OpenAI call idx=%s input_items=%s last_messages=%s",
            0,
            len(input_list),
            " | ".join(last_msgs) if last_msgs else "<none>",
        )
        try:
            resp = client.responses.create(
                model=model,
                tools=OPENAI_TOOLS,
                input=input_list,
                temperature=temperature,
            )
        except BadRequestError as e:
            logger.exception("[cid=%s] OpenAI BadRequestError in responses.create", cid)
            # Print the first tool schema to confirm what was sent
            logger.error(
                "[cid=%s] First tool schema sent: %s",
                cid,
                json.dumps(OPENAI_TOOLS[0], indent=2),
            )
            # Re-raise or yield an SSE error chunk:
            yield f"data: [error] OpenAI tool schema error: {e}\n\n"
            yield "data: [DONE]\n\n"
            return

        resp_id = getattr(resp, "id", None)
        output_items = getattr(resp, "output", []) or []
        _log(
            logging.INFO,
            "OpenAI response idx=%s resp_id=%s output_items=%s",
            0,
            resp_id,
            len(output_items),
        )
        for i, item in enumerate(output_items):
            item_type = _get_item_attr(item, "type")
            if item_type == "function_call":
                name = _get_item_attr(item, "name")
                args = _get_item_attr(item, "arguments") or ""
                _log(
                    logging.INFO,
                    "OpenAI output item[%s] type=%s name=%s args=%s",
                    i,
                    item_type,
                    name,
                    _single_line(_truncate(args, 200)),
                )
            else:
                _log(
                    logging.INFO,
                    "OpenAI output item[%s] type=%s",
                    i,
                    item_type,
                )
        output_text = getattr(resp, "output_text", "") or ""
        _log(
            logging.INFO,
            "OpenAI output_text len=%s preview=%s",
            len(output_text),
            _single_line(_truncate(output_text, 200)),
        )

        input_list += resp.output

        it = 0
        termination_reason: Optional[str] = None
        tool_call_count = 0
        tool_zero_results = 0
        tool_nonzero_results = 0
        while it < max_iters:
            it += 1
            calls = [
                item
                for item in resp.output
                if getattr(item, "type", None) == "function_call"
            ]
            if not calls:
                termination_reason = "no function_call items"
                break

            for call in calls:
                tool_call_count += 1
                name = call.name
                raw_args = call.arguments or "{}"
                try:
                    args = json.loads(raw_args)
                except Exception:
                    args = {}
                    _log(
                        logging.WARNING,
                        "Tool args parse failed name=%s raw_args=%s",
                        name,
                        _single_line(_truncate(raw_args, 200)),
                    )

                _log(
                    logging.INFO,
                    "Tool call name=%s args=%s",
                    name,
                    _single_line(
                        _truncate(json.dumps(args, ensure_ascii=True, default=str), 300)
                    ),
                )
                if debug_traces:
                    args_preview = _single_line(
                        _truncate(json.dumps(args, ensure_ascii=True, default=str), 300)
                    )
                    yield f"data: [tool_call] name={name} args={args_preview}\n\n"

                started = perf_counter()
                fn = TOOL_DISPATCH.get(name)
                if fn is None:
                    result = _mcp_error(f"Unknown tool: {name}")
                else:
                    try:
                        result = fn(**args)
                        elapsed_ms = (perf_counter() - started) * 1000.0
                    except Exception as e:
                        result = _mcp_error(f"Tool execution error in {name}: {e}")
                        elapsed_ms = (perf_counter() - started) * 1000.0
                if fn is None:
                    elapsed_ms = (perf_counter() - started) * 1000.0

                mcp_text = _extract_mcp_text(result)
                total = _parse_total_from_text(mcp_text) if mcp_text else None
                if total is not None:
                    if total == 0:
                        tool_zero_results += 1
                    elif total > 0:
                        tool_nonzero_results += 1
                preview_source = (
                    mcp_text
                    if mcp_text
                    else json.dumps(result, ensure_ascii=True, default=str)
                )
                preview = _single_line(_truncate(preview_source, 400))
                output_size = _estimate_output_size(result)
                _log(
                    logging.INFO,
                    "Tool result name=%s elapsed_ms=%.2f output_size=%s total=%s preview=%s",
                    name,
                    elapsed_ms,
                    output_size,
                    total if total is not None else "<n/a>",
                    preview,
                )
                if debug_traces:
                    yield f"data: [tool_output] preview={preview}\n\n"

                input_list.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": json.dumps(result),
                    }
                )

            try:
                last_msgs = _last_message_previews(input_list, 2)
                _log(
                    logging.INFO,
                    "OpenAI call idx=%s input_items=%s last_messages=%s",
                    it,
                    len(input_list),
                    " | ".join(last_msgs) if last_msgs else "<none>",
                )
                resp = client.responses.create(
                    model=model,
                    tools=OPENAI_TOOLS,
                    input=input_list,
                    temperature=temperature,
                )
            except BadRequestError as e:
                logger.exception(
                    "[cid=%s] OpenAI BadRequestError in responses.create", cid
                )
                # Print the first tool schema to confirm what was sent
                logger.error(
                    "[cid=%s] First tool schema sent: %s",
                    cid,
                    json.dumps(OPENAI_TOOLS[0], indent=2),
                )
                # Re-raise or yield an SSE error chunk:
                yield f"data: [error] OpenAI tool schema error: {e}\n\n"
                yield "data: [DONE]\n\n"
                return

            resp_id = getattr(resp, "id", None)
            output_items = getattr(resp, "output", []) or []
            _log(
                logging.INFO,
                "OpenAI response idx=%s resp_id=%s output_items=%s",
                it,
                resp_id,
                len(output_items),
            )
            for i, item in enumerate(output_items):
                item_type = _get_item_attr(item, "type")
                if item_type == "function_call":
                    name = _get_item_attr(item, "name")
                    args = _get_item_attr(item, "arguments") or ""
                    _log(
                        logging.INFO,
                        "OpenAI output item[%s] type=%s name=%s args=%s",
                        i,
                        item_type,
                        name,
                        _single_line(_truncate(args, 200)),
                    )
                else:
                    _log(
                        logging.INFO,
                        "OpenAI output item[%s] type=%s",
                        i,
                        item_type,
                    )
            output_text = getattr(resp, "output_text", "") or ""
            _log(
                logging.INFO,
                "OpenAI output_text len=%s preview=%s",
                len(output_text),
                _single_line(_truncate(output_text, 200)),
            )
            input_list += resp.output

        if termination_reason is None:
            if it >= max_iters:
                termination_reason = "max_iters reached"
            else:
                termination_reason = "loop ended"

        # Final assistant text
        out_text = getattr(resp, "output_text", "") or ""
        output_text_empty = not bool(out_text)
        if output_text_empty:
            out_text = "[error] No final assistant output."

        out_text = _normalize_chat_output(out_text)
        chunks = _chunk_text(out_text, 500)

        _log(
            logging.INFO,
            "Termination reason=%s output_text_empty=%s tool_calls=%s tool_zero_results=%s tool_nonzero_results=%s final_output_text_len=%s final_output_preview=%s chunks=%s",
            termination_reason,
            output_text_empty,
            tool_call_count,
            tool_zero_results,
            tool_nonzero_results,
            len(out_text),
            _single_line(_truncate(out_text, 400)),
            len(chunks),
        )
        if output_text_empty:
            _log(logging.WARNING, "Empty output_text from OpenAI response")

        if debug_traces:
            yield f"data: [debug] final_len={len(out_text)}\n\n"
            yield f"data: [debug] chunks={len(chunks)}\n\n"

        for event in _iter_sse_events(chunks):
            yield event
        yield "data: [DONE]\n\n"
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
