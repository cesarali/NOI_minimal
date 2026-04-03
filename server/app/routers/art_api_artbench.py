"""server/app/routers/art_api_artbench.py

ArtBench-only API surface.

Design rule
-----------
These endpoints ONLY touch the `artbench_points` collection. They use
ArtBench-native identifiers:

- artwork id: `artwork_key` (e.g. "artbench10:...jpg")
- artist id: `artist_string` (slug from filename/metadata, e.g. "henri-matisse")

No Wikidata joins happen here (keep it deterministic and predictable).
"""

from __future__ import annotations

import base64
import os
import re
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pymongo.collection import Collection

from ..core.db import get_artbench_points
from ..core.images import build_image_url, _resolve_image_path

router = APIRouter()


# -------------------------
# Helpers
# -------------------------
def _paginate(limit: int, page: int) -> Tuple[int, int]:
    limit = max(1, min(int(limit), 100))
    page = max(1, int(page))
    return (page - 1) * limit, limit


def _rx(q: str) -> Dict[str, Any]:
    return {"$regex": re.escape(q), "$options": "i"}


def _infer_title_from_filename(filename: Optional[str]) -> str:
    if not filename:
        return ""
    stem = Path(filename).stem
    # common pattern: "artist_title-year" -> take everything after first "_"
    parts = stem.split("_", 1)
    if len(parts) == 2:
        stem = parts[1]
    return stem.replace("-", " ").strip()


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


def _read_image_base64(rel_path: str, image_root: Optional[str]) -> Optional[str]:
    img_path = _resolve_image_path(rel_path, image_root)
    if img_path is None or not img_path.exists():
        return None
    max_bytes = int(os.getenv("NOI_MCP_MAX_B64_BYTES", "6000000"))  # ~6MB
    data = img_path.read_bytes()
    if len(data) > max_bytes:
        return None
    return base64.b64encode(data).decode("ascii")


# -------------------------
# 1) Search by title (ArtBench)
# -------------------------
@router.get("/artbench/search-by-title")
def search_by_title(
    request: Request,
    title: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    artbench: Collection = Depends(get_artbench_points),
):
    """Search by substring over filename; display title inferred from filename."""
    skip, limit = _paginate(limit, page)

    cursor = artbench.find(
        {"filename": _rx(title)},
        projection={"_id": 0, "artwork_key": 1, "filename": 1, "meta.alt_text": 1},
    ).limit(skip + limit * 10)

    scored = []
    seen = set()
    for d in cursor:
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
                "image_url": build_image_url(request, ak),
            }
        )

    scored.sort(key=lambda x: x["Score"], reverse=True)

    total = len(scored)
    total_pages = max(1, (total + limit - 1) // limit)
    items = scored[skip : skip + limit]

    return JSONResponse(
        content=jsonable_encoder(
            {
                "Results": items,
                "Pagination Info": {"Total": total, "Total Pages": total_pages, "Current Page": page},
            }
        )
    )


# -------------------------
# 2) Get artwork by id (ArtBench artwork_key)
# -------------------------
@router.get("/artbench/get-artwork-by-id")
def get_artwork_by_id(
    request: Request,
    id: str = Query(..., min_length=1, description="ArtBench artwork_key (e.g. artbench10:...jpg)"),
    includeImage: bool = Query(True),
    artbench: Collection = Depends(get_artbench_points),
):
    artwork_key = unquote(id)

    art_doc = artbench.find_one(
        {"artwork_key": artwork_key},
        projection={"_id": 0, "embedding.vec": 0},
    )
    if not art_doc:
        raise HTTPException(status_code=404, detail="Artwork not found in artbench_points.")

    filename = art_doc.get("filename")
    title = _infer_title_from_filename(filename) or filename or artwork_key
    meta = art_doc.get("meta") or {}

    detail: Dict[str, Any] = {
        "Title": title,
        "Artwork ID": artwork_key,
        "Artist": art_doc.get("artist_string") or (art_doc.get("artist") or {}).get("from_metadata") or "",
        "Class Name": art_doc.get("class_name") or "",
        "Dataset": art_doc.get("dataset") or "",
        "Split": art_doc.get("split_folder") or "",
        "image_url": build_image_url(request, artwork_key),
        "Thumbnail alt text": meta.get("alt_text") or "",
        "raw_artbench": art_doc,  # ArtBench doc is typically JSON-safe; remove if you don't want it.
    }

    if includeImage:
        rel_path = art_doc.get("rel_path")
        detail["image_base64"] = _read_image_base64(rel_path, art_doc.get("image_root")) if rel_path else None

    return JSONResponse(content=jsonable_encoder(detail))


# -------------------------
# 3) Full text search (ArtBench)
# -------------------------
@router.get("/artbench/full-text-search")
def full_text_search(
    request: Request,
    query: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    artbench: Collection = Depends(get_artbench_points),
):
    """Search several ArtBench fields (no Mongo text index required)."""
    skip, limit = _paginate(limit, page)
    qrx = _rx(query)

    cursor = artbench.find(
        {"$or": [{"filename": qrx}, {"class_name": qrx}, {"artist_string": qrx}, {"meta.artist": qrx}]},
        projection={"_id": 0, "artwork_key": 1, "filename": 1, "meta.alt_text": 1, "artist_string": 1},
    ).limit(skip + limit * 10)

    scored = []
    for d in cursor:
        ak = d.get("artwork_key")
        if not ak:
            continue
        fn = d.get("filename") or ""
        artist = d.get("artist_string") or ""
        t = _infer_title_from_filename(fn) or fn or ak
        alt = (d.get("meta") or {}).get("alt_text") or ""
        s = max(_score_text_match(t, query), _score_text_match(artist, query), _score_text_match(fn, query))
        scored.append(
            {
                "Title": t,
                "Artwork ID": ak,
                "Thumbnail alt text": alt,
                "Score": float(s),
                "image_url": build_image_url(request, ak),
            }
        )

    scored.sort(key=lambda x: x["Score"], reverse=True)

    total = len(scored)
    total_pages = max(1, (total + limit - 1) // limit)
    items = scored[skip : skip + limit]

    return JSONResponse(
        content=jsonable_encoder(
            {
                "Results": items,
                "Pagination Info": {"Total": total, "Total Pages": total_pages, "Current Page": page},
            }
        )
    )


# -------------------------
# 4) Get artworks by artist (ArtBench artist_string)
# -------------------------
@router.get("/artbench/get-artwork-by-artist")
def get_artwork_by_artist(
    request: Request,
    artist_string: str = Query(..., min_length=1, description="ArtBench artist slug, e.g. 'henri-matisse'"),
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    artbench: Collection = Depends(get_artbench_points),
):
    """Return ArtBench works for an ArtBench-native artist_string."""
    skip, limit = _paginate(limit, page)

    q = {"artist_string": artist_string}
    cursor = artbench.find(
        q,
        projection={"_id": 0, "artwork_key": 1, "filename": 1, "meta.alt_text": 1},
    ).skip(skip).limit(limit)

    items = []
    for d in cursor:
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
                "image_url": build_image_url(request, ak),
            }
        )

    total = artbench.count_documents(q)
    total_pages = max(1, (total + limit - 1) // limit)

    return JSONResponse(
        content=jsonable_encoder(
            {
                "Results": items,
                "Pagination Info": {"Total": total, "Total Pages": total_pages, "Current Page": page},
            }
        )
    )
