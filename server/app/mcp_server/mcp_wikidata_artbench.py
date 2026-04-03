# server/app/routers/mcp_museum.py
from __future__ import annotations

import base64
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException
from mcp.server.fastmcp import FastMCP

from ..core.db import (
    get_artbench_points,
    get_entities,
    get_artwork_entities,
    get_artwork_edges,
)
from ..core.images import _resolve_image_path

Source = Literal["artbench", "wikidata", "join"]


# -----------------------
# Small shared helpers
# -----------------------
def _paginate(limit: int, page: int) -> Tuple[int, int]:
    limit = max(1, min(int(limit), 100))
    page = max(1, int(page))
    return (page - 1) * limit, limit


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


def _public_base_url() -> str:
    # Optional: set NOI_PUBLIC_BASE_URL="http://localhost:8000"
    return os.getenv("NOI_PUBLIC_BASE_URL", "").rstrip("/")


def _image_url(artwork_key: str) -> str:
    path = f"/api/v2/images/{artwork_key}"
    base = _public_base_url()
    return f"{base}{path}" if base else path


def _read_image_base64(rel_path: str, image_root: Optional[str]) -> Optional[str]:
    img_path = _resolve_image_path(rel_path, image_root)
    if img_path is None or not img_path.exists():
        return None
    max_bytes = int(os.getenv("NOI_MCP_MAX_B64_BYTES", "6000000"))  # ~6MB
    data = img_path.read_bytes()
    if len(data) > max_bytes:
        return None
    return base64.b64encode(data).decode("ascii")


def _mcp_text(text: str) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


def _format_list(results: List[Dict[str, Any]], page_info: Dict[str, Any]) -> str:
    lines: List[str] = []
    for i, r in enumerate(results, start=1):
        lines.append(f"{i}. Title: {r.get('Title', '')}")
        if "Artwork ID" in r:
            lines.append(f"   Artwork ID: {r.get('Artwork ID', '')}")
        if "Artwork QID" in r:
            lines.append(f"   Artwork QID: {r.get('Artwork QID', '')}")
        if "Artist ID" in r:
            lines.append(f"   Artist ID: {r.get('Artist ID', '')}")
        if "Thumbnail alt text" in r:
            lines.append(f"   Thumbnail alt text: {r.get('Thumbnail alt text', '')}")
        if "Score" in r:
            lines.append(f"   Score: {r.get('Score', '')}")
        if r.get("image_url"):
            lines.append(f"   Image URL: {r.get('image_url')}")
    lines.append(
        f"Pagination Info: Total={page_info.get('Total')} | "
        f"Total Pages={page_info.get('Total Pages')} | "
        f"Current Page={page_info.get('Current Page')}"
    )
    return "\n".join(lines)


# -----------------------
# MCP tool server
# -----------------------
mcp = FastMCP("NOI Museum MCP")
router = APIRouter()


# server/app/routers/mcp_museum.py


@router.post("/mcp-call/{tool_name}")
async def mcp_call(tool_name: str, body: dict):
    tool_name = tool_name.replace("-", "_")
    return await mcp.call_tool(tool_name, body)


@router.get("/mcp-tools")
def mcp_tools():
    # Lightweight discovery endpoint for debugging
    return {
        "tools": [
            "search-by-title",
            "get-artwork-by-id",
            "full-text-search",
            "search-for-artist",
            "get-artwork-by-artist",
            "search-by-medium",
        ],
        "sources": ["artbench", "wikidata", "join"],
    }


# -----------------------
# Tool 1) search-by-title
# -----------------------
@mcp.tool()
def search_by_title(
    title: str,
    limit: int = 10,
    page: int = 1,
    source: Source = "artbench",
):
    """
    Search for artworks by title-like fields.
    source:
      - artbench: filename/title inferred from ArtBench
      - wikidata: uses artwork_entities.profile.label/description (best-effort)
      - join: same as wikidata, but adds image_url when artwork_key is present
    """
    skip, limit = _paginate(limit, page)

    if source == "artbench":
        artbench = get_artbench_points()
        cur = artbench.find(
            {"filename": _rx(title)},
            projection={"_id": 0, "artwork_key": 1, "filename": 1, "meta.alt_text": 1},
        ).limit(skip + limit * 10)

        scored: List[Dict[str, Any]] = []
        seen = set()
        for d in cur:
            ak = d.get("artwork_key")
            if not ak or ak in seen:
                continue
            seen.add(ak)
            fn = d.get("filename") or ""
            t = _infer_title_from_filename(fn) or fn or ak
            alt = (d.get("meta") or {}).get("alt_text") or ""
            scored.append(
                {
                    "Title": t,
                    "Artwork ID": ak,
                    "Thumbnail alt text": alt,
                    "Score": float(_score_text_match(t, title)),
                    "image_url": _image_url(ak),
                }
            )

        scored.sort(key=lambda x: x["Score"], reverse=True)
        total = len(scored)
        total_pages = max(1, (total + limit - 1) // limit)
        items = scored[skip : skip + limit]
        return _mcp_text(
            _format_list(
                items,
                {"Total": total, "Total Pages": total_pages, "Current Page": page},
            )
        )

    # wikidata / join
    artwork_entities = get_artwork_entities()
    cur = artwork_entities.find(
        {"$or": [{"profile.label": _rx(title)}, {"profile.description": _rx(title)}]},
        projection={
            "_id": 1,
            "profile.label": 1,
            "profile.description": 1,
            "artwork_key": 1,
        },
    ).limit(skip + limit * 10)

    rows: List[Dict[str, Any]] = []
    for d in cur:
        qid = str(d.get("_id"))
        label = ((d.get("profile") or {}).get("label")) or ""
        desc = ((d.get("profile") or {}).get("description")) or ""
        s = max(_score_text_match(label, title), _score_text_match(desc, title))
        ak = d.get("artwork_key") or ""
        rows.append(
            {
                "Title": label,
                "Artwork QID": qid,
                "Artwork ID": qid,  # keep stable label for downstream prompts
                "Score": float(s),
                "artwork_key": ak,
                "image_url": _image_url(ak) if (source == "join" and ak) else "",
            }
        )

    rows.sort(key=lambda x: x["Score"], reverse=True)
    total = len(rows)
    total_pages = max(1, (total + limit - 1) // limit)
    items = rows[skip : skip + limit]
    return _mcp_text(
        _format_list(
            items, {"Total": total, "Total Pages": total_pages, "Current Page": page}
        )
    )


# -----------------------
# Tool 2) get-artwork-by-id
# -----------------------
@mcp.tool()
def get_artwork_by_id(
    id: str,
    includeImage: bool = True,
    source: Source = "join",
):
    """
    Get a single artwork.
    - artbench: id is artwork_key
    - wikidata/join: id is artwork QID (Artwork ID from search results)
    """
    if source == "artbench":
        artbench = get_artbench_points()
        artwork_key = unquote(id)
        doc = artbench.find_one(
            {"artwork_key": artwork_key}, projection={"_id": 0, "embedding.vec": 0}
        )
        if not doc:
            raise HTTPException(
                status_code=404, detail="Artwork not found in artbench_points."
            )

        filename = doc.get("filename")
        title = _infer_title_from_filename(filename) or filename or artwork_key
        meta = doc.get("meta") or {}

        out: Dict[str, Any] = {
            "Title": title,
            "Artwork ID": artwork_key,
            "Artist": doc.get("artist_string") or "",
            "Class Name": doc.get("class_name") or "",
            "Dataset": doc.get("dataset") or "",
            "Split": doc.get("split_folder") or "",
            "Thumbnail alt text": meta.get("alt_text") or "",
            "Image URL": _image_url(artwork_key),
        }
        if includeImage and doc.get("rel_path"):
            out["image_base64"] = _read_image_base64(
                doc["rel_path"], doc.get("image_root")
            )
        return _mcp_text("\n".join([f"{k}: {v}" for k, v in out.items()]))

    # wikidata/join
    artwork_entities = get_artwork_entities()
    qid = unquote(id)
    wd = artwork_entities.find_one({"_id": qid}, projection={"_id": 0})
    if not wd:
        raise HTTPException(
            status_code=404, detail="Wikidata artwork not found in artwork_entities."
        )

    profile = wd.get("profile") or {}
    ak = wd.get("artwork_key") or ""
    out = {
        "Artwork ID": qid,
        "Artwork QID": qid,
        "Title": profile.get("label") or "",
        "Description": profile.get("description") or "",
        "Inception": profile.get("inception") or [],
        "Creator Labels": profile.get("creator_labels") or [],
        "Material Labels": profile.get("material_labels") or [],
        "Collection Labels": profile.get("collection_labels") or [],
        "Location Labels": profile.get("location_labels") or [],
        "Country Labels": profile.get("country_labels") or [],
        "artwork_key": ak,
        "Image URL": _image_url(ak) if (source == "join" and ak) else "",
    }
    return _mcp_text("\n".join([f"{k}: {v}" for k, v in out.items()]))


# -----------------------
# Tool 3) full-text-search
# -----------------------
@mcp.tool()
def full_text_search(
    query: str,
    limit: int = 10,
    page: int = 1,
    source: Source = "join",
):
    """Full-text-ish search across the selected source."""
    skip, limit = _paginate(limit, page)

    if source == "artbench":
        artbench = get_artbench_points()
        qrx = _rx(query)
        cur = artbench.find(
            {
                "$or": [
                    {"filename": qrx},
                    {"class_name": qrx},
                    {"artist_string": qrx},
                    {"meta.artist": qrx},
                ]
            },
            projection={
                "_id": 0,
                "artwork_key": 1,
                "filename": 1,
                "meta.alt_text": 1,
                "artist_string": 1,
            },
        ).limit(skip + limit * 10)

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
                    "image_url": _image_url(ak),
                }
            )

        rows.sort(key=lambda x: x["Score"], reverse=True)
        total = len(rows)
        total_pages = max(1, (total + limit - 1) // limit)
        items = rows[skip : skip + limit]
        return _mcp_text(
            _format_list(
                items,
                {"Total": total, "Total Pages": total_pages, "Current Page": page},
            )
        )

    # wikidata/join
    artwork_entities = get_artwork_entities()
    cur = artwork_entities.find(
        {"$or": [{"profile.label": _rx(query)}, {"profile.description": _rx(query)}]},
        projection={
            "_id": 1,
            "profile.label": 1,
            "profile.description": 1,
            "artwork_key": 1,
        },
    ).limit(skip + limit * 10)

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
                "Artwork ID": qid,  # stable
                "Artwork QID": qid,
                "Description": desc,
                "Score": float(s),
                "artwork_key": ak,
                "image_url": _image_url(ak) if (source == "join" and ak) else "",
            }
        )

    rows.sort(key=lambda x: x["Score"], reverse=True)
    total = len(rows)
    total_pages = max(1, (total + limit - 1) // limit)
    items = rows[skip : skip + limit]
    return _mcp_text(
        _format_list(
            items, {"Total": total, "Total Pages": total_pages, "Current Page": page}
        )
    )


# -----------------------
# Tool 4) search-for-artist
# -----------------------
@mcp.tool()
def search_for_artist(
    name: str,
    limit: int = 10,
    page: int = 1,
    source: Source = "wikidata",
):
    """Artist search. (Wikidata: entities.label; ArtBench: artist_string best-effort)"""
    skip, limit = _paginate(limit, page)

    if source == "artbench":
        artbench = get_artbench_points()
        # Group by artist_string matching regex
        cur = artbench.aggregate(
            [
                {"$match": {"artist_string": _rx(name)}},
                {"$group": {"_id": "$artist_string", "count": {"$sum": 1}}},
                {"$sort": {"count": -1}},
                {"$skip": skip},
                {"$limit": limit},
            ]
        )
        rows = [
            {"Title": d["_id"], "Artist ID": d["_id"], "Score": float(d["count"])}
            for d in cur
        ]
        total = len(rows)
        total_pages = max(1, (total + limit - 1) // limit)
        return _mcp_text(
            _format_list(
                rows, {"Total": total, "Total Pages": total_pages, "Current Page": page}
            )
        )

    entities = get_entities()
    cur = (
        entities.find(
            {"type": "artist", "label": _rx(name)},
            projection={"_id": 1, "label": 1},
        )
        .skip(skip)
        .limit(limit * 10)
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

    total = len(rows)
    total_pages = max(1, (total + limit - 1) // limit)
    items = rows[:limit]
    return _mcp_text(
        _format_list(
            items, {"Total": total, "Total Pages": total_pages, "Current Page": page}
        )
    )


# -----------------------
# Tool 5) get-artwork-by-artist
# -----------------------
@mcp.tool()
def get_artwork_by_artist(
    id: str,
    limit: int = 10,
    page: int = 1,
    source: Source = "join",
):
    """
    Get artworks by artist:
      - wikidata/join: id is artist QID (Artist ID)
      - artbench: id is artist_string slug
    """
    skip, limit = _paginate(limit, page)

    if source == "artbench":
        artbench = get_artbench_points()
        cur = (
            artbench.find(
                {"artist_string": id},
                projection={
                    "_id": 0,
                    "artwork_key": 1,
                    "filename": 1,
                    "meta.alt_text": 1,
                },
            )
            .skip(skip)
            .limit(limit)
        )

        items: List[Dict[str, Any]] = []
        for d in cur:
            ak = d.get("artwork_key")
            if not ak:
                continue
            fn = d.get("filename") or ""
            t = _infer_title_from_filename(fn) or fn or ak
            alt = (d.get("meta") or {}).get("alt_text") or ""
            items.append(
                {
                    "Title": t,
                    "Artwork ID": ak,
                    "Thumbnail alt text": alt,
                    "Score": 1.0,
                    "image_url": _image_url(ak),
                }
            )

        total = artbench.count_documents({"artist_string": id})
        total_pages = max(1, (total + limit - 1) // limit)
        return _mcp_text(
            _format_list(
                items,
                {"Total": total, "Total Pages": total_pages, "Current Page": page},
            )
        )

    # wikidata/join (creator edges)
    artwork_edges = get_artwork_edges()
    artwork_entities = get_artwork_entities()

    edge_cur = artwork_edges.find(
        {"relation": "creator", "dst_id": id}, projection={"_id": 0, "src_id": 1}
    )
    src_ids: List[str] = [e["src_id"] for e in edge_cur if e.get("src_id")]
    total = len(src_ids)
    total_pages = max(1, (total + limit - 1) // limit)

    page_src = src_ids[skip : skip + limit]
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
                "Artwork ID": qid,  # stable
                "Artwork QID": qid,
                "artwork_key": ak,
                "Score": 1.0,
                "image_url": _image_url(ak) if (source == "join" and ak) else "",
            }
        )

    return _mcp_text(
        _format_list(
            rows, {"Total": total, "Total Pages": total_pages, "Current Page": page}
        )
    )


# -----------------------
# Tool 6) search-by-medium
# -----------------------
@mcp.tool()
def search_by_medium(
    medium: str,
    limit: int = 10,
    page: int = 1,
    source: Source = "wikidata",
):
    """Wikidata-only (profile.material_labels)."""
    if source == "artbench":
        return _mcp_text(
            "Not supported for source=artbench (no medium/material fields)."
        )

    skip, limit = _paginate(limit, page)
    artwork_entities = get_artwork_entities()
    cur = artwork_entities.find(
        {"profile.material_labels": _rx(medium)},
        projection={
            "_id": 1,
            "profile.label": 1,
            "profile.material_labels": 1,
            "artwork_key": 1,
        },
    ).limit(skip + limit * 10)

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
                "Artwork QID": qid,
                "Material Labels": mats,
                "Score": float(s),
                "artwork_key": ak,
                "image_url": _image_url(ak) if (source == "join" and ak) else "",
            }
        )

    rows.sort(key=lambda x: x["Score"], reverse=True)
    total = len(rows)
    total_pages = max(1, (total + limit - 1) // limit)
    items = rows[skip : skip + limit]
    return _mcp_text(
        _format_list(
            items, {"Total": total, "Total Pages": total_pages, "Current Page": page}
        )
    )
