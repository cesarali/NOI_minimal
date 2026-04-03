# server/app/routers/mcp_noi.py
from __future__ import annotations

import base64
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pymongo.collection import Collection

from ..core.db import get_artbench_points, get_entities, get_artwork_entities
from ..core.images import build_image_url, _resolve_image_path

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

router = APIRouter()

# -------------------------
# Helpers
# -------------------------


def _paginate(limit: int, page: int) -> Tuple[int, int]:
    limit = max(1, min(int(limit), 100))
    page = max(1, int(page))
    skip = (page - 1) * limit
    return skip, limit


def _rx(q: str) -> Dict[str, Any]:
    # safe case-insensitive substring regex
    return {"$regex": re.escape(q), "$options": "i"}


def _infer_title_from_filename(filename: Optional[str]) -> Optional[str]:
    if not filename:
        return None
    stem = Path(filename).stem
    # heuristic: "artist_title-year" → "title year"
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


def _mk_result_item(
    request: Request,
    *,
    artwork_key: str,
    title: str,
    score: float,
    thumbnail_alt_text: Optional[str],
) -> Dict[str, Any]:
    return {
        "Title": title,
        "Artwork ID": artwork_key,
        "Thumbnail alt text": thumbnail_alt_text or "",
        "Score": float(score),
        "image_url": build_image_url(request, artwork_key),
    }


def _read_image_base64(rel_path: str, image_root: Optional[str]) -> Optional[str]:
    img_path = _resolve_image_path(rel_path, image_root)
    if img_path is None or not img_path.exists():
        return None
    # guardrail: avoid exploding responses for huge files
    max_bytes = int(os.getenv("NOI_MCP_MAX_B64_BYTES", "6000000"))  # ~6MB default
    data = img_path.read_bytes()
    if len(data) > max_bytes:
        return None
    return base64.b64encode(data).decode("ascii")


def _merge_artwork(
    artbench_doc: Dict[str, Any],
    wikidata_doc: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    out["artbench"] = artbench_doc
    out["wikidata_artwork"] = wikidata_doc
    return out


# -------------------------
# 1) Search by title
# -------------------------
@router.get("/search-by-title")
def search_by_title(
    request: Request,
    title: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    artbench: Collection = Depends(get_artbench_points),
    artwork_entities: Collection = Depends(get_artwork_entities),
):
    """
    Searches "title" across:
      (A) Wikidata artwork label (if artwork_entities present)
      (B) fallback: inferred title from ArtBench filename
    Returns a paginated list of lightweight "resources" for tool use.
    """
    skip, limit = _paginate(limit, page)

    # A) candidate artwork_keys via Wikidata label (optional)
    w_candidates: List[Tuple[str, str]] = []
    try:
        cur = artwork_entities.find(
            {"profile.label": _rx(title), "artwork_key": {"$exists": True, "$ne": ""}},
            projection={"_id": 0, "artwork_key": 1, "profile.label": 1},
        ).limit(skip + limit * 10)
        for d in cur:
            ak = d.get("artwork_key")
            lbl = (d.get("profile") or {}).get("label") or ""
            if ak:
                w_candidates.append((ak, lbl))
    except Exception:
        # collection may not exist / not populated; ignore
        w_candidates = []

    # B) fallback candidates from ArtBench filename
    a_candidates: List[Tuple[str, str]] = []
    cur2 = artbench.find(
        {"filename": _rx(title)},
        projection={"_id": 0, "artwork_key": 1, "filename": 1, "meta.alt_text": 1},
    ).limit(skip + limit * 10)
    for d in cur2:
        ak = d.get("artwork_key")
        inferred = (
            _infer_title_from_filename(d.get("filename")) or d.get("filename") or ""
        )
        if ak:
            a_candidates.append((ak, inferred))

    # Combine + score
    seen = set()
    scored: List[Dict[str, Any]] = []

    # Prefer Wikidata titles if present
    for ak, lbl in w_candidates + a_candidates:
        if ak in seen:
            continue
        seen.add(ak)

        # get alt text if available (cheap lookup)
        abd = (
            artbench.find_one(
                {"artwork_key": ak},
                projection={"_id": 0, "filename": 1, "meta.alt_text": 1},
            )
            or {}
        )
        alt = (abd.get("meta") or {}).get("alt_text")

        t = lbl or _infer_title_from_filename(abd.get("filename")) or ak
        s = _score_text_match(t, title)
        scored.append(
            _mk_result_item(
                request, artwork_key=ak, title=t, score=s, thumbnail_alt_text=alt
            )
        )

    scored.sort(key=lambda x: x["Score"], reverse=True)

    total = len(scored)
    total_pages = max(1, (total + limit - 1) // limit)
    items = scored[skip : skip + limit]

    return {
        "Results": items,
        "Pagination Info": {
            "Total": total,
            "Total Pages": total_pages,
            "Current Page": page,
        },
    }


# -------------------------
# 2) Get artwork by id (artwork_key or Wikidata QID)
# -------------------------
@router.get("/get-artwork-by-id")
def get_artwork_by_id(
    request: Request,
    id: str = Query(
        ...,
        min_length=1,
        description="artwork_key (preferred) or Wikidata QID like Q123",
    ),
    includeImage: bool = Query(True),
    artbench: Collection = Depends(get_artbench_points),
    artwork_entities: Collection = Depends(get_artwork_entities),
):
    """
    Returns merged detail:
      - base ArtBench doc (excluding embedding.vec by construction in your pipelines)
      - optional Wikidata artwork profile (if present)
      - image_url always (if ArtBench entry exists)
      - image_base64 only if includeImage=True and file is small enough
    """
    wikidata_doc = None
    artwork_key = id

    if re.fullmatch(r"Q\d+", id):
        wikidata_doc = (
            artwork_entities.find_one({"_id": id}, projection={"_id": 0})
            if artwork_entities
            else None
        )
        if not wikidata_doc:
            raise HTTPException(status_code=404, detail="Wikidata artwork not found.")
        artwork_key = wikidata_doc.get("artwork_key")
        if not artwork_key:
            raise HTTPException(
                status_code=404,
                detail="No artwork_key linked to this Wikidata artwork.",
            )

    art_doc = artbench.find_one(
        {"artwork_key": artwork_key},
        projection={"_id": 0, "embedding.vec": 0},
    )
    if not art_doc:
        raise HTTPException(
            status_code=404, detail="Artwork not found in artbench_points."
        )

    if wikidata_doc is None and artwork_entities is not None:
        wikidata_doc = artwork_entities.find_one(
            {"artwork_key": artwork_key}, projection={"_id": 0}
        )

    # top-level fields (mirrors your AIC-like example)
    meta = art_doc.get("meta") or {}
    filename = art_doc.get("filename")
    title = (
        (wikidata_doc or {}).get("profile", {}).get("label") if wikidata_doc else None
    )
    if not title:
        title = _infer_title_from_filename(filename) or filename or artwork_key

    detail: Dict[str, Any] = {
        "Title": title,
        "Artwork ID": artwork_key,
        "Artist": meta.get("artist")
        or art_doc.get("artist_label")
        or art_doc.get("artist_string")
        or "",
        "Artist ID": art_doc.get("artist_qid") or "",
        "Description": (wikidata_doc or {}).get("profile", {}).get("description")
        or meta.get("description")
        or "",
        "Place of Origin": (wikidata_doc or {}).get("profile", {}).get("country_labels")
        or [],
        "Dimensions": meta.get("dimensions") or "",
        "Medium": (wikidata_doc or {}).get("profile", {}).get("material_labels") or [],
        "Department": meta.get("department") or "",
        "Is Public Domain": bool(
            (wikidata_doc or {}).get("profile", {}).get("is_public_domain") or False
        ),
        "image_url": build_image_url(request, artwork_key),
        "Has not been viewed much": bool(meta.get("not_viewed_much") or False),
        "Date Start": (wikidata_doc or {}).get("profile", {}).get("date_start"),
        "Date End": (wikidata_doc or {}).get("profile", {}).get("date_end"),
        "Date": (wikidata_doc or {}).get("profile", {}).get("inception")
        or meta.get("date")
        or "",
    }

    if includeImage:
        rel_path = art_doc.get("rel_path")
        if rel_path:
            detail["image_base64"] = _read_image_base64(
                rel_path, art_doc.get("image_root")
            )
        else:
            detail["image_base64"] = None

    # also return the raw merged docs for power-users/agents
    detail["raw"] = _merge_artwork(art_doc, wikidata_doc)

    return JSONResponse(content=jsonable_encoder(detail))


# -------------------------
# 3) Full text search
# -------------------------
@router.get("/full-text-search")
def full_text_search(
    request: Request,
    query: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    artbench: Collection = Depends(get_artbench_points),
):
    """
    Practical full-text-like search without requiring Mongo text indexes:
    searches filename, meta.artist, class_name, artist_string.
    """
    skip, limit = _paginate(limit, page)
    qrx = _rx(query)

    cursor = artbench.find(
        {
            "$or": [
                {"filename": qrx},
                {"class_name": qrx},
                {"meta.artist": qrx},
                {"artist_string": qrx},
            ]
        },
        projection={
            "_id": 0,
            "artwork_key": 1,
            "filename": 1,
            "meta.alt_text": 1,
            "meta.artist": 1,
        },
    ).limit(skip + limit * 10)

    scored: List[Dict[str, Any]] = []
    for d in cursor:
        ak = d.get("artwork_key")
        if not ak:
            continue
        fn = d.get("filename") or ""
        artist = (d.get("meta") or {}).get("artist") or ""
        title_guess = _infer_title_from_filename(fn) or fn or ak
        alt = (d.get("meta") or {}).get("alt_text")

        # crude score: best match among a few fields
        s = max(
            _score_text_match(title_guess, query),
            _score_text_match(artist, query),
            _score_text_match(fn, query),
        )
        scored.append(
            _mk_result_item(
                request,
                artwork_key=ak,
                title=title_guess,
                score=s,
                thumbnail_alt_text=alt,
            )
        )

    scored.sort(key=lambda x: x["Score"], reverse=True)

    total = len(scored)
    total_pages = max(1, (total + limit - 1) // limit)
    items = scored[skip : skip + limit]

    return {
        "Results": items,
        "Pagination Info": {
            "Total": total,
            "Total Pages": total_pages,
            "Current Page": page,
        },
    }


# -------------------------
# 4) Artist search (Wikidata entities)
# -------------------------
@router.get("/search-for-artist")
def search_for_artist(
    name: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    entities: Collection = Depends(get_entities),
):
    skip, limit = _paginate(limit, page)

    cursor = (
        entities.find(
            {"type": "artist", "label": _rx(name)},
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

    total = len(rows)
    total_pages = max(1, (total + limit - 1) // limit)
    items = rows[:limit]

    return {
        "Results": items,
        "Pagination Info": {
            "Total": total,
            "Total Pages": total_pages,
            "Current Page": page,
        },
    }


# -------------------------
# 5) Find artwork by artist (artist QID)
# -------------------------
@router.get("/get-artwork-by-artist")
def get_artwork_by_artist(
    request: Request,
    id: str = Query(
        ...,
        min_length=1,
        description="Artist ID (Wikidata QID, from search-for-artist)",
    ),
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    artbench: Collection = Depends(get_artbench_points),
):
    skip, limit = _paginate(limit, page)

    cursor = (
        artbench.find(
            {"artist_qid": id},
            projection={"_id": 0, "artwork_key": 1, "filename": 1, "meta.alt_text": 1},
        )
        .skip(skip)
        .limit(limit)
    )

    items = []
    for d in cursor:
        ak = d.get("artwork_key")
        if not ak:
            continue
        fn = d.get("filename") or ""
        title_guess = _infer_title_from_filename(fn) or fn or ak
        alt = (d.get("meta") or {}).get("alt_text")
        # score isn't that meaningful here; keep simple
        items.append(
            _mk_result_item(
                request,
                artwork_key=ak,
                title=title_guess,
                score=1.0,
                thumbnail_alt_text=alt,
            )
        )

    total = artbench.count_documents({"artist_qid": id})
    total_pages = max(1, (total + limit - 1) // limit)

    return {
        "Results": items,
        "Pagination Info": {
            "Total": total,
            "Total Pages": total_pages,
            "Current Page": page,
        },
    }


# -------------------------
# 6) Find artwork by medium (Wikidata enrichment)
# -------------------------
@router.get("/search-by-medium")
def search_by_medium(
    request: Request,
    medium: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=100),
    page: int = Query(1, ge=1),
    artbench: Collection = Depends(get_artbench_points),
    artwork_entities: Collection = Depends(get_artwork_entities),
):
    """
    Medium search requires artwork_entities enrichment:
      artwork_entities.profile.material_labels contains media/material tags.
    """
    if not artwork_entities:
        raise HTTPException(
            status_code=400, detail="artwork_entities collection not available."
        )

    skip, limit = _paginate(limit, page)

    # Find matching artwork_keys via material labels
    cur = artwork_entities.find(
        {
            "profile.material_labels": _rx(medium),
            "artwork_key": {"$exists": True, "$ne": ""},
        },
        projection={
            "_id": 0,
            "artwork_key": 1,
            "profile.label": 1,
            "profile.material_labels": 1,
        },
    ).limit(skip + limit * 10)

    candidates: List[Tuple[str, str]] = []
    for d in cur:
        ak = d.get("artwork_key")
        lbl = (d.get("profile") or {}).get("label") or ""
        if ak:
            candidates.append((ak, lbl))

    # Score + paginate in-memory (candidate list is already bounded)
    scored = []
    for ak, lbl in candidates:
        abd = (
            artbench.find_one(
                {"artwork_key": ak},
                projection={"_id": 0, "filename": 1, "meta.alt_text": 1},
            )
            or {}
        )
        t = lbl or _infer_title_from_filename(abd.get("filename")) or ak
        alt = (abd.get("meta") or {}).get("alt_text")
        s = _score_text_match(" ".join([(medium or ""), (t or "")]), medium)
        scored.append(
            _mk_result_item(
                request, artwork_key=ak, title=t, score=s, thumbnail_alt_text=alt
            )
        )

    scored.sort(key=lambda x: x["Score"], reverse=True)

    total = len(scored)
    total_pages = max(1, (total + limit - 1) // limit)
    items = scored[skip : skip + limit]

    return {
        "Results": items,
        "Pagination Info": {
            "Total": total,
            "Total Pages": total_pages,
            "Current Page": page,
        },
    }
