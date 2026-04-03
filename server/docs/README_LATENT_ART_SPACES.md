# Latent Art Spaces API

This document specifies the **read-only backend contract** for the *Latent Art Spaces* feature of NOI. It is intended as a precise handover for frontend agents and other consumers. The API exposes **precomputed 2D latent layouts** of artworks together with lightweight metadata. **No embeddings or layouts are computed at request time.**

---

## General principles

- **Read-only**: no mutation, no recomputation.
- **Precomputed layouts only**: coordinates are stored offline and served as-is.
- **Images live on disk**: MongoDB stores references (`rel_path`), never image binaries.
- **Stable identifiers**: `artwork_key` is the canonical join key across all endpoints.
- **Filtering may be server-side or client-side**: the API supports server-side filtering (class/embedding/layout version). The frontend may still cache point clouds client-side if desired.

Base path:

```text
/api/latent-art-spaces
```

---

## 1. GET /points

Returns a point cloud for a given precomputed 2D layout. By default this can be the full cloud; optional query parameters allow server-side filtering by **class** and by **embedding/layout versions**.

### Query parameters

- `layout` (string, optional, default: `tsne_2d`)
  - Identifies the precomputed layout to use.
  - Supported:
    - `tsne_2d`
    - `umap_2d` (may be absent if not computed yet)
- `limit` (integer, optional, default: 10000)
  - Upper bound on number of points returned.
- `class_name` (string, optional)
  - Filter by class.
  - Accepts a single value or CSV list:
    - `impressionism`
    - `impressionism,post_impressionism`
- `embedding_model` (string, optional)
  - Filter by `embedding.model`.
- `embedding_rev` (string, optional)
  - Filter by `embedding.rev`.
- `layout_version` (string, optional)
  - Filter by `layouts.<layout>.version` (layout run identifier).

### Response (200)

```json
{
  "layout": "tsne_2d",
  "version": "v1",
  "points": [
    {
      "artwork_key": "artbench10:monet_001.jpg",
      "x": 1.25,
      "y": -3.5,
      "artist": "Claude Monet",
      "filename": "monet_001.jpg",
      "class_name": "impressionism"
    }
  ]
}
```

### Semantics

- `x`, `y`: precomputed 2D coordinates from `layouts.<layout>.{x,y}`.
- `version`: identifier of the offline layout run (for reproducibility/debugging); this corresponds to `layouts.<layout>.version` for returned points.
- `points`: unordered list; **ordering must not be relied upon**.
- No embedding vectors are ever included in this response.

### Usage notes (frontend)

Two supported frontend patterns:

1) **Load-one-cloud pattern (server-side selection)**  
   - Use `/facets/spaces` + `/facets/classes` to populate dropdowns.
   - Fetch `/points` whenever selection changes (layout / embedding rev / class).

2) **Cache-full-cloud pattern (client-side filtering/highlighting)**  
   - Fetch `/points` once (without filters) and cache.
   - Filter/highlight in the client without refetching.
   - This can be memory-heavy for large clouds.

Both are valid; the recommended approach for multiple classes/versions is pattern (1).

---

## 2. GET /artworks/{artwork_key}

Returns the full metadata document for a single artwork.

### Path parameters

- `artwork_key` (string, required)
  - Stable unique identifier, e.g. `artbench10:monet_001.jpg`.

### Response (200)

- JSON document corresponding to the stored MongoDB record.
- Guarantee: field `embedding.vec` is **excluded** to keep payload size small.

### Errors

- `404 Not Found` if the artwork does not exist.

### Usage notes (frontend)

- Intended for **click / hover** interactions on a single point.
- Use this to populate the metadata panel (textual information, provenance, etc.).

---

## 3. GET /images/{artwork_key}

Streams the image file associated with an artwork.

### Path parameters

- `artwork_key` (string, required)

### Response (200)

- Binary file stream (`FileResponse`).
- Suitable for direct use as an `<img src="...">` URL.

### Errors

- `404 Not Found` if:
  - the artwork does not exist, or
  - the referenced image file is missing on disk.
- `400 Bad Request` if the resolved path is invalid (path traversal protection).

### Server-side resolution

- The image path is resolved as:

```text
$NOI_DATA_ROOT / rel_path
```

- `NOI_DATA_ROOT` defaults to `server/data` if unset.

### Usage notes (frontend)

- This is the **only supported way** to load images.
- Frontend must not attempt to infer or construct file paths.

---

## 4. GET /facets/artists

Facet / typeahead endpoint for artist-based controls.

### Query parameters

- `query` (string, optional)
  - Case-insensitive substring match.
- `limit` (integer, optional, default: 10, max: 50)

### Response (200)

```json
{
  "field": "meta.artist",
  "query": "mon",
  "limit": 10,
  "items": [
    { "value": "Claude Monet", "count": 123 },
    { "value": "Edouard Manet", "count": 52 }
  ]
}
```

### Semantics

- `value`: display label (artist name).
- `count`: number of artworks matching this value.

### Usage notes (frontend)

- Intended for dropdowns and search suggestions.
- This endpoint **does not require** reloading `/points` unless the UI wants to filter by artist (which is currently not a `/points` filter).

---

## 5. GET /facets/classes (NEW)

Facet endpoint for available `class_name` values (with counts). This is intended to populate a **Class** dropdown.

### Query parameters

- `layout` (string, optional, default: `tsne_2d`)
- `limit` (integer, optional, default: 50, max: 200)
- `embedding_model` (string, optional)
- `embedding_rev` (string, optional)
- `layout_version` (string, optional)

If embedding/layout params are provided, counts reflect the selected space.

### Response (200)

```json
{
  "field": "class_name",
  "query": null,
  "limit": 50,
  "items": [
    { "value": "impressionism", "count": 5000 },
    { "value": "post_impressionism", "count": 6000 }
  ]
}
```

---

## 6. GET /facets/spaces (NEW)

Facet endpoint for available **spaces** (embedding version + layout version) for a given layout. This is intended to populate a **Space / Embedding version** dropdown.

### Query parameters

- `layout` (string, optional, default: `tsne_2d`)
- `limit` (integer, optional, default: 50, max: 200)
- `class_name` (string, optional)
  - Optional class filter (single or CSV list) to restrict which spaces are returned.

### Response (200)

```json
{
  "layout": "tsne_2d",
  "limit": 50,
  "items": [
    {
      "embedding_model": "dinov2_vits14",
      "embedding_rev": "torchhub_facebookresearch_dinov2",
      "layout": "tsne_2d",
      "layout_version": "v1",
      "count": 6000
    }
  ]
}
```

### Usage notes (frontend)

Recommended selection flow:

1. Load spaces: `/facets/spaces?layout=...`
2. Pick one space; then load classes restricted to that space:
   `/facets/classes?layout=...&embedding_model=...&embedding_rev=...&layout_version=...`
3. Fetch points using the selected parameters:
   `/points?layout=...&embedding_model=...&embedding_rev=...&layout_version=...&class_name=...`

---

## 7. GET /highlights

Returns the set of artworks to highlight within an already-loaded point cloud.

### Query parameters

- `layout` (string, optional, default: `tsne_2d`)
- `artist` (string, required)
  - Exact match against `meta.artist`.

### Response (200)

```json
{
  "layout": "tsne_2d",
  "artist": "Claude Monet",
  "artwork_keys": [
    "artbench10:monet_001.jpg",
    "artbench10:monet_002.jpg"
  ]
}
```

### Usage notes (frontend)

- The frontend must:
  1. keep the relevant point cloud in memory,
  2. call `/highlights`,
  3. visually emphasize points whose `artwork_key` is returned.
- **Points are not removed or filtered out**, only highlighted.

---

## Non-goals (explicit)

- No embedding similarity search.
- No dynamic layout computation.
- No pagination-by-cursor (only a simple `limit` cap).
- No authentication or authorization.

---

## Extension points (future)

- Additional layouts: `pca_2d` (same `/points` schema).
- Additional facets: country, institution, year range (same pattern as `/facets/artists`).
- Artist filtering in `/points` (if needed) could be added as an optional query param without breaking the schema.
- Multiple highlight dimensions (e.g. artist + institution).

All extensions must preserve backward compatibility with the schemas defined above.
