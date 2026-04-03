# server/app/routers/latent_art_spaces.py
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

from pymongo import MongoClient
from pymongo.collection import Collection

router = APIRouter()


# -------------------------
# Mongo dependency
# -------------------------
def get_collection() -> Collection:
    mongo_uri = os.getenv("MONGO_URI", "mongodb://localhost:27018")
    db_name = os.getenv("MONGO_DB", "noi")
    coll_name = os.getenv("MONGO_COLL", "artbench_points")
    client = MongoClient(mongo_uri)
    return client[db_name][coll_name]


# -------------------------
# Pydantic schemas
# -------------------------
LayoutName = Literal["tsne_2d", "umap_2d"]


class PointOut(BaseModel):
    artwork_key: str
    x: float
    y: float
    artist: Optional[str] = None
    filename: Optional[str] = None
    class_name: Optional[str] = None


class PointsResponse(BaseModel):
    layout: str
    version: Optional[str] = None
    points: list[PointOut]


class FacetItem(BaseModel):
    value: str
    count: int


class FacetsResponse(BaseModel):
    field: str
    query: Optional[str] = None
    limit: int
    items: list[FacetItem]


class SpaceFacetItem(BaseModel):
    embedding_model: str
    embedding_rev: str
    layout: str
    layout_version: Optional[str] = None
    count: int


class SpacesResponse(BaseModel):
    layout: str
    limit: int
    items: list[SpaceFacetItem]


class HighlightsResponse(BaseModel):
    layout: str
    artist: str
    artwork_keys: list[str]


# -------------------------
# Helpers
# -------------------------
def _layout_path(layout: str) -> tuple[str, str]:
    # mongodb dotted field paths
    return (f"layouts.{layout}.x", f"layouts.{layout}.y")


def _parse_csv_list(s: Optional[str]) -> Optional[list[str]]:
    if s is None:
        return None
    items = [x.strip() for x in s.split(",")]
    items = [x for x in items if x]
    return items if items else None


# -------------------------
# Endpoints
# -------------------------
@router.get("/points", response_model=PointsResponse)
def get_points(
    layout: LayoutName = Query("tsne_2d"),
    limit: int = Query(10000, ge=1, le=200000),
    # NEW: optional server-side filters
    class_name: Optional[str] = Query(
        None,
        description="Optional class filter. Single value or CSV list, e.g. 'impressionism' or 'impressionism,post_impressionism'.",
    ),
    embedding_model: Optional[str] = Query(
        None, description="Optional filter on embedding.model"
    ),
    embedding_rev: Optional[str] = Query(
        None, description="Optional filter on embedding.rev"
    ),
    layout_version: Optional[str] = Query(
        None,
        description="Optional filter on layouts.<layout>.version (layout run identifier).",
    ),
    coll: Collection = Depends(get_collection),
):
    """
    Returns precomputed 2D layout points (x,y).

    Backward compatible with the original contract:
    - If no filters are provided, returns the full point cloud for the chosen layout.
    - If filters are provided, returns only points matching those constraints.
    """
    x_path, y_path = _layout_path(layout)

    match: dict[str, Any] = {x_path: {"$exists": True}, y_path: {"$exists": True}}

    classes = _parse_csv_list(class_name)
    if classes is not None:
        match["class_name"] = {"$in": classes}

    if embedding_model is not None:
        match["embedding.model"] = embedding_model
    if embedding_rev is not None:
        match["embedding.rev"] = embedding_rev
    if layout_version is not None:
        match[f"layouts.{layout}.version"] = layout_version

    projection = {
        "_id": 0,
        "artwork_key": 1,
        "filename": 1,
        "class_name": 1,
        "meta.artist": 1,
        f"layouts.{layout}.x": 1,
        f"layouts.{layout}.y": 1,
        f"layouts.{layout}.version": 1,
    }

    cursor = coll.find(match, projection=projection, limit=limit)

    points: list[PointOut] = []
    version: Optional[str] = None

    for doc in cursor:
        layouts = doc.get("layouts", {}) or {}
        layout_block = layouts.get(layout, {}) or {}
        if version is None:
            version = layout_block.get("version")

        x = layout_block.get("x", None)
        y = layout_block.get("y", None)
        if x is None or y is None:
            continue

        meta = doc.get("meta", {}) or {}
        points.append(
            PointOut(
                artwork_key=doc["artwork_key"],
                x=float(x),
                y=float(y),
                artist=meta.get("artist"),
                filename=doc.get("filename"),
                class_name=doc.get("class_name"),
            )
        )

    return PointsResponse(layout=layout, version=version, points=points)


@router.get("/artworks/{artwork_key}")
def get_artwork(
    artwork_key: str,
    coll: Collection = Depends(get_collection),
):
    """
    Returns the full document (minus embedding.vec by default).
    """
    projection = {"_id": 0, "embedding.vec": 0}  # keep payload small
    doc = coll.find_one({"artwork_key": artwork_key}, projection=projection)
    if not doc:
        raise HTTPException(status_code=404, detail="Artwork not found.")
    return doc


@router.get("/images/{artwork_key}")
def get_image(
    artwork_key: str,
    coll: Collection = Depends(get_collection),
):
    """
    Streams the image from disk. Requires rel_path in Mongo.
    Uses NO recomputation; just a stable serving URL.
    """
    doc = coll.find_one(
        {"artwork_key": artwork_key},
        projection={"_id": 0, "rel_path": 1, "image_root": 1},
    )
    if not doc or "rel_path" not in doc:
        raise HTTPException(status_code=404, detail="Image path not found.")

    rel_path = doc["rel_path"]
    rel_path_obj = Path(rel_path)
    if rel_path_obj.is_absolute() or ".." in rel_path_obj.parts:
        raise HTTPException(status_code=400, detail="Invalid image path.")

    data_root_env = os.getenv("NOI_DATA_ROOT")
    root_candidates: list[Path] = []
    if data_root_env:
        root_candidates.append(Path(data_root_env))
    image_root = doc.get("image_root")
    if image_root:
        root_candidates.append(Path(image_root))
    if not root_candidates:
        root_candidates.append(Path("server/data"))

    img_path: Optional[Path] = None
    for root in root_candidates:
        root_resolved = root.resolve()
        candidate = (root_resolved / rel_path).resolve()
        # prevent path traversal
        if root_resolved not in candidate.parents and candidate != root_resolved:
            continue
        if candidate.exists():
            img_path = candidate
            break

    if img_path is None:
        raise HTTPException(status_code=404, detail="Image file missing on disk.")

    return FileResponse(img_path)


@router.get("/facets/artists", response_model=FacetsResponse)
def facet_artists(
    query: Optional[str] = Query(None, min_length=1),
    limit: int = Query(10, ge=1, le=50),
    coll: Collection = Depends(get_collection),
):
    """
    Typeahead for artists, returning value+count.
    """
    match: dict[str, Any] = {"meta.artist": {"$exists": True, "$ne": None}}
    if query:
        # case-insensitive substring; for production consider a normalized field or text index
        match["meta.artist"]["$regex"] = query
        match["meta.artist"]["$options"] = "i"

    pipeline = [
        {"$match": match},
        {"$group": {"_id": "$meta.artist", "count": {"$sum": 1}}},
        {"$sort": {"count": -1, "_id": 1}},
        {"$limit": limit},
    ]
    items = [
        FacetItem(value=str(r["_id"]), count=int(r["count"]))
        for r in coll.aggregate(pipeline)
        if r.get("_id") is not None
    ]
    return FacetsResponse(field="meta.artist", query=query, limit=limit, items=items)


@router.get("/facets/classes", response_model=FacetsResponse)
def facet_classes(
    layout: LayoutName = Query("tsne_2d"),
    limit: int = Query(50, ge=1, le=200),
    embedding_model: Optional[str] = Query(None),
    embedding_rev: Optional[str] = Query(None),
    layout_version: Optional[str] = Query(None),
    coll: Collection = Depends(get_collection),
):
    """
    Returns class_name values (with counts), optionally constrained to a specific layout + embedding version.
    Useful to populate a 'class' dropdown in the frontend.
    """
    x_path, y_path = _layout_path(layout)
    match: dict[str, Any] = {x_path: {"$exists": True}, y_path: {"$exists": True}}

    if embedding_model is not None:
        match["embedding.model"] = embedding_model
    if embedding_rev is not None:
        match["embedding.rev"] = embedding_rev
    if layout_version is not None:
        match[f"layouts.{layout}.version"] = layout_version

    pipeline = [
        {"$match": match},
        {"$group": {"_id": "$class_name", "count": {"$sum": 1}}},
        {"$sort": {"count": -1, "_id": 1}},
        {"$limit": limit},
    ]
    items = [
        FacetItem(value=str(r["_id"]), count=int(r["count"]))
        for r in coll.aggregate(pipeline)
        if r.get("_id") is not None
    ]
    return FacetsResponse(field="class_name", query=None, limit=limit, items=items)


@router.get("/facets/spaces", response_model=SpacesResponse)
def facet_spaces(
    layout: LayoutName = Query("tsne_2d"),
    limit: int = Query(50, ge=1, le=200),
    class_name: Optional[str] = Query(
        None,
        description="Optional class filter (single or CSV list) for restricting the available spaces.",
    ),
    coll: Collection = Depends(get_collection),
):
    """
    Returns available (embedding_model, embedding_rev, layout_version) combinations with counts
    for a given layout. This supports a frontend dropdown for 'embedding version' and 'layout version'.
    """
    x_path, y_path = _layout_path(layout)
    match: dict[str, Any] = {
        x_path: {"$exists": True},
        y_path: {"$exists": True},
        "embedding.model": {"$exists": True, "$ne": None},
        "embedding.rev": {"$exists": True, "$ne": None},
    }

    classes = _parse_csv_list(class_name)
    if classes is not None:
        match["class_name"] = {"$in": classes}

    pipeline = [
        {"$match": match},
        {
            "$group": {
                "_id": {
                    "embedding_model": "$embedding.model",
                    "embedding_rev": "$embedding.rev",
                    "layout_version": f"$layouts.{layout}.version",
                },
                "count": {"$sum": 1},
            }
        },
        {"$sort": {"count": -1}},
        {"$limit": limit},
    ]

    items: list[SpaceFacetItem] = []
    for r in coll.aggregate(pipeline):
        _id = r.get("_id") or {}
        items.append(
            SpaceFacetItem(
                embedding_model=str(_id.get("embedding_model") or ""),
                embedding_rev=str(_id.get("embedding_rev") or ""),
                layout=layout,
                layout_version=_id.get("layout_version"),
                count=int(r.get("count") or 0),
            )
        )

    items = [
        it for it in items if it.embedding_model and it.embedding_rev and it.count > 0
    ]
    return SpacesResponse(layout=layout, limit=limit, items=items)


@router.get("/highlights", response_model=HighlightsResponse)
def highlights(
    layout: LayoutName = Query("tsne_2d"),
    artist: str = Query(..., min_length=1),
    coll: Collection = Depends(get_collection),
):
    """
    Returns artwork_keys for highlighting. Frontend keeps the full cloud loaded.
    """
    x_path, y_path = _layout_path(layout)
    cursor = coll.find(
        {"meta.artist": artist, x_path: {"$exists": True}, y_path: {"$exists": True}},
        projection={"_id": 0, "artwork_key": 1},
    )
    keys = [d["artwork_key"] for d in cursor]
    return HighlightsResponse(layout=layout, artist=artist, artwork_keys=keys)
