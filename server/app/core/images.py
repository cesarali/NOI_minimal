"""server/app/core/images.py

Unified image serving for NOI API v2.

Problem we are solving
----------------------
In v1, images were served in two different ways:
  (a) via a mounted static directory (/static/artbench/...) derived from
      an absolute path on disk
  (b) via an API endpoint (/api/latent-art-spaces/images/{artwork_key})

This breaks easily when:
  - ARTBENCH_ROOT changes between machines
  - the frontend guesses path patterns
  - new datasets are added with different roots

v2 rule
-------
The backend always provides a renderable URL. The UI never constructs paths.
This module provides:
  - a single streaming endpoint: /api/v2/images/{artwork_key}
  - a helper that returns that URL for any artwork_key
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pymongo.collection import Collection

from .db import get_artbench_points

router = APIRouter()


def build_image_url(request: Request, artwork_key: str) -> str:
    """Return an absolute URL for streaming an artwork image.

    Use this in any response model (points, thumbnails, details).
    """
    # request.base_url already includes scheme/host/port.
    return str(request.base_url).rstrip("/") + f"/api/v2/images/{artwork_key}"


def _resolve_image_path(rel_path: str, image_root: Optional[str]) -> Optional[Path]:
    """Resolve rel_path into an existing file on disk.

    The ArtBench ingestion stores rel_path as a path relative to some root.
    We try root candidates in a deterministic order:
      1) $NOI_DATA_ROOT (if set)
      2) Mongo doc's image_root field (if present)
      3) fallback: server/data

    Security: we prevent path traversal by requiring the final resolved path
    to stay inside the chosen root.
    """
    rel = Path(rel_path)
    if rel.is_absolute() or ".." in rel.parts:
        return None

    root_candidates: list[Path] = []
    data_root_env = os.getenv("NOI_DATA_ROOT")
    if data_root_env:
        root_candidates.append(Path(data_root_env))
    if image_root:
        root_candidates.append(Path(image_root))
    root_candidates.append(Path("server/data"))

    for root in root_candidates:
        root_resolved = root.resolve()
        candidate = (root_resolved / rel).resolve()
        if root_resolved not in candidate.parents and candidate != root_resolved:
            continue
        if candidate.exists():
            return candidate
    return None


@router.get("/images/{artwork_key}")
def stream_image(
    artwork_key: str,
    request: Request,
    artbench: Collection = Depends(get_artbench_points),
):
    """Stream the image file for an ArtBench entry.

    This is the one endorsed mechanism for loading images in the UI.
    If this endpoint returns 200, <img src="..."> will render.
    """
    doc = artbench.find_one(
        {"artwork_key": artwork_key},
        projection={"_id": 0, "rel_path": 1, "image_root": 1},
    )
    if not doc or not doc.get("rel_path"):
        raise HTTPException(status_code=404, detail="Image path not found")

    img_path = _resolve_image_path(doc["rel_path"], doc.get("image_root"))
    if img_path is None:
        raise HTTPException(status_code=404, detail="Image file missing on disk")

    return FileResponse(img_path)
