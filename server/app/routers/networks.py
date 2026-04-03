"""server/app/routers/networks.py

Networks (v2) — artist social graph with robust image joining.

What this router is for
-----------------------
- Serve a graph (nodes + edges) from MongoDB collections: entities, edges.
- Provide artist detail and image thumbnails by joining to ArtBench (artbench_points) via artist_string.

Why v2 exists
-------------
v1 accumulated multiple endpoints with overlapping behavior.
v2 introduces:
  - one graph endpoint with a *single query object* (GraphQuery)
  - facet endpoints that tell the UI what relation types/presets exist
  - a single image URL rule (always uses /api/v2/images/...)

Network selection
-----------------
To "select between networks" we do not create separate hardcoded endpoints.
Instead we provide presets and query parameters:
  - preset: named configuration (e.g. 'artist_social')
  - rel_keep: which relations are included
  - class_name: optional class filter defining "artists with images" in a particular class (impressionism, post_impressionism)
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pymongo.collection import Collection

from ..core.db import get_artbench_points, get_edges, get_entities
from ..core.images import build_image_url
from ..core.schemas import (
    ArtistDetailResponse,
    ArtistImagesResponse,
    ArtistImageItem,
    ArtistRef,
    FacetItem,
    FacetsResponse,
    GraphEdge,
    GraphNode,
    GraphQuery,
    GraphResponse,
)

router = APIRouter()


# -----------------------------
# Presets (minimal, extendable)
# -----------------------------

PRESETS: Dict[str, Dict[str, Any]] = {
    "artist_social": {
        "label": "Artist social (students/influence)",
        "rel_keep": ["student_of", "students", "influenced_by", "influenced"],
        "k_hops": 1,
        "require_images": True,
    }
}


def _artist_has_images(
    artbench: Collection,
    artist_string: Optional[str],
    class_name: Optional[str] = None,
) -> bool:
    """Return True if an ArtBench artist has at least one image.

    This is the join that drives: 
      - 'has_images' badge on graph nodes
      - seed selection for sampling graphs with images

    Note: for now this is a simple count_documents(..., limit=1). For large graphs,
    you may cache results or precompute an index collection.
    """
    if not artist_string:
        return False
    q: Dict[str, Any] = {"meta.artist": artist_string}
    if class_name:
        q["class_name"] = class_name
    return artbench.count_documents(q, limit=1) > 0


def _first_artwork_key_for_artist(
    artbench: Collection,
    artist_string: str,
    class_name: Optional[str] = None,
) -> Optional[str]:
    q: Dict[str, Any] = {"meta.artist": artist_string}
    if class_name:
        q["class_name"] = class_name
    d = artbench.find_one(q, projection={"_id": 0, "artwork_key": 1})
    return d.get("artwork_key") if d else None


def _serialize_artist_node(
    request: Request,
    artbench: Collection,
    doc: Dict[str, Any],
    class_name: Optional[str] = None,
) -> GraphNode:
    artist_string = doc.get("artist_string")
    has_images = _artist_has_images(artbench, artist_string, class_name=class_name)

    image_url: Optional[str] = None
    if has_images and artist_string:
        k = _first_artwork_key_for_artist(artbench, artist_string, class_name=class_name)
        if k:
            image_url = build_image_url(request, k)

    return GraphNode(
        id=doc.get("_id"),
        label=doc.get("label"),
        type=doc.get("type"),
        has_images=has_images,
        image_url=image_url,
        meta={
            "artist_string": artist_string,
        },
    )


@router.get("/presets", response_model=FacetsResponse)
def presets():
    """Return available network presets as a facet-like list."""
    items = [FacetItem(value=k, count=0) for k in sorted(PRESETS.keys())]
    return FacetsResponse(field="preset", query=None, limit=len(items), items=items)


@router.get("/facets/relations", response_model=FacetsResponse)
def facet_relations(
    limit: int = Query(50, ge=1, le=200),
    entities: Collection = Depends(get_entities),
    edges: Collection = Depends(get_edges),
):
    """Return relation types with counts.

    This is the backend-powered dropdown for 'which relations should the network include?'
    """
    # We count edges as stored (not deduplicating). This matches your current edges schema.
    pipeline = [
        {"$group": {"_id": "$relation", "count": {"$sum": 1}}},
        {"$sort": {"count": -1, "_id": 1}},
        {"$limit": limit},
    ]
    items = [
        FacetItem(value=str(r["_id"]), count=int(r["count"]))
        for r in edges.aggregate(pipeline)
        if r.get("_id") is not None
    ]
    return FacetsResponse(field="relation", query=None, limit=limit, items=items)


@router.get("/graph", response_model=GraphResponse)
def graph(
    request: Request,
    seed_n: int = Query(100, ge=1, le=1000),
    k_hops: int = Query(1, ge=0, le=2),
    rel: list[str] = Query(default=None, description="Relations to keep (repeat query param)."),
    preset: Optional[str] = Query(None, description="Optional preset name."),
    require_images: bool = Query(True, description="If true, seeds are chosen among artists with images."),
    class_name: Optional[str] = Query(None, description="Optional class filter for defining 'has images'."),
    max_edges: int = Query(5000, ge=100, le=50000),
    entities: Collection = Depends(get_entities),
    edges: Collection = Depends(get_edges),
    artbench: Collection = Depends(get_artbench_points),
):
    """Return an artist-only graph sample.

    Behavior (conceptual):
      1) pick seed artists (optionally: only those with images)
      2) expand by k_hops over rel_keep
      3) return the induced subgraph (nodes + filtered edges)

    This endpoint is the backbone for 'choose network' and 'highlight by selection'.
    """
    q = GraphQuery(
        preset=preset,
        seed_n=seed_n,
        k_hops=k_hops,
        rel_keep=rel or [],
        require_images=require_images,
        class_name=class_name,
        max_edges=max_edges,
    )

    # apply preset defaults
    if q.preset:
        p = PRESETS.get(q.preset)
        if not p:
            raise HTTPException(status_code=400, detail=f"Unknown preset: {q.preset}")
        if not q.rel_keep:
            q.rel_keep = list(p.get("rel_keep") or [])
        q.k_hops = int(p.get("k_hops", q.k_hops))
        q.require_images = bool(p.get("require_images", q.require_images))

    rel_keep = set(q.rel_keep)
    if not rel_keep:
        # if user passes nothing, fall back to a safe default
        rel_keep = set(PRESETS["artist_social"]["rel_keep"])

    # 1) pick seeds
    seed_docs = entities.aggregate(
        [
            {"$match": {"type": "artist", "artist_string": {"$exists": True, "$ne": ""}}},
            {"$sample": {"size": q.seed_n * 10}},
            {"$project": {"_id": 1, "label": 1, "artist_string": 1}},
        ]
    )

    seeds: list[str] = []
    for d in seed_docs:
        if not q.require_images:
            seeds.append(d["_id"])
        else:
            if _artist_has_images(artbench, d.get("artist_string"), class_name=q.class_name):
                seeds.append(d["_id"])
        if len(seeds) >= q.seed_n:
            break

    if not seeds:
        # This indicates your join does not find images for the requested scope.
        raise HTTPException(status_code=404, detail="No seed artists found for the current filters")

    # 2) expand by hops over rel_keep, restricting to artists
    frontier = set(seeds)
    node_ids = set(seeds)

    for _ in range(q.k_hops):
        if not frontier:
            break
        cur = list(frontier)
        frontier = set()

        cur_edges = edges.find(
            {
                "relation": {"$in": list(rel_keep)},
                "$or": [{"src_id": {"$in": cur}}, {"dst_id": {"$in": cur}}],
            },
            {"src_id": 1, "dst_id": 1, "relation": 1, "weight": 1},
        )

        cand = set()
        for e in cur_edges:
            s, t = e.get("src_id"), e.get("dst_id")
            if s:
                cand.add(s)
            if t:
                cand.add(t)

        artist_ids = set(
            d["_id"]
            for d in entities.find({"_id": {"$in": list(cand)}, "type": "artist"}, {"_id": 1})
        )

        new_nodes = artist_ids - node_ids
        node_ids |= artist_ids
        frontier |= new_nodes

    # 3) edge set: induced subgraph, relation filtered, aggregated
    edge_cursor = edges.find(
        {
            "relation": {"$in": list(rel_keep)},
            "src_id": {"$in": list(node_ids)},
            "dst_id": {"$in": list(node_ids)},
        },
        {"src_id": 1, "dst_id": 1, "relation": 1, "weight": 1},
    )

    agg = defaultdict(float)
    for e in edge_cursor:
        s, t = e.get("src_id"), e.get("dst_id")
        r = e.get("relation")
        w = float(e.get("weight") or 1.0)
        if not s or not t or s == t:
            continue
        agg[(s, t, r)] += w
        if len(agg) >= q.max_edges:
            break

    edges_out = [GraphEdge(src_id=s, dst_id=t, relation=r, weight=w) for (s, t, r), w in agg.items()]

    nodes_out = [
        _serialize_artist_node(request, artbench, d, class_name=q.class_name)
        for d in entities.find({"_id": {"$in": list(node_ids)}, "type": "artist"})
    ]

    return GraphResponse(preset=q.preset, seed_ids=seeds, nodes=nodes_out, edges=edges_out)


@router.get("/artists/{artist_id}", response_model=ArtistDetailResponse)
def artist_detail(
    request: Request,
    artist_id: str,
    entities: Collection = Depends(get_entities),
    artbench: Collection = Depends(get_artbench_points),
):
    doc = entities.find_one({"_id": artist_id, "type": "artist"})
    if not doc:
        raise HTTPException(status_code=404, detail="Artist not found")

    artist_string = doc.get("artist_string")
    has_images = _artist_has_images(artbench, artist_string)

    thumb_url: Optional[str] = None
    if has_images and artist_string:
        k = _first_artwork_key_for_artist(artbench, artist_string)
        if k:
            thumb_url = build_image_url(request, k)

    artist = ArtistRef(
        artist_id=doc["_id"],
        label=doc.get("label"),
        has_images=has_images,
        image_url=thumb_url,
    )

    facts = {
        k: v
        for k, v in doc.items()
        if k
        in {
            "date_of_birth",
            "date_of_death",
            "place_of_birth",
            "citizenship",
            "movement",
            "gender",
        }
        and v is not None
    }

    return ArtistDetailResponse(artist=artist, facts=facts)


@router.get("/artists/{artist_id}/images", response_model=ArtistImagesResponse)
def artist_images(
    request: Request,
    artist_id: str,
    limit: int = Query(24, ge=1, le=100),
    entities: Collection = Depends(get_entities),
    artbench: Collection = Depends(get_artbench_points),
):
    artist = entities.find_one({"_id": artist_id, "type": "artist"})
    if not artist:
        raise HTTPException(status_code=404, detail="Artist not found")

    artist_string = artist.get("artist_string")
    if not artist_string:
        return ArtistImagesResponse(items=[])

    docs = artbench.find({"meta.artist": artist_string}, projection={"_id": 0, "artwork_key": 1, "filename": 1, "meta": 1}).limit(limit)

    items = []
    for d in docs:
        k = d.get("artwork_key")
        if not k:
            continue
        items.append(
            ArtistImageItem(
                artwork_key=k,
                filename=d.get("filename"),
                image_url=build_image_url(request, k),
                meta=d.get("meta") or {},
            )
        )

    return ArtistImagesResponse(items=items)


@router.get("/search")
def search_artists(
    q: str,
    limit: int = Query(20, ge=1, le=50),
    entities: Collection = Depends(get_entities),
    artbench: Collection = Depends(get_artbench_points),
):
    cursor = entities.find({"type": "artist", "label": {"$regex": q, "$options": "i"}}).limit(limit)
    artists = []
    for d in cursor:
        artists.append(
            {
                "id": d["_id"],
                "label": d.get("label"),
                "has_images": _artist_has_images(artbench, d.get("artist_string")),
            }
        )
    return {"artists": artists}
