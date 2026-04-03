# Latent Art Spaces API

This document specifies the **read-only backend contract** for the *Latent Art Spaces* feature of NOI. It is intended as a precise handover for frontend agents and other consumers. The API exposes **precomputed 2D latent layouts** of artworks together with lightweight metadata. No embeddings or layouts are computed at request time.

---

## General principles

* **Read-only**: no mutation, no recomputation.
* **Precomputed layouts only**: coordinates are stored offline and served as-is.
* **Images live on disk**: MongoDB stores references (`rel_path`), never image binaries.
* **Stable identifiers**: `artwork_key` is the canonical join key across all endpoints.
* **Frontend responsibility**: rendering, highlighting, filtering logic lives entirely client-side.

Base path:

```
/api/latent-art-spaces
```

---

## 1. GET /points

Returns the full point cloud for a given precomputed 2D layout.

### Query parameters

* `layout` (string, optional, default: `tsne_2d`)

  * Identifies the precomputed layout to use.
  * Currently supported:

    * `tsne_2d`
  * Future layouts (e.g. `umap_2d`) will be added without breaking the schema.

### Response (200)

```json
{
  "layout": "tsne_2d",
  "version": "p30_seed0",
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

* `x`, `y`: precomputed 2D coordinates from `layouts.<layout>.{x,y}`.
* `version`: identifier of the offline layout run (for reproducibility/debugging).
* `points`: unordered list; **ordering must not be relied upon**.
* No embedding vectors are ever included in this response.

### Usage notes (frontend)

* Call this endpoint **once at startup** to load the full particle cloud.
* Keep the data in memory; do not refetch on filtering/highlighting.

---

## 2. GET /artworks/{artwork_key}

Returns the full metadata document for a single artwork.

### Path parameters

* `artwork_key` (string, required)

  * Stable unique identifier, e.g. `artbench10:monet_001.jpg`.

### Response (200)

* JSON document corresponding to the stored MongoDB record.
* Guarantee:

  * Field `embedding.vec` is **excluded** to keep payload size small.

### Errors

* `404 Not Found` if the artwork does not exist.

### Usage notes (frontend)

* Intended for **click / hover** interactions on a single point.
* Use this to populate the metadata panel (textual information, provenance, etc.).

---

## 3. GET /images/{artwork_key}

Streams the image file associated with an artwork.

### Path parameters

* `artwork_key` (string, required)

### Response (200)

* Binary file stream (`FileResponse`).
* Suitable for direct use as an `<img src="...">` URL.

### Errors

* `404 Not Found` if:

  * the artwork does not exist, or
  * the referenced image file is missing on disk.
* `400 Bad Request` if the resolved path is invalid (path traversal protection).

### Server-side resolution

* The image path is resolved as:

  ```
  $NOI_DATA_ROOT / rel_path
  ```
* `NOI_DATA_ROOT` defaults to `server/data` if unset.

### Usage notes (frontend)

* This is the **only supported way** to load images.
* Frontend must not attempt to infer or construct file paths.

---

## 4. GET /facets/artists

Facet / typeahead endpoint for artist-based controls.

### Query parameters

* `query` (string, optional)

  * Case-insensitive substring match.
* `limit` (integer, optional, default: 10, max: 50)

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

* `value`: display label (artist name).
* `count`: number of artworks matching this value.

### Usage notes (frontend)

* Intended for dropdowns and search suggestions.
* Calling this endpoint **must not** trigger reloading of `/points`.

---

## 5. GET /highlights

Returns the set of artworks to highlight within the already-loaded point cloud.

### Query parameters

* `layout` (string, optional, default: `tsne_2d`)
* `artist` (string, required)

  * Exact match against `meta.artist`.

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

* The frontend must:

  1. keep the full point cloud in memory,
  2. call `/highlights`,
  3. visually emphasize points whose `artwork_key` is returned.
* **Points are not removed or filtered out**, only highlighted.

---

## Non-goals (explicit)

* No embedding similarity search.
* No dynamic layout computation.
* No pagination of points.
* No authentication or authorization.

---

## Extension points (future)

* Additional layouts: `umap_2d`, `pca_2d` (same `/points` schema).
* Additional facets: country, institution, year range (same pattern as `/facets/artists`).
* Multiple highlight dimensions (e.g. artist + institution).

All extensions must preserve backward compatibility with the schemas defined above.
