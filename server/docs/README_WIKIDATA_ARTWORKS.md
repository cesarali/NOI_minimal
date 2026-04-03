# NOI — Wikidata Artwork Bootstrap (ArtBench Image Entries)

This document describes the **artwork-level Wikidata bootstrap** that attempts to link **ArtBench image entries** to **Wikidata artwork items** and store metadata in MongoDB for downstream analytics (timelines, collections, locations, materials, etc.).

---

## 1) What we downloaded

Starting point:
- **Mongo collection:** `artbench_points` (image-level docs)
- Each doc has (at minimum): `artwork_key`, `filename`, `artist_string`, plus a `meta` object populated from the ArtBench CSV.

Process:
1. **Discover** a sample (default: 6000 docs) and generate a seed row per artwork entry
2. **Resolve QIDs** via Wikidata search using a title guess + artist constraint
3. **Fetch profiles** for resolved QIDs in batches using the Wikidata API
4. **Ingest** into separate collections (`artwork_entities`, `artwork_edges`)

Important result from your run:
- 6000 discovered seeds
- **444** ArtBench entries matched (ok profiles ingested)
- 403 unique artwork QIDs (profiles cache rows)

---

## 2) Output files (cache/dumps)

Your run wrote:

- `server/data/wikidata/wikidata_artworks_seed.jsonl`  (6000 rows)
- `server/data/wikidata/wikidata_artwork_qids.jsonl`   (6000 rows)
- `server/data/wikidata/wikidata_artwork_profiles.jsonl` (403 rows)

### A) Seed file (artwork discovery)
One row per artwork entry sampled from `artbench_points`:

```json
{"artwork_key":"artbench10:paul-albert-besnard_womans-head-1922.jpg","filename":"paul-albert-besnard_womans-head-1922.jpg","class_name":"impressionism","split_folder":"train","artist_string":"paul-albert-besnard","artist_qid":"Q424348","artist_label":"Paul-Albert Besnard","wikiart_url":"https://uploads1.wikiart.org/00272/images/paul-albert-besnard/albert-besnard-woman-s-head-1922-420-art-institute-of-chicago.jpg","title_guess":"womans head 1922","queries":["womans head 1922","womans head 1922 Paul-Albert Besnard","womans head 1922 by Paul-Albert Besnard","\"womans head 1922\" Paul-Albert Besnard"],"discovered_at":"2026-01-26T16:08:06.443372+00:00","class_names":["impressionism"]}
```

### B) QID file (resolution results)
One row per seed artwork. Example failure (no validated candidate):

```json
{"artwork_key":"artbench10:adam-baltatu_autumn-still-life.jpg","filename":"adam-baltatu_autumn-still-life.jpg","class_name":"impressionism","split_folder":"test","artist_string":"adam-baltatu","artist_qid":"Q18538495","wikiart_url":"https://uploads0.wikiart.org/images/adam-baltatu/autumn-still-life.jpg","title_guess":"autumn still life","queries":["autumn still life","autumn still life Adam Bălțatu","autumn still life by Adam Bălțatu","\"autumn still life\" Adam Bălțatu"],"fetched_at":"2026-01-26T17:20:48.130018+00:00","ok":false,"error":"No validated candidate for query='autumn still life'"}
```

### C) Profiles file (resolved artworks)
One row per resolved Wikidata artwork QID:

```json
{"ok":true,"qid":"Q102180209","profile":{"qid":"Q102180209","label":"Dutch Interior","wikipedia_en_title":[],"inception":["+1915-01-01T00:00:00Z"],"creator_labels":["Salvador Dalí"],"collection_labels":["Dalí Theatre and Museum"],"location_labels":["Dalí Theatre and Museum"],"country_labels":[],"genre_labels":[],"material_labels":["oil paint","canvas"],"depicts_labels":[],"instance_of_labels":["painting"],"inventory":[],"image":[]},"fetched_at":"2026-01-26T17:27:45.878800+00:00"}
```

---

## 3) MongoDB: where the results live

Connection:
- `MONGO_URI = "mongodb://localhost:27018"`
- `DB_NAME = "noi"`

Collections:
- `artbench_points`: base image dataset
- `entities` / `edges`: artist social graph (from the social bootstrap)
- `artwork_entities`: **artwork nodes** (Wikidata QIDs or fallback ids)
- `artwork_edges`: **artwork metadata edges** (creator, location, collection, material, etc.)

### A) artwork_entities
- `_id` is typically the Wikidata QID (e.g. `"Q102180209"`)
- `type = "artwork"`
- `artwork_key` links back to ArtBench image entry
- `artist_qid` links to the artist node from `entities`
- `profile` contains the Wikidata metadata we downloaded

### B) artwork_edges
Edges are deterministic (no duplicates on re-run):
- `_id = "src|relation|dst"`
- `src_id`: artwork `_id` (qid)
- `relation`: e.g. `creator`, `collection`, `location`, `material`, `instance_of`, `depicts`
- `dst_id`: either an artist QID (for creator) or a typed node id like `material:oil_paint`

---

## 4) How to connect and inspect quickly (copy/paste)

### Connect
```python
from pymongo import MongoClient
from pprint import pprint

client = MongoClient("mongodb://localhost:27018")
db = client["noi"]
artworks = db["artwork_entities"]
art_edges = db["artwork_edges"]
```

### Show 1 full artwork doc (with a Wikidata qid)
```python
doc = artworks.find_one({"type":"artwork","qid":{"$exists":True,"$ne":None}}, projection=None)
pprint(doc, sort_dicts=False)
```

### Show 10 edges for that artwork
```python
src = doc["_id"]
for e in art_edges.find({"src_id": src}, {"_id":0}).limit(10):
    pprint(e, sort_dicts=False)
```

### Count basic stats
```python
print("artwork_entities total:", artworks.count_documents({}))
print("artwork_edges total:", art_edges.count_documents({}))
print("artworks with qid:", artworks.count_documents({"type":"artwork","qid":{"$exists":True,"$ne":None}}))
```

---

## 5) How this enables timelines and analytics

For a simple “paintings over time” time-series:
- Use `artwork_entities.profile.inception` (Wikidata `P571`) when available.
- Aggregate by year and plot.

---

## 6) Resume vs redo behavior

- JSONL caches allow **resume** (no re-download if already present).
- Mongo ingests use deterministic upserts for stable re-runs.
- To rebuild from scratch, explicitly:
  - delete the JSONL caches and/or
  - drop `artwork_entities` and `artwork_edges` before ingest.
