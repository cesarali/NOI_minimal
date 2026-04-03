# NOI

Network of Impressionism.

App for three roles:

1. **Gallery View** — browse and inspect artworks from ArtBench
2. **Latent Art Spaces** — study precomputed latent spaces from image analysis
3. **Networks** — explore artist social graphs + images (API v2)

> This scaffold uses **real data contracts** with precomputed representations. No embeddings or layouts are computed at runtime.

---

## Project structure

Directory-only tree (excludes `.git`, `client/node_modules`, `.venv`, and common cache/build dirs):

```
NOI_beta
|-- bitacora
|   `-- 2026
|       `-- January
|-- client
|   `-- src
|       |-- api
|       |-- app
|       |-- components
|       |   `-- copilot
|       |-- features
|       |   |-- gallery
|       |   |-- latentartspaces
|       |   `-- networks
|       `-- state
|-- research
|   `-- notebooks
|       |-- data
|       |   `-- wikiart_cache_nb
|       `-- image_processing
`-- server
    |-- app
    |   |-- routers
    |   `-- static
    |-- data
    |   |-- artbench-10-imagefolder-split-full
    |   |   |-- test
    |   |   |   |-- art_nouveau
    |   |   |   |-- baroque
    |   |   |   |-- surrealism
    |   |   |   `-- ukiyo_e
    |   |   `-- train
    |   |       |-- art_nouveau
    |   |       |-- baroque
    |   |       |-- surrealism
    |   |       `-- ukiyo_e
    |   |-- mongodb
    |   `-- wikiart_cache_nb
    |       `-- _artscraper_tmp
    |-- docs
    |-- notebooks
    `-- tests
```

## 1) Requirements

* **Node.js** 18+ (recommended 20+)
* **Python** 3.10–3.12
* **pip** and `venv`
* **MongoDB** (Docker recommended)

---

## 2) Getting started

### Server (FastAPI)

```bash
cd server
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements.txt
```

Set the data root for image serving (important):

```bash
export NOI_DATA_ROOT="$(pwd)/data"

```

Set configs as mutable:

```bash
export NOI_CONFIG_EDIT_ENABLED=true

```


Run the API:

```bash
  uvicorn app.main:app --reload
# -> http://localhost:8000
# Docs: http://localhost:8000/docs
```

If you want to edit/save full agent/chat-engine/museum JSON configs from the ArtChat UI, enable config editing:

```bash
export NOI_CONFIG_EDIT_ENABLED=true
uvicorn app.main:app --reload
```

Greeter text for `/api/chat/stream_mcp_v2?role=greeter` is config-driven.  
Set these keys in selected config metadata (agent first, then chat engine fallback):

```json
{
  "metadata": {
    "greeter_lines": [
      "Hello from my config line 1.",
      "Hello from my config line 2."
    ]
  }
}
```

---

### Client (Vite + React)

```bash
cd client
npm i
npm run dev
# -> http://localhost:5173
```

The client dev server proxies `/api` and `/static` to FastAPI.

---


## 3) Latent Art Spaces (NOI core feature)

NOI exposes a **read-only API** for interacting with precomputed latent spaces of artworks.

* Layouts (e.g. t-SNE) are computed **offline**
* MongoDB stores metadata + coordinates
* Images are streamed from disk via the API

Key endpoints (served under `/api/latent-art-spaces`):

* `GET /points` — load the full 2D point cloud
* `GET /artworks/{artwork_key}` — fetch metadata for one artwork
* `GET /images/{artwork_key}` — stream the image file
* `GET /facets/artists` — artist typeahead / dropdown
* `GET /highlights` — return artwork keys to highlight in the scatter plot

These endpoints are documented in detail in:

```
server/docs/README_LATENT_ART_SPACES.md
http://localhost:8000/docs#/
```

---

## 4) Notes

* Images are **not** stored in MongoDB.
* The backend never computes embeddings or layouts at request time.
* Frontend code should treat the API as an immutable contract.


## 5) Typical flows

### Gallery View
- Body fetches random images from `/api/gallery/random-images` and renders them.

### Networks
- Controls + body load graphs and artist details via `/api/v2/networks/*` (graph, presets, relations, search).

---

## 5) Troubleshooting

- **PDF not rendering**
  - Ensure client depends on `pdfjs-dist@3.11.174` and `react-pdf@7.x`.
  - Console should show logs `[PDF] viewer loading:` and `loaded pages:`.  
  - If pdf.js fails, the viewer auto-falls back to an inline `<iframe>`.

- **No server responses**
  - Confirm `uvicorn app.main:app --reload` and that the client’s proxy points to `http://localhost:8000`.
