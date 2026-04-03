# DEVELOPER_GUIDE.md — NOI UI/API for Extensions

This guide is written so **another AI agent or developer** can extend the app safely and quickly.

---

## A. Core API contracts (Pydantic → UI)

Authoritative models for the current API live in:

- `server/app/v2/schemas.py` (v2 networks + shared types)
- `server/app/routers/latent_art_spaces.py` (latent art spaces v1 schemas)

Frontend components assume these shapes; keep response keys stable when swapping backends.

---

## B. HTTP API surface (current)

### Gallery (`/api/gallery`)
- `GET /random-images` → `[{image_id, title, file_url}]`
- `GET /images/{image_path}` → image bytes

### Latent Art Spaces (`/api/latent-art-spaces`)
- `GET /points` → point cloud for a layout
- `GET /artworks/{artwork_key}` → metadata for one artwork
- `GET /images/{artwork_key}` → image bytes
- `GET /facets/*` → artists/classes/spaces
- `GET /highlights` → highlight IDs

### Networks v2 (`/api/v2/networks`)
- `GET /presets` → available presets
- `GET /facets/relations` → relation facets
- `GET /graph` → artist-only graph sample
- `GET /artists/{artist_id}` → artist metadata
- `GET /artists/{artist_id}/images` → image thumbnails
- `GET /search` → artist search

### Images v2 (`/api/v2/images`)
- `GET /images/{artwork_key}` → image bytes

### Copilot (`/api/chat`)
- `GET /stream?text=...` → `text/event-stream` (mock responses)

---

## C. UI state & data flow

- **Zustand stores**
  - `uiStore`: open/close left/right panels.
  - `sessionStore`: `currentSourceId` (active paper).
  - `designerStore`: latent art spaces selection + metadata panel state.
  - `networkStore`: v2 network preset/relations/seed size + image requirement.

- **Right panel drives the body**  
  Each role’s *Controls* (right panel) set state and call APIs. Body pages subscribe to stores and queries to render results.

- **Fetching helper**  
  `src/api/base.ts` has `j<Response|Promise<Response>>` to do `j(fetch(...))` safely.

- **Gallery tools**  
  Random-image grid only for now; controls are intentionally minimal.

---

## D. Extension examples

### D1. Add a **Networks preset** (v2)

**Backend** — extend `PRESETS`:
```py
# server/app/routers/networks.py
PRESETS["my_preset"] = {
    "label": "My custom preset",
    "rel_keep": ["student_of", "influenced_by"],
    "k_hops": 1,
    "require_images": True,
}
```

**Frontend** — no code changes required; presets are fetched from `/api/v2/networks/presets`.

### D2. Add a **new Role**
1) **Backend:** create `server/app/routers/<role>.py`; register in `app/main.py`.  
2) **Frontend:** add `features/<role>/` with `<Role>Page.tsx` and `<Role>Controls.tsx`.  
3) Add route in `main.tsx`, link in `app/App.tsx`, and `RightSidebar.tsx` branch.  
4) If global selections are needed, add a new `zustand` store in `src/state`.

---

## E. Styling & layout rules

- Keep components small; split by feature: `features/<role>/…`.
- **Right panel** contains controls + Copilot.  
- **Body** renders data; avoid mutating state here.  
- Keep URLs behind `/api/<router>`; no direct DB/file paths in the client.

---

## F. Logging & diagnosis

Use simple tags in the Console:
- **[AI]** request / response
- **[NET]** selections / run submission / results

DevTools → Network: filter by `api/…` to inspect requests.

---

## G. Mock → Real migration

- Replace router internals to call your orchestrator + MongoDB(s).  
- Keep responses compatible with `server/app/v2/schemas.py` and the latent-art-spaces contract.  
- For long jobs, stream run status via WS/SSE; the UI already cleanly separates Controls and Body, so adding a **Run Timeline** panel is straightforward.
