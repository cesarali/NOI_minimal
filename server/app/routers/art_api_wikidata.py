"""server/app/routers/art_api_wikidata.py

Wikidata-only API surface.

Design rule
-----------
These endpoints ONLY touch the Wikidata-derived collections:

- entities / edges          : social graph nodes/edges (artists etc.)
- artwork_entities / artwork_edges : artwork metadata graph

IDs are Wikidata QIDs (e.g. "Q296") for artists and (typically) artworks.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pymongo.collection import Collection

from ..core.db import get_entities, get_artwork_entities, get_artwork_edges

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


# -------------------------
# 0) List artworks that exist locally (deterministic)
# -------------------------
@router.get("/wikidata/list-artworks")
def list_artworks(
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    artwork_entities: Collection = Depends(get_artwork_entities),
):
    skip, limit = _paginate(limit, page)

    q = {"profile.label": {"$exists": True, "$ne": ""}}
    total = artwork_entities.count_documents(q)
    total_pages = max(1, (total + limit - 1) // limit)

    cursor = (
        artwork_entities.find(
            q,
            projection={
                "_id": 1,
                "profile.label": 1,
                "profile.description": 1,
                "artwork_key": 1,
            },
        )
        .sort("_id", 1)
        .skip(skip)
        .limit(limit)
    )

    items = []
    for d in cursor:
        profile = d.get("profile") or {}
        items.append(
            {
                "Title": profile.get("label") or "",
                "Artwork QID": str(d.get("_id")),
                "Description": profile.get("description") or "",
                "Score": 1.0,
                "artwork_key": d.get("artwork_key") or "",
            }
        )

    return JSONResponse(
        content=jsonable_encoder(
            {
                "Results": items,
                "Pagination Info": {
                    "Total": total,
                    "Total Pages": total_pages,
                    "Current Page": page,
                },
            }
        )
    )


# -------------------------
# 1) Artist search (Wikidata entities)
# -------------------------
@router.get("/wikidata/search-for-artist")
def search_for_artist(
    name: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    entities: Collection = Depends(get_entities),
):
    skip, limit = _paginate(limit, page)

    q = {"type": "artist", "label": _rx(name)}
    total = entities.count_documents(q)

    cursor = (
        entities.find(
            q,
            projection={"_id": 1, "label": 1},
        )
        .skip(skip)
        .limit(limit * 10)
    )

    rows = []
    for d in cursor:
        lbl = d.get("label") or ""
        rows.append(
            {
                "Title": lbl,
                "Artist ID": str(d.get("_id")),
                "Score": float(_score_text_match(lbl, name)),
            }
        )

    rows.sort(key=lambda x: x["Score"], reverse=True)

    total_pages = max(1, (total + limit - 1) // limit)
    items = rows[:limit]

    return JSONResponse(
        content=jsonable_encoder(
            {
                "Results": items,
                "Pagination Info": {
                    "Total": total,
                    "Total Pages": total_pages,
                    "Current Page": page,
                },
            }
        )
    )


# -------------------------
# 2) Get a specific artwork by QID (Wikidata artwork_entities)
# -------------------------
@router.get("/wikidata/get-artwork-by-id")
def get_artwork_by_id(
    id: str | None = Query(
        None, min_length=1, description="Wikidata artwork QID (preferred), e.g. Q102180209"
    ),
    artwork_qid: str | None = Query(
        None, min_length=1, description="Alias for id (deprecated)"
    ),
    artwork_entities: Collection = Depends(get_artwork_entities),
):
    qid_raw = id or artwork_qid
    if not qid_raw:
        raise HTTPException(
            status_code=422, detail="Either 'id' or 'artwork_qid' query param is required."
        )
    qid = unquote(qid_raw)
    doc = artwork_entities.find_one({"_id": qid}, projection={"_id": 0})
    if not doc:
        raise HTTPException(
            status_code=404, detail="Wikidata artwork not found in artwork_entities."
        )
    # Keep it simple + JSON-safe
    profile = doc.get("profile") or {}
    out = {
        "Artwork QID": qid,
        "Title": profile.get("label") or "",
        "Description": profile.get("description") or "",
        "Inception": profile.get("inception") or [],
        "Creator Labels": profile.get("creator_labels") or [],
        "Material Labels": profile.get("material_labels") or [],
        "Collection Labels": profile.get("collection_labels") or [],
        "Location Labels": profile.get("location_labels") or [],
        "Country Labels": profile.get("country_labels") or [],
        "artwork_key": doc.get("artwork_key") or "",
        "raw_wikidata": doc,
    }
    return JSONResponse(content=jsonable_encoder(out))


# -------------------------
# 3) Full-text-ish search over Wikidata artworks
# -------------------------
@router.get("/wikidata/full-text-search")
def full_text_search(
    query: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    artwork_entities: Collection = Depends(get_artwork_entities),
):
    skip, limit = _paginate(limit, page)

    q = {"$or": [{"profile.label": _rx(query)}, {"profile.description": _rx(query)}]}
    total = artwork_entities.count_documents(q)

    cursor = artwork_entities.find(
        q,
        projection={
            "_id": 1,
            "profile.label": 1,
            "profile.description": 1,
            "artwork_key": 1,
        },
    ).limit(skip + limit * 10)

    rows = []
    for d in cursor:
        qid = str(d.get("_id"))
        label = ((d.get("profile") or {}).get("label")) or ""
        desc = ((d.get("profile") or {}).get("description")) or ""
        s = max(_score_text_match(label, query), _score_text_match(desc, query))
        rows.append(
            {
                "Title": label,
                "Artwork QID": qid,
                "Description": desc,
                "Score": float(s),
                "artwork_key": d.get("artwork_key") or "",
            }
        )

    rows.sort(key=lambda x: x["Score"], reverse=True)

    total_pages = max(1, (total + limit - 1) // limit)
    items = rows[skip : skip + limit]

    return JSONResponse(
        content=jsonable_encoder(
            {
                "Results": items,
                "Pagination Info": {
                    "Total": total,
                    "Total Pages": total_pages,
                    "Current Page": page,
                },
            }
        )
    )


# -------------------------
# 4) Find artworks by artist (Wikidata artwork_edges creator relation)
# -------------------------
@router.get("/wikidata/get-artwork-by-artist")
def get_artwork_by_artist(
    artist_qid: str = Query(
        ..., min_length=1, description="Wikidata artist QID, e.g. Q296"
    ),
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    artwork_entities: Collection = Depends(get_artwork_entities),
    artwork_edges: Collection = Depends(get_artwork_edges),
):
    skip, limit = _paginate(limit, page)

    # creator edges: src_id = artwork qid, dst_id = artist qid
    edge_q = {"relation": "creator", "dst_id": artist_qid}
    total = artwork_edges.count_documents(edge_q)
    total_pages = max(1, (total + limit - 1) // limit)

    edge_cur = (
        artwork_edges.find(edge_q, projection={"_id": 0, "src_id": 1})
        .sort("src_id", 1)
        .skip(skip)
        .limit(limit)
    )
    page_src: List[str] = [e["src_id"] for e in edge_cur if e.get("src_id")]
    if not page_src:
        return JSONResponse(
            content=jsonable_encoder(
                {
                    "Results": [],
                    "Pagination Info": {
                        "Total": total,
                        "Total Pages": total_pages,
                        "Current Page": page,
                    },
                }
            )
        )

    docs = list(
        artwork_entities.find(
            {"_id": {"$in": page_src}},
            projection={
                "_id": 1,
                "profile.label": 1,
                "profile.description": 1,
                "artwork_key": 1,
            },
        )
    )

    # preserve order in page_src
    by_id = {str(d["_id"]): d for d in docs}
    rows = []
    for qid in page_src:
        d = by_id.get(qid, {})
        label = ((d.get("profile") or {}).get("label")) or ""
        desc = ((d.get("profile") or {}).get("description")) or ""
        rows.append(
            {
                "Title": label,
                "Artwork QID": qid,
                "Description": desc,
                "Score": 1.0,
                "artwork_key": d.get("artwork_key") or "",
            }
        )

    return JSONResponse(
        content=jsonable_encoder(
            {
                "Results": rows,
                "Pagination Info": {
                    "Total": total,
                    "Total Pages": total_pages,
                    "Current Page": page,
                },
            }
        )
    )


# -------------------------
# 5) Find artworks by medium/material (Wikidata profile.material_labels)
# -------------------------
@router.get("/wikidata/search-by-medium")
def search_by_medium(
    medium: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    artwork_entities: Collection = Depends(get_artwork_entities),
):
    skip, limit = _paginate(limit, page)

    q = {"profile.material_labels": _rx(medium)}
    total = artwork_entities.count_documents(q)

    cursor = artwork_entities.find(
        q,
        projection={
            "_id": 1,
            "profile.label": 1,
            "profile.material_labels": 1,
            "artwork_key": 1,
        },
    ).limit(skip + limit * 10)

    rows = []
    for d in cursor:
        qid = str(d.get("_id"))
        label = ((d.get("profile") or {}).get("label")) or ""
        s = _score_text_match(
            " ".join(((d.get("profile") or {}).get("material_labels") or [])), medium
        )
        rows.append(
            {
                "Title": label,
                "Artwork QID": qid,
                "Material Labels": (d.get("profile") or {}).get("material_labels")
                or [],
                "Score": float(s),
                "artwork_key": d.get("artwork_key") or "",
            }
        )

    rows.sort(key=lambda x: x["Score"], reverse=True)

    total_pages = max(1, (total + limit - 1) // limit)
    items = rows[skip : skip + limit]

    return JSONResponse(
        content=jsonable_encoder(
            {
                "Results": items,
                "Pagination Info": {
                    "Total": total,
                    "Total Pages": total_pages,
                    "Current Page": page,
                },
            }
        )
    )
