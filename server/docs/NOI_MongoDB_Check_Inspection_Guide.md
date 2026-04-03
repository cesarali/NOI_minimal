# NOI — MongoDB Check & Inspection Guide

This README explains how to **start the NOI MongoDB instance** and **inspect documents** to verify that ArtBench‑10–derived point clouds (embeddings + 2D layouts) were ingested correctly. No recomputation is required.

---

## 1. Purpose

The NOI database stores **one document per artwork** containing:

- File references (no image binaries in MongoDB)
- Metadata (e.g., artist)
- Precomputed visual embeddings (e.g., DINOv2)
- Precomputed 2D layouts (e.g., t‑SNE)

This guide is strictly for **read‑only inspection and sanity checks**.

---

## 2. Start MongoDB (Docker)

MongoDB is scoped to NOI and runs via Docker.

```bash
cd server/data/mongodb
docker compose up -d
```

MongoDB will be available at:

```text
mongodb://localhost:27018
```

(Port 27018 is used to avoid conflicts with local Mongo installations.)

---

## 3. Database & Collections

Core collections used by NOI:

- **Database**: `noi`
- **Artworks (point cloud)**: `artbench_points`
- (Optional, if social graph is enabled later): `entities`, `edges`

Connection parameters used across scripts and the API:

```python
MONGO_URI = "mongodb://localhost:27018"
DB_NAME = "noi"
COLL_NAME = "artbench_points"
```

---

## 4. Inspect via Mongo Shell

Open an interactive shell:

```bash
mongosh mongodb://localhost:27018/noi
```

Basic checks:

```js
use noi

// overall count
db.artbench_points.countDocuments()

// count for a specific class
db.artbench_points.countDocuments({ class_name: "impressionism" })

// fetch one sample (projection keeps it readable)
db.artbench_points.findOne(
  { class_name: "impressionism" },
  {
    _id: 0,
    artwork_key: 1,
    filename: 1,
    class_name: 1,
    "meta.artist": 1,
    "embedding.model": 1,
    "embedding.dim": 1,
    "layouts.tsne_2d": 1
  }
)
```

---

## 5. Inspect via Python (Jupyter / Script)

Minimal read‑only example:

```python
from pymongo import MongoClient

client = MongoClient("mongodb://localhost:27018")
coll = client["noi"]["artbench_points"]

print("Total docs:", coll.count_documents({}))
print("Impressionism docs:", coll.count_documents({"class_name": "impressionism"}))

sample = coll.find_one(
    {"class_name": "impressionism"},
    {
        "_id": 0,
        "artwork_key": 1,
        "filename": 1,
        "class_name": 1,
        "meta.artist": 1,
        "embedding.model": 1,
        "embedding.rev": 1,
        "embedding.dim": 1,
        "layouts.tsne_2d": 1,
    },
)

print(sample)
```

---

## 6. Example Document (Typical Shape)

A typical document stored in `artbench_points` looks like:

```python
{
  "artwork_key": "artbench10:henri-matisse_chrysanthemums-in-a-chinese-vase-1902.jpg",
  "filename": "henri-matisse_chrysanthemums-in-a-chinese-vase-1902.jpg",
  "class_name": "impressionism",
  "meta": {
    "artist": "henri-matisse"
  },
  "embedding": {
    "model": "dinov2_vits14",
    "rev": "torchhub_facebookresearch_dinov2",
    "dim": 384,
    "vec": [ ... ]
  },
  "layouts": {
    "tsne_2d": {
      "x": 27.08329200744629,
      "y": -50.008052825927734,
      "version": "v1",
      "params": {
        "init": "pca",
        "learning_rate": "auto",
        "max_iter": 1500,
        "n_components": 2,
        "perplexity": 30.0,
        "random_state": 0
      }
    }
  }
}
```

Notes:
- `embedding.vec` can be large; most API endpoints omit it by default.
- Layouts are stored under `layouts.<layout_name>` (e.g., `layouts.tsne_2d`, `layouts.umap_2d`).
- Layouts are **versioned** to support multiple runs / embedding versions.

---

## 7. Data Source (No Recompute)

Point-cloud documents are also exported as JSONL snapshots for reproducibility/debugging, e.g.:

```text
server/data/noi_artbench_points_impressionism.jsonl
```

These snapshots typically contain:
- Embeddings (e.g., 384‑D DINOv2 ViT‑S/14)
- Layout coordinates
- Metadata

Re‑running ingestion should perform **idempotent upserts** (existing docs are updated, not duplicated).

---

## 8. Indexes (Already Created / Safe to Recreate)

The following indexes are typically ensured by ingestion scripts:

- `artwork_key` (unique)
- `(dataset, class_name, split_folder)`
- `(embedding.model, embedding.rev)`
- `meta.artist` (useful for filtering / facets)

---

## 9. Design Invariants (Do Not Break)

- Images live on disk; **never store image binaries in MongoDB**
- MongoDB stores **references, vectors, metadata, layouts** only
- Layouts are **precomputed and versioned**, not computed live in the API
- API and frontend are **read‑only consumers** of these artifacts

---

## 10. Status

- ✅ MongoDB running
- ✅ Documents present
- ✅ Embeddings present for ingested items
- ✅ Layouts present for selected layout method
- ✅ FastAPI exposes point-cloud endpoints (filtered by class / embedding version)
