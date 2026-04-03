"""NOI API v2 Pydantic schemas.

These models are the public contract between FastAPI and the React frontend.
They intentionally avoid exposing raw MongoDB documents.

Contract principles:
  - Stable identifiers: artwork_key (ArtBench image-level), artist_id (Wikidata QID)
  - Images: backend provides a renderable image_url; the frontend never constructs filesystem paths
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

LayoutName = Literal["tsne_2d", "umap_2d"]


# -----------------------------
# Core references
# -----------------------------

class ArtworkRef(BaseModel):
    """Minimal reference to an artwork entry that can be highlighted or clicked."""

    artwork_key: str = Field(..., description="Canonical join key across latent spaces and image serving")
    filename: Optional[str] = None
    artist: Optional[str] = Field(default=None, description="Human-readable artist name (from ArtBench meta)")
    class_name: Optional[str] = None
    image_url: Optional[str] = Field(default=None, description="Renderable URL for an image")


class ArtistRef(BaseModel):
    """Minimal reference to an artist node in the social graph."""

    artist_id: str = Field(..., description="Wikidata QID stored as entities._id")
    label: Optional[str] = None
    has_images: Optional[bool] = None
    image_url: Optional[str] = Field(default=None, description="Optional representative thumbnail URL")


# -----------------------------
# Latent spaces
# -----------------------------

class Point2D(BaseModel):
    artwork_key: str
    x: float
    y: float
    artist: Optional[str] = None
    class_name: Optional[str] = None
    image_url: Optional[str] = None


class PointsResponse(BaseModel):
    layout: LayoutName
    version: Optional[str] = None
    points: List[Point2D]


class HighlightsResponse(BaseModel):
    """IDs to highlight in an already-loaded view."""

    layout: LayoutName
    artwork_keys: List[str]


# -----------------------------
# Facets
# -----------------------------

class FacetItem(BaseModel):
    value: str
    count: int


class FacetsResponse(BaseModel):
    field: str
    query: Optional[str] = None
    limit: int
    items: List[FacetItem]


class SpaceFacetItem(BaseModel):
    embedding_model: str
    embedding_rev: str
    layout: LayoutName
    layout_version: Optional[str] = None
    count: int


class SpacesResponse(BaseModel):
    layout: LayoutName
    limit: int
    items: List[SpaceFacetItem]


# -----------------------------
# Networks
# -----------------------------

class GraphNode(BaseModel):
    id: str
    label: Optional[str] = None
    type: Optional[str] = None
    has_images: Optional[bool] = None
    image_url: Optional[str] = None
    meta: Dict[str, Any] = Field(default_factory=dict)


class GraphEdge(BaseModel):
    src_id: str
    dst_id: str
    relation: Optional[str] = None
    weight: float = 1.0


class GraphResponse(BaseModel):
    preset: Optional[str] = None
    seed_ids: List[str] = Field(default_factory=list)
    nodes: List[GraphNode]
    edges: List[GraphEdge]


class GraphQuery(BaseModel):
    """Query object driving graph sampling and filtering."""

    preset: Optional[str] = Field(
        default=None,
        description="Named configuration preset (e.g., 'artist_social'). If set, overrides some fields.",
    )
    seed_n: int = Field(default=100, ge=1, le=1000)
    k_hops: int = Field(default=1, ge=0, le=2)
    rel_keep: List[str] = Field(default_factory=list)
    require_images: bool = Field(default=True, description="If true, seeds are chosen among artists with images")
    class_name: Optional[str] = Field(default=None, description="Optional class filter to define 'has images'")
    max_edges: int = Field(default=5000, ge=100, le=50000)


# -----------------------------
# Artist detail
# -----------------------------

class ArtistFacts(BaseModel):
    date_of_birth: Optional[str] = None
    date_of_death: Optional[str] = None
    place_of_birth: Optional[Any] = None
    citizenship: Optional[Any] = None
    movement: Optional[Any] = None
    gender: Optional[Any] = None


class ArtistDetailResponse(BaseModel):
    artist: ArtistRef
    facts: Dict[str, Any] = Field(default_factory=dict)


class ArtistImageItem(BaseModel):
    artwork_key: str
    filename: Optional[str] = None
    image_url: str
    meta: Dict[str, Any] = Field(default_factory=dict)


class ArtistImagesResponse(BaseModel):
    items: List[ArtistImageItem]


# -----------------------------
# Artwork enrichment (Wikidata)
# -----------------------------

class ArtworkEnrichmentResponse(BaseModel):
    """Merged view: ArtBench base doc + (optional) Wikidata artwork profile."""

    artwork: Dict[str, Any]
    wikidata_artwork: Optional[Dict[str, Any]] = None
