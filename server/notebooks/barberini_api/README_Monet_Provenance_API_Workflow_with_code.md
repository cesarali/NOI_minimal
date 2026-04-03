# Monet Provenance Analysis – API Validation Workflow (with working code)

This document captures **only the steps that worked** in our notebook session to validate that the public API can answer:

> **Q2:** *“Who were the most frequent buyers of Monet paintings — and in which time period?”*

It includes **copy/paste code** and **example outputs** (shortened).

---

## 0. Setup

### Code
```python
import os, requests, json, re, html
from pathlib import Path
from collections import Counter, defaultdict

API_BASE = os.getenv("NOI_PUBLIC_API_BASE", "https://api.barberini.navigating.art")
```

### What we saw
- We successfully reached the API over HTTPS.
- Responses were JSON (`application/json; charset=utf-8`).

---

## 1. Verified API access (basic smoke test)

### Code
```python
import requests, os

API_BASE = os.getenv("NOI_PUBLIC_API_BASE", "https://api.barberini.navigating.art")

r = requests.get(f"{API_BASE}/pub/echo", timeout=20)
print("status:", r.status_code)
print("body preview:", r.text[:200])
```

### What we saw
- `status: 200` (API reachable)

---

## 2. Retrieve Claude Monet agent (ID)

Important detail: the API expects **numeric IDs** for `/pub/agents/{id}` and related endpoints.

### Code (working)
```python
import requests, os

API_BASE = os.getenv("NOI_PUBLIC_API_BASE", "https://api.barberini.navigating.art")

payload = {
  "pagination": {"page": 1, "page_size": 25},
  "return_data": True,
  "return_pagination": True,
  "filters": {"primary_name": "Claude Monet"}
}

r = requests.post(f"{API_BASE}/pub/agents/query", json=payload, timeout=30)
r.raise_for_status()
monet = r.json()["data"][0]
MONET_ID = monet["id"]     # keep as string (e.g. "8")
print("MONET_ID:", MONET_ID, "| name:", monet.get("name") or monet.get("names",[{}])[0].get("value"))
```

### What we saw
- `MONET_ID: 8`

### Sanity check (agent detail)

```python
a = requests.get(f"{API_BASE}/pub/agents/{MONET_ID}", timeout=30)
print("status:", a.status_code)
print(a.text[:400])
```

Example output (shortened):
```json
{"id":"8","name":"Claude Monet","agent_type":"Person","birth_place":"Paris", ...}
```

---

## 3. Retrieve Monet artworks (IDs)

### Code (working)
```python
import requests, os

API_BASE = os.getenv("NOI_PUBLIC_API_BASE", "https://api.barberini.navigating.art")
MONET_ID = "8"

payload = {
  "pagination": {"page": 1, "page_size": 100},
  "return_data": True,
  "return_pagination": True,
  "filters": {"artist": {"id": MONET_ID}}
}

r = requests.post(f"{API_BASE}/pub/artworks/query", json=payload, timeout=60)
r.raise_for_status()
data = r.json()

artworks = data["data"]
artwork_ids = [a["id"] for a in artworks]

print("Total Monet artworks:", len(artwork_ids))
print("Pagination object:", data.get("pagination"))
print("Sample ids:", artwork_ids[:10])
```

### What we saw
```
Total Monet artworks: 40
Pagination object: {'total': 40, 'page': 1, 'page_size': 100, 'has_next_page': False, 'has_previous_page': False}
Sample ids: ['202', '100407', '100405', ...]
```

---

## 4. Confirm provenance is accessible per artwork via cataloguing

Key endpoint: `GET /pub/artworks/{id}/cataloguing`

### Code (working, first 5 artworks)
```python
import requests, os

API_BASE = os.getenv("NOI_PUBLIC_API_BASE", "https://api.barberini.navigating.art")

for aid in artwork_ids[:5]:
    cat = requests.get(f"{API_BASE}/pub/artworks/{aid}/cataloguing", timeout=60)
    cat.raise_for_status()
    catj = cat.json()
    prov = catj.get("provenance") or []
    print("\nArtwork:", aid, "| provenance entries:", len(prov))
    if prov:
        print("  first provenance text:", (prov[0].get("text") or "")[:200])
```

### What we saw (shortened)
```
Artwork: 35386 | provenance entries: 18
  first provenance text: Theulier (wohl im December 1879)

Artwork: 202 | provenance entries: 11
  first provenance text: <em>Galerie Durand-Ruel,</em> Paris (probably 1871)
```

---

## 5. Dump all Monet cataloguing data locally (offline processing)

### Code (working)
```python
import requests, os, json
from pathlib import Path

API_BASE = os.getenv("NOI_PUBLIC_API_BASE", "https://api.barberini.navigating.art")

out = {
  "artist": {"id": MONET_ID, "name": "Claude Monet"},
  "num_artworks": len(artwork_ids),
  "artworks": []
}

for i, aid in enumerate(artwork_ids, start=1):
    cat = requests.get(f"{API_BASE}/pub/artworks/{aid}/cataloguing", timeout=60)
    cat.raise_for_status()
    catj = cat.json()
    out["artworks"].append({
        "artwork_id": aid,
        "last_published_date": catj.get("last_published_date"),
        "provenance": catj.get("provenance") or [],
        "exhibition": catj.get("exhibition") or [],
        "publication": catj.get("publication") or [],
        "credit_line": catj.get("credit_line")
    })
    if i % 5 == 0 or i == len(artwork_ids):
        print(f"Fetched {i}/{len(artwork_ids)}")

Path("monet_cataloguing_dump.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=2),
    encoding="utf-8"
)
print("Saved: monet_cataloguing_dump.json")
```

### What we saw
- Progress logs like `Fetched 5/40 ... Fetched 40/40`
- File saved: `monet_cataloguing_dump.json`

---

## 6. Parse provenance text and compute “top buyers” + time span

### 6.1 Baseline extraction (counts + min/max year)

Because provenance is **free-text**, we extracted:
- buyer/owner label (heuristic)
- years/dates via regex

### Code (working)
```python
import json, re, html
from pathlib import Path
from collections import Counter, defaultdict

dump = json.loads(Path("monet_cataloguing_dump.json").read_text(encoding="utf-8"))
artworks = dump["artworks"]

TAG_RE = re.compile(r"<[^>]+>")
YEAR_RE = re.compile(r"(1[5-9]\d{2}|20\d{2})")

def strip_html(s: str) -> str:
    s = html.unescape(s or "")
    s = TAG_RE.sub("", s)
    return " ".join(s.split()).strip()

def extract_years(text: str):
    return [int(y) for y in YEAR_RE.findall(text)]

def extract_buyer_label(text: str):
    t = strip_html(text)
    if t.lower().startswith("sale"):
        return None
    head = t.split("(")[0].strip()
    head = head.split(" purchased")[0].strip()
    head = head.split(" consigned")[0].strip()
    head = head.split(" at above sale")[0].strip()
    head = head.rstrip(", ").strip()
    return head if head else None

buyer_counts = Counter()
buyer_span = defaultdict(lambda: {"min_year": None, "max_year": None})

for aw in artworks:
    for ev in aw.get("provenance", []) or []:
        txt = ev.get("text", "")
        buyer = extract_buyer_label(txt)
        if not buyer:
            continue
        years = extract_years(strip_html(txt))
        buyer_counts[buyer] += 1
        if years:
            ymin, ymax = min(years), max(years)
            cur = buyer_span[buyer]
            cur["min_year"] = ymin if cur["min_year"] is None else min(cur["min_year"], ymin)
            cur["max_year"] = ymax if cur["max_year"] is None else max(cur["max_year"], ymax)

print("Top 15 buyer/owner strings (by provenance mentions):\n")
for buyer, c in buyer_counts.most_common(15):
    span = buyer_span[buyer]
    print(f"- {buyer}  | count={c} | years={span['min_year']}–{span['max_year']}")
```

### What we saw (example)
```
- Hasso Plattner Collection, Museum Barberini, Potsdam  | count=39 | years=2000–2023
- Private collection  | count=33 | years=1949–2020
- Durand-Ruel Galleries  | count=18 | years=1883–1919
...
```

### 6.2 Buyers-only-ish view (filter + normalization)

We then:
- filtered generic holders like “Private collection”, “Museum”, “Collection”
- normalized aliases (Durand-Ruel variants → one bucket)

### Code (working)
```python
import re
from collections import Counter, defaultdict

NON_BUYER_PATTERNS = [
    r"\bprivate collection\b",
    r"\bcollection\b",
    r"\bmuseum\b",
    r"\bfoundation\b",
    r"\bestate\b",
]

def is_non_buyer(label: str) -> bool:
    l = label.lower()
    return any(re.search(p, l) for p in NON_BUYER_PATTERNS)

def normalize_buyer(label: str) -> str:
    l = label.strip()
    if re.search(r"durand[-\s]?ruel", l, flags=re.IGNORECASE):
        return "Durand-Ruel"
    if re.search(r"wildenstein", l, flags=re.IGNORECASE):
        return "Wildenstein & Co."
    return l

buyer_counts2 = Counter()
buyer_span2 = defaultdict(lambda: {"min_year": None, "max_year": None})

for buyer, c in buyer_counts.items():
    nb = normalize_buyer(buyer)
    if is_non_buyer(nb):
        continue
    buyer_counts2[nb] += c
    span = buyer_span[buyer]
    cur = buyer_span2[nb]
    if span["min_year"] is not None:
        cur["min_year"] = span["min_year"] if cur["min_year"] is None else min(cur["min_year"], span["min_year"])
    if span["max_year"] is not None:
        cur["max_year"] = span["max_year"] if cur["max_year"] is None else max(cur["max_year"], span["max_year"])

print("Top buyers after filtering + normalization:\n")
for b, c in buyer_counts2.most_common(15):
    s = buyer_span2[b]
    print(f"- {b} | count={c} | years={s['min_year']}–{s['max_year']}")
```

---

## Final Summary

**Data access is validated** for Q2 using:

1. `POST /pub/agents/query` (filters.primary_name → Monet ID)
2. `POST /pub/artworks/query` (filters.artist.id → Monet artworks)
3. `GET  /pub/artworks/{id}/cataloguing` × 40 (provenance text)
4. Local parsing + aggregation

Total working API calls:
- 1 (agents query) + 1 (artworks query) + 40 (cataloguing) = **42** (or 41 if Monet ID already known)

---

## Suggested Future MCP Tool

This workflow is a good candidate for one higher-level tool:

`get_top_buyers_for_artist(artist_id, top_k=10)`

so the model doesn’t need to:
- loop many API calls
- parse provenance free-text
- implement normalization heuristics
