"""server/app/routers/art_api_joins.py

Optional join helpers bridging ArtBench and Wikidata.

Design rule
-----------
These endpoints *explicitly* do cross-collection lookups. Keep them small,
transparent, and easy to reason about. Use them when you want "agent tools"
that connect Wikidata IDs to ArtBench image resources.

Key facts from your current DB
------------------------------
- artbench_points has: artwork_key, artist_string, filename, rel_path, meta...
- artwork_entities has: _id (qid), profile.*, artwork_key (for some subset)
- artwork_edges has: relation edges like creator/material/etc. (src_id artwork qid)

Given your current counts, only a subset of artworks have artwork_key links.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pymongo.collection import Collection

from ..core.db import get_artbench_points, get_entities, get_artwork_entities, get_artwork_edges
from ..core.images import build_image_url

router = APIRouter()


def _paginate(limit: int, page: int) -> Tuple[int, int]:
    limit = max(1, min(int(limit), 100))
    page = max(1, int(page))
    return (page - 1) * limit, limit


def _rx(q: str) -> Dict[str, Any]:
    return {"$regex": re.escape(q), "$options": "i"}


def _slugify(s: str) -> str:
    s = (s or "").strip().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")


# -------------------------
# 1) Resolve Wikidata artist QID -> candidate ArtBench artist_string
# -------------------------
@router.get("/join/artist-qid-to-artbench")
def artist_qid_to_artbench(
    artist_qid: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=100),
    entities: Collection = Depends(get_entities),
    artbench: Collection = Depends(get_artbench_points),
):
    doc = entities.find_one({"_id": artist_qid, "type": "artist"}, projection={"_id": 0, "label": 1})
    if not doc:
        raise HTTPException(status_code=404, detail="Artist not found in entities.")
    label = doc.get("label") or ""
    slug = _slugify(label)

    # candidate artist_string matches (exact + regex fallback)
    candidates = []
    for key in [slug, label]:
        # exact count
        c = artbench.count_documents({"artist_string": key})
        if c > 0:
            candidates.append({"artist_string": key, "count": c, "match": "exact"})

    # regex suggestions (bounded)
    cur = artbench.aggregate(
        [
            {"$match": {"artist_string": _rx(slug)}},
            {"$group": {"_id": "$artist_string", "count": {"$sum": 1}}},
            {"$sort": {"count": -1}},
            {"$limit": limit},
        ]
    )
    for d in cur:
        candidates.append({"artist_string": d["_id"], "count": int(d["count"]), "match": "regex"})

    # de-dup while preserving order
    seen = set()
    out = []
    for c in candidates:
        if c["artist_string"] in seen:
            continue
        seen.add(c["artist_string"])
        out.append(c)

    return JSONResponse(content=jsonable_encoder({"artist_qid": artist_qid, "artist_label": label, "candidates": out}))


# -------------------------
# 2) Resolve Wikidata artwork QID -> ArtBench artwork_key (if linked)
# -------------------------
@router.get("/join/artwork-qid-to-artbench")
def artwork_qid_to_artbench(
    request: Request,
    artwork_qid: str = Query(..., min_length=1),
    artwork_entities: Collection = Depends(get_artwork_entities),
    artbench: Collection = Depends(get_artbench_points),
):
    qid = unquote(artwork_qid)
    wd = artwork_entities.find_one({"_id": qid}, projection={"_id": 0, "artwork_key": 1, "profile.label": 1})
    if not wd:
        raise HTTPException(status_code=404, detail="Artwork QID not found in artwork_entities.")
    artwork_key = wd.get("artwork_key")
    if not artwork_key:
        return JSONResponse(
            content=jsonable_encoder({"artwork_qid": qid, "title": (wd.get("profile") or {}).get("label") or "", "artwork_key": None})
        )

    ab = artbench.find_one({"artwork_key": artwork_key}, projection={"_id": 0, "filename": 1, "meta.alt_text": 1})
    return JSONResponse(
        content=jsonable_encoder(
            {
                "artwork_qid": qid,
                "title": (wd.get("profile") or {}).get("label") or "",
                "artwork_key": artwork_key,
                "image_url": build_image_url(request, artwork_key),
                "artbench_preview": ab or {},
            }
        )
    )


# -------------------------
# 3) Wikidata: artworks by artist QID -> include ArtBench image_url when linked
# -------------------------
@router.get("/join/get-artworks-by-artist")
def get_artworks_by_artist_joined(
    request: Request,
    artist_qid: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    artwork_edges: Collection = Depends(get_artwork_edges),
    artwork_entities: Collection = Depends(get_artwork_entities),
):
    skip, limit = _paginate(limit, page)

    edge_cur = artwork_edges.find({"relation": "creator", "dst_id": artist_qid}, projection={"_id": 0, "src_id": 1})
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

    rows = []
    for qid in page_src:
        d = by_id.get(qid, {})
        label = ((d.get("profile") or {}).get("label")) or ""
        ak = d.get("artwork_key") or ""
        rows.append(
            {
                "Title": label,
                "Artwork QID": qid,
                "artwork_key": ak,
                "image_url": build_image_url(request, ak) if ak else "",
            }
        )

    return JSONResponse(
        content=jsonable_encoder(
            {
                "Results": rows,
                "Pagination Info": {"Total": total, "Total Pages": total_pages, "Current Page": page},
            }
        )
    )
