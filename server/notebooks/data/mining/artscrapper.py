#!/usr/bin/env python
# coding: utf-8

# In[1]:


import json
from pathlib import Path
from urllib.parse import urlparse
import pandas as pd

JSONL_PATH = Path("/home/cesarali/VirtualInsight/NOI_beta/server/data/noi_artbench_points_impressionism.jsonl")

docs = []
with JSONL_PATH.open("r", encoding="utf-8") as f:
    for line in f:
        d = json.loads(line)
        if d.get("class_name") == "impressionism":
            docs.append(d)
        if len(docs) >= 25:
            break

def filename_stem(url: str) -> str:
    p = urlparse(url).path
    name = Path(p).name
    return name.rsplit(".", 1)[0].lower()

rows = []
for d in docs:
    rows.append({
        "artwork_key": d["artwork_key"],
        "artist": d.get("meta", {}).get("artist"),
        "url": d.get("meta", {}).get("url"),
        "stem": filename_stem(d.get("meta", {}).get("url","")),
    })

df = pd.DataFrame(rows)
df.head()


# In[2]:


import requests
from tqdm.auto import tqdm

WDQS = "https://query.wikidata.org/sparql"
HEADERS = {
    # be identifiable; WDQS throttles anonymous/botty clients more aggressively
    "User-Agent": "NOI/0.1 (research; contact: you@example.com) Python requests"
}

def wdqs(sparql: str) -> dict:
    r = requests.get(WDQS, params={"format": "json", "query": sparql}, headers=HEADERS, timeout=60)
    r.raise_for_status()
    return r.json()

def first_binding(json_resp: dict) -> list[dict]:
    return json_resp["results"]["bindings"]


# In[4]:


def find_artist_qid(artist_label: str, limit: int = 5) -> list[dict]:
    # Fuzzy entity lookup via MWAPI EntitySearch (works even if label isn't @en exact)
    sparql = f"""
    SELECT ?artist ?artistLabel ?score WHERE {{
      SERVICE wikibase:mwapi {{
        bd:serviceParam wikibase:endpoint "www.wikidata.org";
                        wikibase:api "EntitySearch";
                        mwapi:search "{artist_label}";
                        mwapi:language "en".
        ?artist wikibase:apiOutputItem mwapi:item.
        ?score  wikibase:apiOutput "@score".
      }}
      # Filter to humans (Q5); painter occupation is optional (many artists miss it)
      ?artist wdt:P31 wd:Q5.
      OPTIONAL {{ ?artist wdt:P106 wd:Q1028181. }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    ORDER BY DESC(?score)
    LIMIT {limit}
    """
    return first_binding(wdqs(sparql))

# test again
find_artist_qid(df.loc[0, "artist"])


# In[10]:


import json
from pathlib import Path
from collections import Counter

JSONL_PATH = Path("/home/cesarali/VirtualInsight/NOI_beta/server/data/noi_artbench_points_impressionism.jsonl")

artists = []
with JSONL_PATH.open("r", encoding="utf-8") as f:
    for line in f:
        d = json.loads(line)
        a = (d.get("meta") or {}).get("artist")
        if a:
            artists.append(a.strip())

artist_counts = Counter(artists)
unique_artists = sorted(artist_counts.keys())
len(unique_artists), unique_artists[:10]


# In[11]:


import requests

WDQS = "https://query.wikidata.org/sparql"
HEADERS = {"User-Agent": "NOI/0.1 (research; contact: you@yourdomain.org) Python requests"}

def wdqs(query: str) -> dict:
    r = requests.get(WDQS, params={"format": "json", "query": query}, headers=HEADERS, timeout=60)
    r.raise_for_status()
    return r.json()

def bindings(j: dict) -> list[dict]:
    return j["results"]["bindings"]

def qid_from_url(u: str) -> str:
    return u.rsplit("/", 1)[-1]


# In[12]:


def resolve_artist_qid(label: str, limit: int = 3) -> list[dict]:
    label = (label or "").replace('"', '\\"')
    q = f"""
    SELECT ?artist ?artistLabel ?score WHERE {{
      SERVICE wikibase:mwapi {{
        bd:serviceParam wikibase:endpoint "www.wikidata.org";
                        wikibase:api "EntitySearch";
                        mwapi:search "{label}";
                        mwapi:language "en".
        ?artist wikibase:apiOutputItem mwapi:item.
        ?score  wikibase:apiOutput "@score".
      }}
      ?artist wdt:P31 wd:Q5.  # human
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    ORDER BY DESC(?score)
    LIMIT {limit}
    """
    return bindings(wdqs(q))

# sanity test
resolve_artist_qid(unique_artists[0])


# In[14]:


def artist_profile(qid: str) -> dict:
    q = f"""
    SELECT ?artist ?artistLabel
           ?dob ?dod
           ?citizenshipLabel
           ?genderLabel
           ?birthPlaceLabel ?deathPlaceLabel
           ?movementLabel
           ?occupationLabel
           ?educatedAtLabel
           ?awardLabel

           ?studentOf ?studentOfLabel
           ?student ?studentLabel
           ?influencedBy ?influencedByLabel
           ?influenced ?influencedLabel
           ?memberOf ?memberOfLabel

           ?viaf ?ulan ?isni ?gnd ?benezit ?wiki_en WHERE {{
      BIND(wd:{qid} AS ?artist)

      OPTIONAL {{ ?artist wdt:P569 ?dob. }}
      OPTIONAL {{ ?artist wdt:P570 ?dod. }}
      OPTIONAL {{ ?artist wdt:P27  ?citizenship. }}
      OPTIONAL {{ ?artist wdt:P21  ?gender. }}
      OPTIONAL {{ ?artist wdt:P19  ?birthPlace. }}
      OPTIONAL {{ ?artist wdt:P20  ?deathPlace. }}
      OPTIONAL {{ ?artist wdt:P135 ?movement. }}
      OPTIONAL {{ ?artist wdt:P106 ?occupation. }}
      OPTIONAL {{ ?artist wdt:P69  ?educatedAt. }}
      OPTIONAL {{ ?artist wdt:P166 ?award. }}

      # --- Social / relational edges ---
      OPTIONAL {{ ?artist wdt:P1066 ?studentOf. }}         # student of (mentors)
      OPTIONAL {{ ?student wdt:P1066 ?artist. }}           # reverse: students of this artist
      OPTIONAL {{ ?artist wdt:P737  ?influencedBy. }}      # influenced by
      OPTIONAL {{ ?influenced wdt:P737 ?artist. }}         # reverse: influenced (people who cite this artist)
      OPTIONAL {{ ?artist wdt:P463  ?memberOf. }}          # member of (groups, unions, movements as orgs)

      # --- IDs ---
      OPTIONAL {{ ?artist wdt:P214 ?viaf. }}
      OPTIONAL {{ ?artist wdt:P245 ?ulan. }}
      OPTIONAL {{ ?artist wdt:P213 ?isni. }}
      OPTIONAL {{ ?artist wdt:P227 ?gnd. }}
      OPTIONAL {{ ?artist wdt:P1299 ?benezit. }}

      OPTIONAL {{
        ?wiki_en schema:about ?artist;
                 schema:isPartOf <https://en.wikipedia.org/>;
                 schema:name ?wiki_en.
      }}

      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    """
    rows = bindings(wdqs(q))

    def collect(key: str) -> list[str]:
        out = []
        for r in rows:
            if key in r and "value" in r[key]:
                out.append(r[key]["value"])
        # de-dup preserve order
        seen = set()
        dedup = []
        for x in out:
            if x not in seen:
                seen.add(x)
                dedup.append(x)
        return dedup

    label = rows[0].get("artistLabel", {}).get("value") if rows else None

    profile = {
        "qid": qid,
        "label": label,
        "dob": collect("dob")[:1],
        "dod": collect("dod")[:1],
        "citizenship": collect("citizenshipLabel"),
        "gender": collect("genderLabel")[:1],
        "birth_place": collect("birthPlaceLabel")[:1],
        "death_place": collect("deathPlaceLabel")[:1],
        "movement": collect("movementLabel"),
        "occupation": collect("occupationLabel"),
        "educated_at": collect("educatedAtLabel"),
        "awards": collect("awardLabel"),

        # Social edges (store both label + QID when possible)
        "student_of": [{"qid": qid_from_url(x), "label": y} for x, y in zip(collect("studentOf"), collect("studentOfLabel"))],
        "students":   [{"qid": qid_from_url(x), "label": y} for x, y in zip(collect("student"), collect("studentLabel"))],
        "influenced_by": [{"qid": qid_from_url(x), "label": y} for x, y in zip(collect("influencedBy"), collect("influencedByLabel"))],
        "influenced":    [{"qid": qid_from_url(x), "label": y} for x, y in zip(collect("influenced"), collect("influencedLabel"))],
        "member_of":     [{"qid": qid_from_url(x), "label": y} for x, y in zip(collect("memberOf"), collect("memberOfLabel"))],

        "ids": {
            "viaf": collect("viaf")[:1],
            "ulan": collect("ulan")[:1],
            "isni": collect("isni")[:1],
            "gnd": collect("gnd")[:1],
            "benezit": collect("benezit")[:1],
        },
        "wikipedia_en_title": collect("wiki_en")[:1],
    }
    return profile

# Test on your example
artist_profile("Q18538495")


# In[15]:


def collect_pairs(rows, key_qid: str, key_label: str):
    pairs = []
    seen = set()
    for r in rows:
        if key_qid in r and key_label in r:
            q = r[key_qid]["value"]
            l = r[key_label]["value"]
            k = (q, l)
            if k not in seen:
                seen.add(k)
                pairs.append({"qid": qid_from_url(q), "label": l})
    return pairs

# then in profile:
# "student_of": collect_pairs(rows, "studentOf", "studentOfLabel"), etc.


# In[21]:


import json, time, random
from pathlib import Path
from datetime import datetime, timezone

import requests
from tqdm.auto import tqdm

CACHE = Path("data/wikidata_artist_profiles.jsonl")
WDQS = "https://query.wikidata.org/sparql"
HEADERS = {"User-Agent": "NOI/0.1 (academic research; contact: cesar@example.com) Python requests"}

def wdqs(query: str, max_retries: int = 6) -> dict:
    delay = 1.0
    last_err = None
    for _ in range(max_retries):
        try:
            r = requests.get(
                WDQS,
                params={"format": "json", "query": query},
                headers=HEADERS,
                timeout=60,
            )
            if r.status_code == 200:
                return r.json()
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(delay + random.random() * 0.3)
                delay = min(30.0, delay * 2)
                continue
            r.raise_for_status()
        except Exception as e:
            last_err = e
            time.sleep(delay + random.random() * 0.3)
            delay = min(30.0, delay * 2)
    raise RuntimeError(f"WDQS failed after retries: {last_err}")

def bindings(j: dict) -> list[dict]:
    return j["results"]["bindings"]

def qid_from_url(u: str) -> str:
    return u.rsplit("/", 1)[-1]

def safe_float(b: dict, key: str):
    try:
        return float(b[key]["value"])
    except Exception:
        return None

def resolve_artist_qid(label: str, limit: int = 1) -> list[dict]:
    label = (label or "").replace("-", " ").replace('"', '\\"')
    q = f"""
    SELECT ?artist ?artistLabel ?score WHERE {{
      SERVICE wikibase:mwapi {{
        bd:serviceParam wikibase:endpoint "www.wikidata.org";
                        wikibase:api "EntitySearch";
                        mwapi:search "{label}";
                        mwapi:language "en".
        ?artist wikibase:apiOutputItem mwapi:item.
        OPTIONAL {{ ?score wikibase:apiOutput "@score". }}
      }}
      ?artist wdt:P31 wd:Q5.
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    ORDER BY DESC(?score)
    LIMIT {limit}
    """
    return bindings(wdqs(q))

def collect_pairs(rows, key_qid: str, key_label: str):
    out, seen = [], set()
    for r in rows:
        if key_qid in r and key_label in r:
            q = r[key_qid]["value"]
            l = r[key_label]["value"]
            if (q, l) not in seen:
                seen.add((q, l))
                out.append({"qid": qid_from_url(q), "label": l})
    return out

def artist_profile_social(qid: str) -> dict:
    q = f"""
    SELECT ?artist ?artistLabel
           ?dob ?dod
           ?citizenshipLabel
           ?genderLabel
           ?birthPlaceLabel ?deathPlaceLabel
           ?movementLabel
           ?occupationLabel
           ?educatedAtLabel
           ?awardLabel
           ?studentOf ?studentOfLabel
           ?student ?studentLabel
           ?influencedBy ?influencedByLabel
           ?influenced ?influencedLabel
           ?memberOf ?memberOfLabel
           ?viaf ?ulan ?isni ?gnd ?benezit ?wiki_en WHERE {{
      BIND(wd:{qid} AS ?artist)
      OPTIONAL {{ ?artist wdt:P569 ?dob. }}
      OPTIONAL {{ ?artist wdt:P570 ?dod. }}
      OPTIONAL {{ ?artist wdt:P27  ?citizenship. }}
      OPTIONAL {{ ?artist wdt:P21  ?gender. }}
      OPTIONAL {{ ?artist wdt:P19  ?birthPlace. }}
      OPTIONAL {{ ?artist wdt:P20  ?deathPlace. }}
      OPTIONAL {{ ?artist wdt:P135 ?movement. }}
      OPTIONAL {{ ?artist wdt:P106 ?occupation. }}
      OPTIONAL {{ ?artist wdt:P69  ?educatedAt. }}
      OPTIONAL {{ ?artist wdt:P166 ?award. }}
      OPTIONAL {{ ?artist wdt:P1066 ?studentOf. }}
      OPTIONAL {{ ?student wdt:P1066 ?artist. }}
      OPTIONAL {{ ?artist wdt:P737  ?influencedBy. }}
      OPTIONAL {{ ?influenced wdt:P737 ?artist. }}
      OPTIONAL {{ ?artist wdt:P463  ?memberOf. }}
      OPTIONAL {{ ?artist wdt:P214 ?viaf. }}
      OPTIONAL {{ ?artist wdt:P245 ?ulan. }}
      OPTIONAL {{ ?artist wdt:P213 ?isni. }}
      OPTIONAL {{ ?artist wdt:P227 ?gnd. }}
      OPTIONAL {{ ?artist wdt:P1299 ?benezit. }}
      OPTIONAL {{
        ?wiki_en schema:about ?artist;
                 schema:isPartOf <https://en.wikipedia.org/>;
                 schema:name ?wiki_en.
      }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    """
    rows = bindings(wdqs(q))

    def collect(key: str):
        vals, seen = [], set()
        for r in rows:
            if key in r and "value" in r[key]:
                v = r[key]["value"]
                if v not in seen:
                    seen.add(v)
                    vals.append(v)
        return vals

    label = rows[0].get("artistLabel", {}).get("value") if rows else None
    prof = {
        "qid": qid,
        "label": label,
        "dob": collect("dob")[:1],
        "dod": collect("dod")[:1],
        "citizenship": collect("citizenshipLabel"),
        "gender": collect("genderLabel")[:1],
        "birth_place": collect("birthPlaceLabel")[:1],
        "death_place": collect("deathPlaceLabel")[:1],
        "movement": collect("movementLabel"),
        "occupation": collect("occupationLabel"),
        "educated_at": collect("educatedAtLabel"),
        "awards": collect("awardLabel"),
        "student_of": collect_pairs(rows, "studentOf", "studentOfLabel"),
        "students": collect_pairs(rows, "student", "studentLabel"),
        "influenced_by": collect_pairs(rows, "influencedBy", "influencedByLabel"),
        "influenced": collect_pairs(rows, "influenced", "influencedLabel"),
        "member_of": collect_pairs(rows, "memberOf", "memberOfLabel"),
        "ids": {
            "viaf": collect("viaf")[:1],
            "ulan": collect("ulan")[:1],
            "isni": collect("isni")[:1],
            "gnd": collect("gnd")[:1],
            "benezit": collect("benezit")[:1],
        },
        "wikipedia_en_title": collect("wiki_en")[:1],
    }
    return prof

def summarize_social(profile: dict) -> str:
    if not profile:
        return "no_profile"

    label = profile.get("label") or profile.get("qid")
    dob = (profile.get("dob") or [None])[0]
    dod = (profile.get("dod") or [None])[0]
    citizenship = (profile.get("citizenship") or [])[:2]
    gender = (profile.get("gender") or [None])[0]
    movement = (profile.get("movement") or [])[:2]
    occupation = (profile.get("occupation") or [])[:2]
    birth_place = (profile.get("birth_place") or [None])[0]
    wiki = (profile.get("wikipedia_en_title") or [None])[0]
    viaf = ((profile.get("ids") or {}).get("viaf") or [None])[0]
    gnd = ((profile.get("ids") or {}).get("gnd") or [None])[0]

    def fmt_list(xs):
        xs = [x for x in xs if x]
        return ", ".join(xs) if xs else "—"

    dates = "—"
    if dob and dod:
        dates = f"{dob[:10]}–{dod[:10]}"
    elif dob:
        dates = f"b. {dob[:10]}"
    elif dod:
        dates = f"d. {dod[:10]}"

    return (
        f"{label} | {dates} | gender: {gender or '—'} | "
        f"citizenship: {fmt_list(citizenship)} | "
        f"movement: {fmt_list(movement)} | "
        f"occupation: {fmt_list(occupation)} | "
        f"birth: {birth_place or '—'} | "
        f"wiki_en: {wiki or '—'} | viaf: {viaf or '—'} | gnd: {gnd or '—'}"
    )

# --- load cache ---
rows = []
if CACHE.exists():
    with CACHE.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))

failed = [r for r in rows if not r.get("ok")]
print("cache rows:", len(rows), "failed:", len(failed))

# --- rewrite cache with fixed entries ---
new_rows = []
ok = fail = 0

for r in tqdm(rows, desc="repair failed"):
    if r.get("ok"):
        new_rows.append(r)
        continue

    artist = r["artist_string"]
    print(f"\n---\n[artist] {artist}")

    try:
        hits = resolve_artist_qid(artist, limit=1)
        if not hits:
            r2 = {"artist_string": artist, "ok": False, "error": "no_qid"}
            print("[resolve] no_qid")
            fail += 1
        else:
            h = hits[0]
            qid = qid_from_url(h["artist"]["value"])
            score = safe_float(h, "score")

            print(f"[resolve] qid={qid} score={score}")
            prof = artist_profile_social(qid)

            # report “at least the social data” for quick sanity checking
            print("[social]", summarize_social(prof))

            r2 = {
                "artist_string": artist,
                "ok": True,
                "qid": qid,
                "score": score,
                "profile": prof,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            }
            ok += 1
    except Exception as e:
        r2 = {"artist_string": artist, "ok": False, "error": f"{type(e).__name__}: {e}"}
        print("[error]", r2["error"])
        fail += 1

    new_rows.append(r2)
    time.sleep(0.25)

# atomic rewrite
tmp = CACHE.with_suffix(".tmp.jsonl")
with tmp.open("w", encoding="utf-8") as f:
    for r in new_rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
tmp.replace(CACHE)

print("\nDONE repair → ok:", ok, "fail:", fail)


# In[1]:


import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

from pymongo import MongoClient, UpdateOne
import networkx as nx
import matplotlib.pyplot as plt


# In[2]:


# --- Mongo config ---
MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.environ.get("MONGO_DB", "noi")

ENTITY_COL = "entities"
EDGE_COL = "edges"

print("MONGO_URI:", MONGO_URI)
print("MONGO_DB :", MONGO_DB)


# In[3]:


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

def _norm_label(x: str) -> str:
    return " ".join((x or "").strip().split())

def make_node_id(node_type: str, label: str) -> str:
    # Stable synthetic ID for non-QID nodes (movement/place/country/institution)
    return f"{node_type}:{_norm_label(label).lower().replace(' ', '_')}"


# In[29]:


client = MongoClient(MONGO_URI)
db = client[MONGO_DB]

db[ENTITY_COL].create_index([("type", 1)])
db[ENTITY_COL].create_index([("label", 1)])

db[EDGE_COL].create_index([("src_id", 1)])
db[EDGE_COL].create_index([("dst_id", 1)])
db[EDGE_COL].create_index([("relation", 1)])
db[EDGE_COL].create_index([("src_id", 1), ("relation", 1)])

print("Indexes ensured.")


# In[30]:


RELATIONS = [
    # (profile_field, target_type)
    ("student_of", "artist"),
    ("students", "artist"),
    ("influenced_by", "artist"),
    ("influenced", "artist"),
    ("member_of", "institution"),
]

def upsert_from_new_rows(new_rows: List[Dict[str, Any]]) -> Tuple[int, int]:
    ent_ops = []
    edge_ops = []

    def upsert_entity(_id: str, node_type: str, label: str | None, extra: dict | None = None):
        doc = {
            "_id": _id,
            "type": node_type,
            "label": label or _id,
            "updated_at": utc_now_iso(),
        }
        if extra:
            doc.update(extra)
        ent_ops.append(
            UpdateOne(
                {"_id": _id},
                {"$set": doc, "$setOnInsert": {"created_at": utc_now_iso()}},
                upsert=True,
            )
        )

    def upsert_edge(src: str, rel: str, dst: str, provenance: dict | None = None, weight: float | None = None):
        _id = f"{src}|{rel}|{dst}"
        doc = {
            "_id": _id,
            "src_id": src,
            "dst_id": dst,
            "relation": rel,
            "updated_at": utc_now_iso(),
        }
        if provenance:
            doc["provenance"] = provenance
        if weight is not None:
            doc["weight"] = float(weight)
        edge_ops.append(
            UpdateOne(
                {"_id": _id},
                {"$set": doc, "$setOnInsert": {"created_at": utc_now_iso()}},
                upsert=True,
            )
        )

    ok_count = 0
    for r in new_rows:
        if not r.get("ok"):
            continue

        qid = r.get("qid")
        prof = r.get("profile") or {}
        if not qid or not prof:
            continue

        ok_count += 1

        artist_id = qid
        artist_label = prof.get("label") or r.get("artist_string") or qid

        # --- artist entity ---
        upsert_entity(
            artist_id,
            "artist",
            artist_label,
            extra={
                "source": "wikidata",
                "score": r.get("score"),
                "profile": prof,  # store full profile for UI
                "fetched_at": r.get("fetched_at"),
                "artist_string": r.get("artist_string"),
            },
        )

        # --- movements ---
        for mv in prof.get("movement") or []:
            mv = _norm_label(mv)
            if not mv:
                continue
            mv_id = make_node_id("movement", mv)
            upsert_entity(mv_id, "movement", mv, extra={"source": "wikidata"})
            upsert_edge(artist_id, "movement", mv_id, provenance={"provider": "wikidata", "property": "P135"})

        # --- birth/death places ---
        bp = (prof.get("birth_place") or [None])[0]
        if bp:
            bp = _norm_label(bp)
            bp_id = make_node_id("place", bp)
            upsert_entity(bp_id, "place", bp, extra={"source": "wikidata"})
            upsert_edge(artist_id, "birth_place", bp_id, provenance={"provider": "wikidata", "property": "P19"})

        dp = (prof.get("death_place") or [None])[0]
        if dp:
            dp = _norm_label(dp)
            dp_id = make_node_id("place", dp)
            upsert_entity(dp_id, "place", dp, extra={"source": "wikidata"})
            upsert_edge(artist_id, "death_place", dp_id, provenance={"provider": "wikidata", "property": "P20"})

        # --- citizenship ---
        for c in prof.get("citizenship") or []:
            c = _norm_label(c)
            if not c:
                continue
            c_id = make_node_id("country", c)
            upsert_entity(c_id, "country", c, extra={"source": "wikidata"})
            upsert_edge(artist_id, "citizenship", c_id, provenance={"provider": "wikidata", "property": "P27"})

        # --- educated_at ---
        for edu in prof.get("educated_at") or []:
            edu = _norm_label(edu)
            if not edu:
                continue
            edu_id = make_node_id("institution", edu)
            upsert_entity(edu_id, "institution", edu, extra={"source": "wikidata"})
            upsert_edge(artist_id, "educated_at", edu_id, provenance={"provider": "wikidata", "property": "P69"})

        # --- QID-to-QID relations (students/influences/etc.) ---
        for rel_key, target_type in RELATIONS:
            pairs = prof.get(rel_key) or []
            for p in pairs:
                tqid = p.get("qid")
                tlabel = p.get("label")
                if not tqid:
                    continue
                upsert_entity(tqid, target_type, tlabel, extra={"source": "wikidata"})
                upsert_edge(artist_id, rel_key, tqid, provenance={"provider": "wikidata"})

    ent_res = db[ENTITY_COL].bulk_write(ent_ops, ordered=False) if ent_ops else None
    edge_res = db[EDGE_COL].bulk_write(edge_ops, ordered=False) if edge_ops else None

    ent_count = 0
    edge_count = 0
    if ent_res:
        ent_count = (ent_res.upserted_count or 0) + (ent_res.modified_count or 0)
    if edge_res:
        edge_count = (edge_res.upserted_count or 0) + (edge_res.modified_count or 0)

    print(f"Processed ok profiles: {ok_count}")
    return ent_count, edge_count


# In[31]:


# Run ingest
ent_n, edge_n = upsert_from_new_rows(new_rows)
print(f"[mongo] entities upserted/modified: {ent_n}")
print(f"[mongo] edges upserted/modified:    {edge_n}")

print("entities total:", db[ENTITY_COL].count_documents({}))
print("edges total   :", db[EDGE_COL].count_documents({}))


# In[32]:


zinaida = db[ENTITY_COL].find_one({"_id": "Q161858"})
zinaida_edges = list(db[EDGE_COL].find({"src_id": "Q161858"}).limit(50))

zinaida["label"], zinaida.get("type"), len(zinaida_edges)


# In[33]:


# Peek at a few edges
for e in zinaida_edges[:10]:
    print(e["relation"], "->", e["dst_id"])


# In[34]:


def build_graph_from_mongo(max_edges: int = 50000) -> nx.MultiDiGraph:
    G = nx.MultiDiGraph()

    # nodes
    for e in db[ENTITY_COL].find({}, {"_id": 1, "type": 1, "label": 1, "profile.dob": 1, "profile.dod": 1}):
        _id = e["_id"]
        prof = e.get("profile") or {}
        dob = (prof.get("dob") or [None])[0]
        dod = (prof.get("dod") or [None])[0]
        G.add_node(
            _id,
            type=e.get("type", "unknown"),
            label=e.get("label", _id),
            dob=dob,
            dod=dod,
        )

    # edges
    cur = db[EDGE_COL].find(
        {},
        {"_id": 1, "src_id": 1, "dst_id": 1, "relation": 1, "weight": 1},
    ).limit(max_edges)

    for ed in cur:
        src, dst, rel = ed["src_id"], ed["dst_id"], ed["relation"]
        if src in G and dst in G:
            G.add_edge(src, dst, key=ed["_id"], relation=rel, weight=ed.get("weight"))

    return G

G = build_graph_from_mongo()
print("NX nodes:", G.number_of_nodes())
print("NX edges:", G.number_of_edges())


# In[36]:


REL_KEEP = {"student_of", "students", "influenced_by", "influenced"}

def artist_only_digraph(G: nx.MultiDiGraph) -> nx.DiGraph:
    H = nx.DiGraph()
    for n, d in G.nodes(data=True):
        if d.get("type") == "artist":
            H.add_node(n, **d)

    for u, v, data in G.edges(data=True):
        if u in H and v in H and data.get("relation") in REL_KEEP:
            # aggregate multiplicity into a numeric weight
            if H.has_edge(u, v):
                H[u][v]["weight"] += 1.0
            else:
                H.add_edge(u, v, weight=1.0, relation=data.get("relation"))
    return H

A = artist_only_digraph(G)

# pick seeds + neighborhood (same logic)
deg = sorted(A.degree, key=lambda x: x[1], reverse=True)
seeds = [n for n, _ in deg[:10]]
keep = set()
for s in seeds:
    keep.add(s)
    keep.update(A.predecessors(s))
    keep.update(A.successors(s))

H = A.subgraph(list(keep)).copy()

pos = nx.spring_layout(H, seed=7, weight="weight")
plt.figure(figsize=(14, 10))
nx.draw_networkx_edges(H, pos, alpha=0.25, arrows=True, arrowsize=10, width=1.0)
nx.draw_networkx_nodes(H, pos, node_size=120, alpha=0.9)
labels = {n: (H.nodes[n].get("label") or n) for n in H.nodes}
nx.draw_networkx_labels(H, pos, labels=labels, font_size=8)
plt.title(f"Artist-only graph | nodes={H.number_of_nodes()} edges={H.number_of_edges()}")
plt.axis("off")
plt.tight_layout()
plt.show()

