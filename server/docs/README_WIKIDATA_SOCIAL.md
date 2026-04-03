# NOI — Wikidata Social Bootstrap (Artists)

This document describes the **artist social-data bootstrap** that enriches ArtBench artists with **Wikidata profiles** and a **social/relational graph** (entities + edges) in MongoDB.

---

## 1) What we downloaded

Starting point:
- **Mongo collection:** `artbench_points`
- We extract the set of unique `artist_string` values (from ArtBench metadata already ingested).

We then fetch from Wikidata:
1. **Artist QID resolution** (search → pick best match)  
2. **Artist profile** (batch retrieval via Wikidata API)  
3. **Relational edges** (student_of / students / influenced_by / influenced / movement / etc., depending on the script configuration)

---

## 2) Output files (cache/dumps)

These JSONL files are written so the pipeline can **resume** without re-downloading.

Typical locations (your run):
- `server/data/wikidata/wikidata_artists_seed.jsonl`
- `server/data/wikidata/wikidata_qids.jsonl`
- `server/data/wikidata/wikidata_profiles.jsonl` (sometimes named similarly; the key point is: **profiles.jsonl exists** and contains `profile` objects)

### A) Seed file (artist discovery)
One row per discovered artist in ArtBench, with deterministic fallback queries:

```json
{"artist_string":"konstantinos-maleas","n_images":36,"from_metadata":"konstantinos-maleas","wikidata_query":"konstantinos maleas","queries":["konstantinos maleas","konstantinos-maleas","konstantinos maleas painter","konstantinos-maleas painter"],"discovered_at":"2026-01-26T13:01:06.546359+00:00","class_names":["impressionism","post_impressionism"]}
```

### B) QID resolution file
One row per artist_string with the selected Wikidata QID:

```json
{"artist_string":"alfred-freddy-krupa","n_images":4,"wikidata_query":"alfred freddy krupa","from_metadata":"alfred-freddy-krupa","queries":["alfred freddy krupa","alfred-freddy-krupa","alfred freddy krupa painter","alfred-freddy-krupa painter"],"fetched_at":"2026-01-26T13:04:11.428429+00:00","ok":true,"qid":"Q17385549","used_query":"alfred freddy krupa","used_query_rank":1,"label":"Alfred Freddy Krupa","description":"Croatian artist (born 1971)","match":{"type":"label","language":"en","text":"Alfred Freddy Krupa"}}
```

### C) Profiles file
One row per QID with a rich `profile` payload:

```json
{"ok":true,"qid":"Q102071","artist_string":"tove-jansson","score":null,"used_query":"tove jansson","used_query_rank":1,"profile":{"qid":"Q102071","label":"Tove Jansson","dob":["+1914-08-09T00:00:00Z"],"dod":["+2001-06-27T00:00:00Z"],"citizenship":["Finland"],"gender":["female"],"birth_place":["Helsinki"],"death_place":["Helsinki"],"movement":[],"occupation":["painter","writer","illustrator","children's writer","cartoonist","caricaturist","exlibrist","author","draftsperson","muralist"],"educated_at":["Academy of Fine Arts of Helsinki","Konstfack","Läroverket för gossar och flickor"],"awards":["Selma Lagerlöf Prize","Order of the Smile","Pro Finlandia Medal of the Order of the Lion of Finland","Hans Christian Andersen Award"],"member_of":[],"student_of":[],"influenced_by":[],"students":[],"influenced":[],"ids":{"viaf":["111533709"],"ulan":["500490694"],"isni":["0000000121478925"],"gnd":["118920316"],"benezit":[]},"wikipedia_en_title":["Tove Jansson"]},"fetched_at":"2026-01-26T13:08:04.687653+00:00"}
```

---

## 3) MongoDB: where the results live

Connection used throughout:
- `MONGO_URI = "mongodb://localhost:27018"`
- `DB_NAME = "noi"`

Collections:
- `artbench_points`: image-level ArtBench docs (your base dataset)
- `entities`: **graph nodes** (artists + typed nodes such as movements, places, etc.)
- `edges`: **graph edges** (relations between nodes)

### A) entities (artist node)
- `_id` is the **Wikidata QID**, e.g. `"Q102071"`
- `type = "artist"`
- `artist_string` links back to ArtBench
- `profile` contains the downloaded Wikidata info (labels/fields)
- `fetched_at` marks when the profile was fetched

### B) edges (graph edges)
- `_id` is deterministic: `"src|relation|dst"` (prevents duplicates on re-run)
- `src_id` is typically an artist QID
- `relation` is the relation name (`movement`, `student_of`, `influenced_by`, etc.)
- `dst_id` is either another artist QID or a typed node like `movement:impressionism`

---

## 4) How to connect and inspect quickly (copy/paste)

### Connect
```python
from pymongo import MongoClient
from pprint import pprint

client = MongoClient("mongodb://localhost:27018")
db = client["noi"]
entities = db["entities"]
edges = db["edges"]
```

### Show 1 full artist doc (seed artist with profile)
```python
doc = entities.find_one({"type":"artist","artist_string":{"$exists":True},"profile":{"$exists":True}}, projection=None)
pprint(doc, sort_dicts=False)
```

### Show 10 outgoing edges for that artist
```python
qid = doc["_id"]
for e in edges.find({"src_id": qid}, {"_id":0}).limit(10):
    pprint(e, sort_dicts=False)
```

### Count basic stats
```python
print("entities total:", entities.count_documents({}))
print("edges total:", edges.count_documents({}))
print("artists total:", entities.count_documents({"type":"artist"}))
```

---

## 5) Resume vs redo behavior

- Normal runs should **resume**:
  - If a row exists in `wikidata_qids.jsonl` / `wikidata_profiles.jsonl`, it will not be fetched again.
  - Mongo upserts are deterministic and safe to re-run.

- “Redo everything” should be **opt-in**:
  - Delete JSONL caches + optionally drop Mongo collections before re-ingesting.
  - Use only when you intentionally want to rebuild from scratch.

---

## 6) How this connects to the NOI graph UI

- The UI graph uses:
  - `entities` to render nodes (artists, movements, places, etc.)
  - `edges` to render links with relation types
- Artist images are still served from ArtBench (`artbench_points`) and joined via `artist_string`.
