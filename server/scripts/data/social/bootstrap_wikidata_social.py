#!/usr/bin/env python3
"""
bootstrap_wikidata_social.py

Bootstraps a Wikidata-based social graph for ArtBench artists.

Default behavior (no args): run the whole cycle with resume semantics:
  1) discover artists from Mongo artbench_points
  2) resolve Wikidata QIDs (deterministic fallbacks; cached)
  3) fetch artist profiles + relations from WDQS in batches (cached)
  4) ingest into Mongo collections: entities + edges (idempotent upserts)

Nothing is done twice unless you pass --force_redo (WARNING: it deletes caches),
and optionally --drop_social_collections (drops entities/edges before ingest).

This script is intentionally "bootstrap-like": dump-first to JSONL caches, then ingest.

Author: NOI tooling
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests
from pymongo import MongoClient, UpdateOne, ASCENDING
from tqdm.auto import tqdm


# -----------------------------
# Defaults (edit if needed)
# -----------------------------

DEFAULT_MONGO_URI = "mongodb://localhost:27018"
DEFAULT_DB = "noi"
DEFAULT_INPUT_COLL = "artbench_points"
DEFAULT_ENTITY_COLL = "entities"
DEFAULT_EDGE_COLL = "edges"

DEFAULT_CLASS_NAMES = ["post_impressionism"]  # "impressionism"

DEFAULT_OUTPUT_DIR = Path(
    "/home/cesarali/VirtualInsight/NOI_beta/server/data/wikidata/"
)
DEFAULT_SEED_PATH = DEFAULT_OUTPUT_DIR / "wikidata_artists_seed.jsonl"
DEFAULT_QID_PATH = DEFAULT_OUTPUT_DIR / "wikidata_qids.jsonl"
DEFAULT_PROFILE_PATH = DEFAULT_OUTPUT_DIR / "wikidata_profiles.jsonl"

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
WDQS = "https://query.wikidata.org/sparql"

DEFAULT_HEADERS = {
    # Change contact email/URL to something real for sustained WDQS usage.
    "User-Agent": "NOI/0.1 (research; contact: you@example.com) Python requests"
}


# -----------------------------
# Utility
# -----------------------------


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def read_jsonl_by_key(path: Path, key: str) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    if not path.exists():
        return out
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
                k = d.get(key)
                if k is not None:
                    out[str(k)] = d
            except Exception:
                continue
    return out


def write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    tmp.replace(path)


def norm_ws(s: str) -> str:
    return " ".join(str(s).strip().split())


def clean_name(s: str) -> str:
    """
    Deterministic cleaning:
      - strip
      - collapse whitespace
      - remove parenthetical suffixes: "Name (painter)" -> "Name"
    """
    s = norm_ws(s or "")
    if not s:
        return ""
    # remove text inside parentheses
    out = []
    depth = 0
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
    s2 = norm_ws("".join(out))
    return s2


def slug_to_words(slug: str) -> str:
    return norm_ws((slug or "").replace("-", " "))


def dedupe_keep_order(xs: List[str]) -> List[str]:
    seen = set()
    out = []
    for x in xs:
        x = norm_ws(x)
        if not x:
            continue
        k = x.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(x)
    return out


# -----------------------------
# Wikidata API calls (fast)
# -----------------------------


@dataclass
class RateLimiter:
    min_interval_s: float = 0.15
    _last_t: float = 0.0

    def wait(self) -> None:
        now = time.time()
        dt = now - self._last_t
        if dt < self.min_interval_s:
            time.sleep(self.min_interval_s - dt)
        self._last_t = time.time()


def wbsearchentities(
    session: requests.Session,
    headers: Dict[str, str],
    search: str,
    limit: int = 5,
    timeout: int = 30,
) -> List[Dict[str, Any]]:
    params = {
        "action": "wbsearchentities",
        "search": search,
        "language": "en",
        "uselang": "en",
        "type": "item",
        "format": "json",
        "limit": limit,
    }
    r = session.get(WIKIDATA_API, params=params, headers=headers, timeout=timeout)
    r.raise_for_status()
    return r.json().get("search", [])


def wbgetentities_claims(
    session: requests.Session,
    headers: Dict[str, str],
    qids: List[str],
    timeout: int = 30,
) -> Dict[str, Any]:
    """
    Fetch claims for up to ~50 ids at once. We'll keep it smaller (<=25) to be safe.
    Returns raw entities dict: {qid: entity_json, ...}
    """
    ids = "|".join(qids)
    params = {
        "action": "wbgetentities",
        "ids": ids,
        "props": "claims",
        "format": "json",
    }
    r = session.get(WIKIDATA_API, params=params, headers=headers, timeout=timeout)
    r.raise_for_status()
    return r.json().get("entities", {})


def is_human_q5(entity_json: Dict[str, Any]) -> bool:
    # P31 includes Q5 (human)
    claims = (entity_json or {}).get("claims", {})
    p31 = claims.get("P31", [])
    for stmt in p31:
        try:
            v = stmt["mainsnak"]["datavalue"]["value"]["id"]
            if v == "Q5":
                return True
        except Exception:
            continue
    return False


def resolve_qid_with_fallbacks(
    session: requests.Session,
    headers: Dict[str, str],
    queries: List[str],
    limiter: RateLimiter,
    verify_human: bool = True,
    search_limit: int = 5,
    max_hits_to_check: int = 3,
) -> Dict[str, Any]:
    """
    Deterministic resolution:
      - try queries in order
      - for each query, look at top hits
      - optionally verify human (Q5) via wbgetentities claims (batched per query)
    """
    last_err = None
    for rank, q in enumerate(queries, start=1):
        try:
            hits = wbsearchentities(session, headers, q, limit=search_limit)
            limiter.wait()
            if not hits:
                continue

            # Collect qids to check
            hit_qids = [h.get("id") for h in hits[:max_hits_to_check] if h.get("id")]
            if not hit_qids:
                continue

            ok_qid = None
            ok_hit = None

            if verify_human:
                # Batch check claims for these qids
                entities = wbgetentities_claims(session, headers, hit_qids)
                limiter.wait()
                for h in hits[:max_hits_to_check]:
                    qid = h.get("id")
                    if not qid:
                        continue
                    ent = entities.get(qid, {})
                    if is_human_q5(ent):
                        ok_qid = qid
                        ok_hit = h
                        break
            else:
                ok_hit = hits[0]
                ok_qid = ok_hit.get("id")

            if ok_qid and ok_hit:
                return {
                    "ok": True,
                    "qid": ok_qid,
                    "used_query": q,
                    "used_query_rank": rank,
                    "label": ok_hit.get("label"),
                    "description": ok_hit.get("description"),
                    "match": ok_hit.get("match", {}),
                }

            last_err = f"No human Q5 among top hits for query='{q}'"

        except Exception as e:
            last_err = repr(e)
            continue

    return {"ok": False, "error": last_err or "No hits"}


# -----------------------------
# WDQS with retry/backoff (polite)
# -----------------------------


def wdqs_get(
    session: requests.Session,
    headers: Dict[str, str],
    query: str,
    timeout: int = 60,
    max_retries: int = 6,
) -> Dict[str, Any]:
    delay = 1.0
    last_err: Optional[Exception] = None
    for _ in range(max_retries):
        try:
            r = session.get(
                WDQS,
                params={"format": "json", "query": query},
                headers=headers,
                timeout=timeout,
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


def bindings(j: Dict[str, Any]) -> List[Dict[str, Any]]:
    return j.get("results", {}).get("bindings", [])


def qid_from_url(u: str) -> str:
    return str(u).rsplit("/", 1)[-1]


# -----------------------------
# Batch profile query + parsing
# -----------------------------

PROFILE_QUERY_TEMPLATE = """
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

       ?viaf ?ulan ?isni ?gnd ?benezit ?wiki_en
WHERE {{
  VALUES ?artist {{ {values_block} }}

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
  OPTIONAL {{ ?student wdt:P1066 ?artist. }}           # reverse: students
  OPTIONAL {{ ?artist wdt:P737  ?influencedBy. }}      # influenced by
  OPTIONAL {{ ?influenced wdt:P737 ?artist. }}         # reverse: influenced
  OPTIONAL {{ ?artist wdt:P463  ?memberOf. }}          # member of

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


def collect_pairs(
    rows: List[Dict[str, Any]], key_qid: str, key_label: str
) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    seen = set()
    for r in rows:
        if key_qid in r and key_label in r:
            q = r[key_qid]["value"]
            l = r[key_label]["value"]
            k = (q, l)
            if k in seen:
                continue
            seen.add(k)
            out.append({"qid": qid_from_url(q), "label": l})
    return out


def collect_scalar(
    rows: List[Dict[str, Any]], key: str, max_items: Optional[int] = None
) -> List[str]:
    vals: List[str] = []
    seen = set()
    for r in rows:
        if key in r and "value" in r[key]:
            v = r[key]["value"]
            if v in seen:
                continue
            seen.add(v)
            vals.append(v)
    if max_items is not None:
        return vals[:max_items]
    return vals


def build_profile_for_artist(qid: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    label = rows[0].get("artistLabel", {}).get("value") if rows else None
    prof = {
        "qid": qid,
        "label": label,
        "dob": collect_scalar(rows, "dob", 1),
        "dod": collect_scalar(rows, "dod", 1),
        "citizenship": collect_scalar(rows, "citizenshipLabel"),
        "gender": collect_scalar(rows, "genderLabel", 1),
        "birth_place": collect_scalar(rows, "birthPlaceLabel", 1),
        "death_place": collect_scalar(rows, "deathPlaceLabel", 1),
        "movement": collect_scalar(rows, "movementLabel"),
        "occupation": collect_scalar(rows, "occupationLabel"),
        "educated_at": collect_scalar(rows, "educatedAtLabel"),
        "awards": collect_scalar(rows, "awardLabel"),
        "student_of": collect_pairs(rows, "studentOf", "studentOfLabel"),
        "students": collect_pairs(rows, "student", "studentLabel"),
        "influenced_by": collect_pairs(rows, "influencedBy", "influencedByLabel"),
        "influenced": collect_pairs(rows, "influenced", "influencedLabel"),
        "member_of": collect_pairs(rows, "memberOf", "memberOfLabel"),
        "ids": {
            "viaf": collect_scalar(rows, "viaf", 1),
            "ulan": collect_scalar(rows, "ulan", 1),
            "isni": collect_scalar(rows, "isni", 1),
            "gnd": collect_scalar(rows, "gnd", 1),
            "benezit": collect_scalar(rows, "benezit", 1),
        },
        "wikipedia_en_title": collect_scalar(rows, "wiki_en", 1),
    }
    return prof


def batch_fetch_profiles(
    session: requests.Session,
    headers: Dict[str, str],
    qids: List[str],
    batch_size: int = 50,
) -> Dict[str, Dict[str, Any]]:
    """
    Returns {qid: profile_dict, ...} for the qids provided.
    """
    out: Dict[str, Dict[str, Any]] = {}
    qids = [q for q in qids if q]
    for i in tqdm(range(0, len(qids), batch_size), desc="WDQS profile batches"):
        chunk = qids[i : i + batch_size]
        values_block = " ".join([f"wd:{q}" for q in chunk])
        sparql = PROFILE_QUERY_TEMPLATE.format(values_block=values_block)
        j = wdqs_get(session, headers, sparql, timeout=90, max_retries=6)
        rows = bindings(j)

        # group rows by artist
        by_artist: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for r in rows:
            a = r.get("artist", {}).get("value")
            if not a:
                continue
            aqid = qid_from_url(a)
            by_artist[aqid].append(r)

        for q in chunk:
            out[q] = build_profile_for_artist(q, by_artist.get(q, []))
    return out


# -----------------------------
# Mongo ingest (same schema as artscrapper.py)
# -----------------------------


def _norm_label(label: str) -> str:
    return norm_ws(label or "")


def make_node_id(node_type: str, label: str) -> str:
    return f"{node_type}:{_norm_label(label).lower().replace(' ', '_')}"


RELATIONS = [
    ("student_of", "artist"),
    ("students", "artist"),
    ("influenced_by", "artist"),
    ("influenced", "artist"),
    ("member_of", "institution"),
]


def ensure_indexes(db, entity_coll: str, edge_coll: str) -> None:
    db[entity_coll].create_index([("type", 1)])
    db[entity_coll].create_index([("label", 1)])

    db[edge_coll].create_index([("src_id", 1)])
    db[edge_coll].create_index([("dst_id", 1)])
    db[edge_coll].create_index([("relation", 1)])
    db[edge_coll].create_index([("src_id", 1), ("relation", 1)])


def upsert_from_profiles(
    db, entity_coll: str, edge_coll: str, rows: List[Dict[str, Any]]
) -> Tuple[int, int]:
    ent_ops: List[UpdateOne] = []
    edge_ops: List[UpdateOne] = []

    def upsert_entity(
        _id: str, node_type: str, label: Optional[str], extra: Optional[dict] = None
    ):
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

    def upsert_edge(
        src: str,
        rel: str,
        dst: str,
        provenance: Optional[dict] = None,
        weight: Optional[float] = None,
    ):
        _id = f"{src}|{rel}|{dst}"
        doc: Dict[str, Any] = {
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
    for r in tqdm(rows, desc="Ingest profiles"):
        if not r.get("ok"):
            continue
        qid = r.get("qid")
        prof = r.get("profile") or {}
        if not qid or not prof:
            continue
        ok_count += 1

        artist_id = qid
        artist_label = prof.get("label") or r.get("artist_string") or qid

        upsert_entity(
            artist_id,
            "artist",
            artist_label,
            extra={
                "source": "wikidata",
                "score": r.get("score"),
                "profile": prof,
                "fetched_at": r.get("fetched_at"),
                "artist_string": r.get("artist_string"),
                "used_query": r.get("used_query"),
                "used_query_rank": r.get("used_query_rank"),
            },
        )

        for mv in prof.get("movement") or []:
            mv = _norm_label(mv)
            if not mv:
                continue
            mv_id = make_node_id("movement", mv)
            upsert_entity(mv_id, "movement", mv, extra={"source": "wikidata"})
            upsert_edge(
                artist_id,
                "movement",
                mv_id,
                provenance={"provider": "wikidata", "property": "P135"},
            )

        bp = (prof.get("birth_place") or [None])[0]
        if bp:
            bp = _norm_label(bp)
            bp_id = make_node_id("place", bp)
            upsert_entity(bp_id, "place", bp, extra={"source": "wikidata"})
            upsert_edge(
                artist_id,
                "birth_place",
                bp_id,
                provenance={"provider": "wikidata", "property": "P19"},
            )

        dp = (prof.get("death_place") or [None])[0]
        if dp:
            dp = _norm_label(dp)
            dp_id = make_node_id("place", dp)
            upsert_entity(dp_id, "place", dp, extra={"source": "wikidata"})
            upsert_edge(
                artist_id,
                "death_place",
                dp_id,
                provenance={"provider": "wikidata", "property": "P20"},
            )

        for c in prof.get("citizenship") or []:
            c = _norm_label(c)
            if not c:
                continue
            c_id = make_node_id("country", c)
            upsert_entity(c_id, "country", c, extra={"source": "wikidata"})
            upsert_edge(
                artist_id,
                "citizenship",
                c_id,
                provenance={"provider": "wikidata", "property": "P27"},
            )

        for edu in prof.get("educated_at") or []:
            edu = _norm_label(edu)
            if not edu:
                continue
            edu_id = make_node_id("institution", edu)
            upsert_entity(edu_id, "institution", edu, extra={"source": "wikidata"})
            upsert_edge(
                artist_id,
                "educated_at",
                edu_id,
                provenance={"provider": "wikidata", "property": "P69"},
            )

        for rel_key, target_type in RELATIONS:
            pairs = prof.get(rel_key) or []
            for p in pairs:
                tqid = p.get("qid")
                tlabel = p.get("label")
                if not tqid:
                    continue
                upsert_entity(tqid, target_type, tlabel, extra={"source": "wikidata"})
                upsert_edge(
                    artist_id, rel_key, tqid, provenance={"provider": "wikidata"}
                )

    ent_res = db[entity_coll].bulk_write(ent_ops, ordered=False) if ent_ops else None
    edge_res = db[edge_coll].bulk_write(edge_ops, ordered=False) if edge_ops else None

    ent_count = 0
    edge_count = 0
    if ent_res:
        ent_count = (ent_res.upserted_count or 0) + (ent_res.modified_count or 0)
    if edge_res:
        edge_count = (edge_res.upserted_count or 0) + (edge_res.modified_count or 0)

    print(f"[ingest] processed ok profiles: {ok_count}")
    return ent_count, edge_count


# -----------------------------
# Discover artists from ArtBench collection
# -----------------------------


def build_fallback_queries_from_doc(doc: Dict[str, Any]) -> List[str]:
    artist_string = doc.get("artist_string") or ""
    artist = doc.get("artist") or {}
    meta = doc.get("meta") or {}

    q: List[str] = []

    q1 = artist.get("wikidata_query")
    if q1:
        q.append(clean_name(q1))

    q2 = artist.get("from_metadata") or meta.get("artist") or meta.get("author")
    if q2:
        q.append(clean_name(q2))
        q.append(
            clean_name(clean_name(q2))
        )  # stable no-op, but keeps behavior explicit

    if artist_string:
        q.append(clean_name(slug_to_words(artist_string)))

    bases = [x for x in q if x]
    for b in bases[:2]:
        q.append(f"{b} painter")

    return dedupe_keep_order(q)


def discover_artists(
    coll,
    class_names: List[str],
    max_docs_sample: int = 20000,
    max_artists: Optional[int] = None,
    random_seed: int = 0,
) -> List[Dict[str, Any]]:
    """
    Returns list of artist seed rows:
      {
        artist_string, n_images,
        wikidata_query (best query),
        from_metadata,
        queries (fallback list),
      }
    """
    pipeline = [
        {"$match": {"class_name": {"$in": class_names}}},
        {"$sample": {"size": int(max_docs_sample)}},
        {"$project": {"_id": 0, "artist_string": 1, "artist": 1, "meta": 1}},
    ]
    docs = list(coll.aggregate(pipeline))

    # Dedupe by artist_string but keep one representative doc + count occurrences in sample
    counts = Counter([d.get("artist_string") for d in docs if d.get("artist_string")])
    reps: Dict[str, Dict[str, Any]] = {}
    for d in docs:
        a = d.get("artist_string")
        if not a:
            continue
        if a not in reps:
            reps[a] = d

    artists = list(reps.keys())
    random.seed(random_seed)
    random.shuffle(artists)

    if max_artists is not None:
        artists = artists[:max_artists]

    out: List[Dict[str, Any]] = []
    for a in artists:
        d = reps[a]
        artist = d.get("artist") or {}
        meta = d.get("meta") or {}

        from_metadata = (
            artist.get("from_metadata") or meta.get("artist") or meta.get("author")
        )
        wikidata_query = (
            artist.get("wikidata_query")
            or clean_name(from_metadata or "")
            or slug_to_words(a)
        )

        row = {
            "artist_string": a,
            "n_images": int(counts.get(a, 1)),
            "from_metadata": from_metadata,
            "wikidata_query": wikidata_query,
            "queries": build_fallback_queries_from_doc(d),
            "discovered_at": utc_now_iso(),
            "class_names": class_names,
        }
        out.append(row)

    return out


# -----------------------------
# Main stages
# -----------------------------


def stage_discover(args) -> List[Dict[str, Any]]:
    client = MongoClient(args.mongo_uri)
    db = client[args.db]
    coll = db[args.input_coll]

    seeds = discover_artists(
        coll,
        class_names=args.class_names,
        max_docs_sample=args.max_docs_sample,
        max_artists=args.max_artists,
        random_seed=args.random_seed,
    )
    ensure_dir(args.output_dir)
    write_jsonl(args.seed_path, seeds)
    print(f"[discover] wrote {len(seeds)} artist seeds -> {args.seed_path}")
    return seeds


def stage_qids(args, seeds: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    ensure_dir(args.output_dir)

    existing = (
        read_jsonl_by_key(args.qid_path, key="artist_string")
        if not args.force_redo
        else {}
    )
    done = set(existing.keys())

    session = requests.Session()
    limiter = RateLimiter(min_interval_s=args.api_min_interval_s)

    out_map = dict(existing)  # start with existing rows

    todo = [
        s for s in seeds if s.get("artist_string") and s["artist_string"] not in done
    ]
    for s in tqdm(todo, desc="Resolve Wikidata QIDs"):
        artist_string = s["artist_string"]
        queries = s.get("queries") or []
        res = resolve_qid_with_fallbacks(
            session=session,
            headers=args.headers,
            queries=queries,
            limiter=limiter,
            verify_human=not args.no_verify_human,
            search_limit=args.search_limit,
            max_hits_to_check=args.max_hits_to_check,
        )
        row = {
            "artist_string": artist_string,
            "n_images": s.get("n_images"),
            "wikidata_query": s.get("wikidata_query"),
            "from_metadata": s.get("from_metadata"),
            "queries": queries,
            "fetched_at": utc_now_iso(),
            **res,
        }
        out_map[artist_string] = row

    # Write full cache deterministically (sorted by artist_string)
    rows = [out_map[k] for k in sorted(out_map.keys())]
    write_jsonl(args.qid_path, rows)
    print(f"[qids] wrote {len(rows)} rows -> {args.qid_path}")
    return rows


def stage_profiles(args, qid_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    ensure_dir(args.output_dir)

    existing = (
        read_jsonl_by_key(args.profile_path, key="qid") if not args.force_redo else {}
    )
    out_map = dict(existing)

    # qids to fetch (only ok qids)
    qids = []
    for r in qid_rows:
        if r.get("ok") and r.get("qid"):
            qids.append(r["qid"])
    qids = sorted(set(qids))

    # skip already fetched
    todo = [q for q in qids if q not in out_map]
    if not todo:
        rows = [out_map[k] for k in sorted(out_map.keys())]
        print(
            f"[profiles] nothing to do; cache already has {len(rows)} qids -> {args.profile_path}"
        )
        return rows

    session = requests.Session()

    # Batch fetch profiles
    profiles = batch_fetch_profiles(
        session=session,
        headers=args.headers,
        qids=todo,
        batch_size=args.profile_batch_size,
    )

    # Join profiles back to qid_rows (for provenance fields)
    by_artist_string = {r.get("qid"): r for r in qid_rows if r.get("qid")}
    for q in todo:
        base = by_artist_string.get(q, {})
        prof = profiles.get(q, {})
        out_map[q] = {
            "ok": True,
            "qid": q,
            "artist_string": base.get("artist_string"),
            "score": base.get("score"),
            "used_query": base.get("used_query"),
            "used_query_rank": base.get("used_query_rank"),
            "profile": prof,
            "fetched_at": utc_now_iso(),
        }

    rows = [out_map[k] for k in sorted(out_map.keys())]
    write_jsonl(args.profile_path, rows)
    print(f"[profiles] wrote {len(rows)} rows -> {args.profile_path}")
    return rows


def stage_ingest(args, profile_rows: List[Dict[str, Any]]) -> None:
    client = MongoClient(args.mongo_uri)
    db = client[args.db]

    if args.drop_social_collections:
        print(f"[WARN] Dropping collections: {args.entity_coll}, {args.edge_coll}")
        db.drop_collection(args.entity_coll)
        db.drop_collection(args.edge_coll)

    ensure_indexes(db, args.entity_coll, args.edge_coll)

    ent_n, edge_n = upsert_from_profiles(
        db, args.entity_coll, args.edge_coll, profile_rows
    )
    print(f"[mongo] entities upserted/modified: {ent_n}")
    print(f"[mongo] edges upserted/modified:    {edge_n}")
    print(f"[mongo] entities total: {db[args.entity_coll].count_documents({})}")
    print(f"[mongo] edges total:    {db[args.edge_coll].count_documents({})}")


# -----------------------------
# CLI
# -----------------------------


def parse_args(argv: Optional[List[str]] = None):
    p = argparse.ArgumentParser(
        description="Bootstrap Wikidata social graph for NOI (ArtBench artists)."
    )

    p.add_argument("--mongo_uri", default=DEFAULT_MONGO_URI)
    p.add_argument("--db", default=DEFAULT_DB)
    p.add_argument("--input_coll", default=DEFAULT_INPUT_COLL)
    p.add_argument("--entity_coll", default=DEFAULT_ENTITY_COLL)
    p.add_argument("--edge_coll", default=DEFAULT_EDGE_COLL)

    p.add_argument(
        "--class_names",
        nargs="+",
        default=DEFAULT_CLASS_NAMES,
        help="ArtBench class_name(s) to consider (e.g., impressionism post_impressionism).",
    )

    p.add_argument("--output_dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    p.add_argument("--seed_path", type=Path, default=DEFAULT_SEED_PATH)
    p.add_argument("--qid_path", type=Path, default=DEFAULT_QID_PATH)
    p.add_argument("--profile_path", type=Path, default=DEFAULT_PROFILE_PATH)

    p.add_argument(
        "--max_docs_sample",
        type=int,
        default=20000,
        help="Mongo $sample size to discover artists (higher = better coverage, slower).",
    )
    p.add_argument(
        "--max_artists",
        type=int,
        default=None,
        help="Optional cap on number of artists to process.",
    )
    p.add_argument("--random_seed", type=int, default=0)

    p.add_argument(
        "--profile_batch_size",
        type=int,
        default=50,
        help="Number of QIDs per WDQS profile query (higher = fewer calls but heavier queries).",
    )

    p.add_argument(
        "--api_min_interval_s",
        type=float,
        default=0.15,
        help="Minimum spacing between Wikidata API calls.",
    )

    p.add_argument("--search_limit", type=int, default=5)
    p.add_argument("--max_hits_to_check", type=int, default=3)
    p.add_argument(
        "--no_verify_human",
        action="store_true",
        help="Disable Q5 (human) verification. Faster but less safe.",
    )

    p.add_argument(
        "--force_redo",
        action="store_true",
        help="WARNING: delete caches and redo downloads from scratch.",
    )
    p.add_argument(
        "--drop_social_collections",
        action="store_true",
        help="WARNING: drop entity/edge collections before ingest.",
    )

    p.add_argument(
        "--stage",
        choices=["all", "discover", "qids", "profiles", "ingest"],
        default="all",
    )

    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)

    args.headers = dict(DEFAULT_HEADERS)
    ensure_dir(args.output_dir)

    # If force_redo, remove caches
    if args.force_redo:
        print("[WARN] --force_redo enabled: deleting caches and recomputing downloads.")
        for fp in [args.seed_path, args.qid_path, args.profile_path]:
            if fp.exists():
                fp.unlink()
                print(f"  deleted {fp}")

    # Stage: discover
    if args.stage in ("all", "discover"):
        seeds = stage_discover(args)
    else:
        seeds = list(read_jsonl_by_key(args.seed_path, key="artist_string").values())
        seeds = (
            [seeds[k] for k in range(len(seeds))]
            if isinstance(seeds, list)
            else list(seeds)
        )
        # If seed file is missing and stage isn't discover, we still fail clearly:
        if not seeds:
            print(
                f"[ERROR] Seed file missing/empty: {args.seed_path}. Run with --stage discover or --stage all."
            )
            return 2

    # Stage: qids
    if args.stage in ("all", "qids"):
        qid_rows = stage_qids(args, seeds)
    else:
        qid_rows = list(read_jsonl_by_key(args.qid_path, key="artist_string").values())
        if not qid_rows:
            print(
                f"[ERROR] QID file missing/empty: {args.qid_path}. Run with --stage qids or --stage all."
            )
            return 2

    # Stage: profiles
    if args.stage in ("all", "profiles"):
        profile_rows = stage_profiles(args, qid_rows)
    else:
        profile_rows = list(read_jsonl_by_key(args.profile_path, key="qid").values())
        if not profile_rows:
            print(
                f"[ERROR] Profile file missing/empty: {args.profile_path}. Run with --stage profiles or --stage all."
            )
            return 2

    # Stage: ingest
    if args.stage in ("all", "ingest"):
        stage_ingest(args, profile_rows)

    print("[done]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
