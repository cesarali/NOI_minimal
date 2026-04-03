"""server/app/routers/latent.py

Latent Spaces (v2)

What this router is for
-----------------------
This router serves precomputed 2D coordinates (t-SNE/UMAP) for ArtBench images.

How it differs from v1
----------------------
- It uses shared db + image utilities from server/app/core/*.
- It returns stable, typed payloads (v2.schemas).
- Optional: include_image_url to add a renderable image URL per point.

Design note
-----------
For performance, point-cloud endpoints should stay lightweight. Heavy payloads
(full Mongo documents, embedding vectors, long Wikidata profiles) should only be returned by a detail endpoint.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, Request, HTTPException
from pymongo.collection import Collection

from ..core.db import get_artbench_points
from ..core.images import build_image_url
from ..core.schemas import (
    FacetItem,
    FacetsResponse,
    HighlightsResponse,
    LayoutName,
    Point2D,
    PointsResponse,
    SpaceFacetItem,
    SpacesResponse,
)

router = APIRouter()


def _layout_paths(layout: str) -> tuple[str, str]:
    return (f"layouts.{layout}.x", f"layouts.{layout}.y")


def _parse_csv_list(s: Optional[str]) -> Optional[list[str]]:
    if s is None:
        return None
    items = [x.strip() for x in s.split(",")]
    items = [x for x in items if x]
    return items if items else None


@router.get("/points", response_model=PointsResponse)
def points(
    request: Request,
    layout: LayoutName = Query("tsne_2d"),
    limit: int = Query(10000, ge=1, le=200000),
    class_name: Optional[str] = Query(
        None,
        description="Optional class filter. Single value or CSV list.",
    ),
    embedding_model: Optional[str] = Query(None, description="Filter on embedding.model"),
    embedding_rev: Optional[str] = Query(None, description="Filter on embedding.rev"),
    layout_version: Optional[str] = Query(None, description="Filter on layouts.<layout>.version"),
    include_image_url: bool = Query(
        False,
        description="If true, include image URLs (useful for hover thumbnails; avoid for huge clouds).",
    ),
    artbench: Collection = Depends(get_artbench_points),
):
    """Return a precomputed 2D point cloud.

    Typical UI pattern:
      - load facets (spaces, classes)
      - load points for the current selection
      - keep points in memory and use /highlights to dim/highlight by IDs
    """
    x_path, y_path = _layout_paths(layout)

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
        "class_name": 1,
        "filename": 1,
        "meta.artist": 1,
        f"layouts.{layout}.x": 1,
        f"layouts.{layout}.y": 1,
        f"layouts.{layout}.version": 1,
    }

    cursor = artbench.find(match, projection=projection, limit=limit)

    pts: list[Point2D] = []
    version: Optional[str] = None

    for doc in cursor:
        layout_block = (doc.get("layouts") or {}).get(layout) or {}
        if version is None:
            version = layout_block.get("version")
        x = layout_block.get("x")
        y = layout_block.get("y")
        if x is None or y is None:
            continue
        pts.append(
            Point2D(
                artwork_key=doc["artwork_key"],
                x=float(x),
                y=float(y),
                artist=((doc.get("meta") or {}).get("artist")),
                class_name=doc.get("class_name"),
                image_url=(build_image_url(request, doc["artwork_key"]) if include_image_url else None),
            )
        )

    # We intentionally do not include image_url per point by default.
    # If needed, the frontend can call /images/{artwork_key} or /artworks/{artwork_key} for details.
    return PointsResponse(layout=layout, version=version, points=pts)


@router.get("/artworks/{artwork_key}")
def artwork_detail(
    request: Request,
    artwork_key: str,
    artbench: Collection = Depends(get_artbench_points),
):
    """Return a single artwork record for the metadata panel.

    We return the stored Mongo document with the large embedding vector removed,
    and we add a renderable image_url.
    """
    projection = {"_id": 0, "embedding.vec": 0}
    doc = artbench.find_one({"artwork_key": artwork_key}, projection=projection)
    if not doc:
        raise HTTPException(status_code=404, detail="Artwork not found")

    doc["image_url"] = build_image_url(request, artwork_key)
    return doc


@router.get("/highlights", response_model=HighlightsResponse)
def highlights(
    layout: LayoutName = Query("tsne_2d"),
    artist: str = Query(..., min_length=1, description="Exact match against meta.artist"),
    artbench: Collection = Depends(get_artbench_points),
):
    """Return artwork_keys to highlight for a given artist.

    Intended usage:
      - client already holds the full point cloud
      - call this endpoint to get the subset of IDs to emphasize
    """
    x_path, y_path = _layout_paths(layout)
    cursor = artbench.find(
        {"meta.artist": artist, x_path: {"$exists": True}, y_path: {"$exists": True}},
        projection={"_id": 0, "artwork_key": 1},
    )
    keys = [d["artwork_key"] for d in cursor]
    return HighlightsResponse(layout=layout, artwork_keys=keys)


@router.get("/facets/artists", response_model=FacetsResponse)
def facet_artists(
    query: Optional[str] = Query(None, min_length=1),
    limit: int = Query(10, ge=1, le=50),
    artbench: Collection = Depends(get_artbench_points),
):
    """Typeahead for artists (value + count)."""
    match: dict[str, Any] = {"meta.artist": {"$exists": True, "$ne": None}}
    if query:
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
        for r in artbench.aggregate(pipeline)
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
    artbench: Collection = Depends(get_artbench_points),
):
    """Return class_name values with counts.

    If embedding/layout filters are provided, counts reflect only that space.
    """
    x_path, y_path = _layout_paths(layout)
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
        for r in artbench.aggregate(pipeline)
        if r.get("_id") is not None
    ]
    return FacetsResponse(field="class_name", query=None, limit=limit, items=items)


@router.get("/facets/spaces", response_model=SpacesResponse)
def facet_spaces(
    layout: LayoutName = Query("tsne_2d"),
    limit: int = Query(50, ge=1, le=200),
    class_name: Optional[str] = Query(
        None, description="Optional class filter (single or CSV list) to restrict returned spaces"
    ),
    artbench: Collection = Depends(get_artbench_points),
):
    """Return available (embedding_model, embedding_rev, layout_version) combinations with counts."""
    x_path, y_path = _layout_paths(layout)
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
    for r in artbench.aggregate(pipeline):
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

    items = [it for it in items if it.embedding_model and it.embedding_rev and it.count > 0]
    return SpacesResponse(layout=layout, limit=limit, items=items)
