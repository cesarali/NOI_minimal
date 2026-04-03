#!/usr/bin/env python3
"""
bootstrap_wikidata_artworks_v2.py

NOI — Wikidata bootstrap for ArtBench artworks (v2).

What this version adds (vs the earlier artwork bootstrap):
- Second-pass resolver: if filename-derived title search fails, derive a title from the WikiArt URL slug
  and search again with the same creator constraint.
- Resume-safe: never redoes successful (ok==True) artwork_key resolutions; only retries failed/missing rows.

Pipeline stages (same pattern as your other bootstraps):
1) discover  -> write wikidata_artworks_seed.jsonl
2) qids      -> resolve Wikidata QIDs, write wikidata_artwork_qids.jsonl (resume-safe, retries failures)
3) profiles  -> fetch Wikidata profiles in batches, write wikidata_artwork_profiles.jsonl
4) ingest    -> upsert into Mongo: artwork_entities, artwork_edges

Default behavior:
- Runs full cycle.
- Does NOT drop Mongo collections unless you pass --drop_artwork_collections.

Suggested run:
  python bootstrap_wikidata_artworks_v2.py --output_dir server/data/wikidata

"""

from __future__ import annotations

import argparse
import json
import random
import re
import time
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests
from pymongo import MongoClient, UpdateOne
from tqdm.auto import tqdm


# -----------------------------
# Defaults
# -----------------------------

DEFAULT_MONGO_URI = "mongodb://localhost:27018"
DEFAULT_DB = "noi"

DEFAULT_INPUT_COLL = "artbench_points"
DEFAULT_ARTIST_ENTITY_COLL = "entities"          # from the artist social bootstrap
DEFAULT_ARTWORK_ENTITY_COLL = "artwork_entities"
DEFAULT_ARTWORK_EDGE_COLL = "artwork_edges"

DEFAULT_CLASS_NAMES = ["impressionism", "post_impressionism"]

DEFAULT_OUTPUT_DIR = Path("data")
DEFAULT_SEED_PATH = DEFAULT_OUTPUT_DIR / "wikidata_artworks_seed.jsonl"
DEFAULT_QID_PATH = DEFAULT_OUTPUT_DIR / "wikidata_artwork_qids.jsonl"
DEFAULT_PROFILE_PATH = DEFAULT_OUTPUT_DIR / "wikidata_artwork_profiles.jsonl"

WIKIDATA_API = "https://www.wikidata.org/w/api.php"

DEFAULT_HEADERS = {
    # IMPORTANT: set a real contact for sustained crawling
    "User-Agent": "NOI/0.1 (research; contact: you@example.com) Python requests"
}


# -----------------------------
# Utility
# -----------------------------

def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def norm_ws(s: str) -> str:
    return " ".join(str(s).strip().split())


def clean_name(s: str) -> str:
    s = norm_ws(s or "")
    if not s:
        return ""
    # remove parentheses content deterministically
    out = []
    depth = 0
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
    return norm_ws("".join(out))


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


# -----------------------------
# Rate limiting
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


# -----------------------------
# Wikidata API wrappers
# -----------------------------

def wbsearchentities(
    session: requests.Session,
    headers: Dict[str, str],
    search: str,
    limit: int = 10,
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


def wbgetentities(
    session: requests.Session,
    headers: Dict[str, str],
    qids: List[str],
    props: str = "claims|labels|sitelinks",
    timeout: int = 60,
) -> Dict[str, Any]:
    ids = "|".join(qids)
    params = {
        "action": "wbgetentities",
        "ids": ids,
        "props": props,
        "languages": "en",
        "format": "json",
    }
    r = session.get(WIKIDATA_API, params=params, headers=headers, timeout=timeout)
    r.raise_for_status()
    return r.json().get("entities", {})


def _claim_values(claims: Dict[str, Any], pid: str) -> List[Any]:
    out = []
    for stmt in (claims or {}).get(pid, []):
        try:
            out.append(stmt["mainsnak"]["datavalue"]["value"])
        except Exception:
            continue
    return out


def _dv_entity_id(dv: Any) -> Optional[str]:
    if isinstance(dv, dict) and "id" in dv:
        return dv["id"]
    return None


def _dv_time(dv: Any) -> Optional[str]:
    if isinstance(dv, dict) and "time" in dv:
        return dv["time"]
    return None


def _dv_string(dv: Any) -> Optional[str]:
    if isinstance(dv, str):
        return dv
    if isinstance(dv, dict) and "text" in dv:
        return dv.get("text")
    return None


def extract_entity_ids(claims: Dict[str, Any], pid: str) -> List[str]:
    ids = []
    for dv in _claim_values(claims, pid):
        eid = _dv_entity_id(dv)
        if eid:
            ids.append(eid)
    return dedupe_keep_order(ids)


# -----------------------------
# Title heuristics
# -----------------------------

def title_guess_from_filename(filename: str) -> str:
    stem = re.sub(r"\.(jpg|jpeg|png|webp)$", "", filename or "", flags=re.IGNORECASE)
    if "_" in stem:
        stem = stem.split("_", 1)[1]
    stem = stem.replace("-", " ")
    return norm_ws(stem)


def _strip_trailing_year(s: str) -> str:
    # remove trailing " 1888" or "-1888" or "(1888)" etc. if present
    s = re.sub(r"\s*[\(\[]?\s*(1[0-9]{3}|20[0-2][0-9])\s*[\)\]]?\s*$", "", s)
    s = re.sub(r"\s*-\s*(1[0-9]{3}|20[0-2][0-9])\s*$", "", s)
    return norm_ws(s)


def title_guess_from_wikiart_url(url: Optional[str]) -> str:
    """
    Use the last path segment of the WikiArt URL as a more canonical title guess than the filename.
    """
    if not url:
        return ""
    try:
        p = urllib.parse.urlparse(url)
        last = (p.path or "").split("/")[-1]
        last = urllib.parse.unquote(last)
        last = re.sub(r"\.(jpg|jpeg|png|webp)$", "", last, flags=re.IGNORECASE)
        last = last.replace("-", " ").replace("_", " ")
        last = norm_ws(last)
        last = _strip_trailing_year(last)
        return last
    except Exception:
        return ""


def build_artwork_queries(title_guess: str, artist_label: Optional[str]) -> List[str]:
    t = clean_name(title_guess)
    q: List[str] = []
    if t:
        q.append(t)
        q.append(t.title())
    if t and artist_label:
        al = clean_name(artist_label)
        if al:
            q.append(f"{t} {al}")
            q.append(f"{t} by {al}")
            q.append(f"\"{t}\" {al}")
    return dedupe_keep_order(q)


# -----------------------------
# Candidate validation
# -----------------------------

# The instance_of list is intentionally permissive; it only blocks obvious non-art items.
P31_ALLOWED = {
    "Q3305213",   # painting
    "Q838948",    # work of art
    "Q4502142",   # visual artwork
    "Q174705",    # artwork (general)
    "Q17537576",  # painting (variant)
}

PID_CREATOR = "P170"
PID_INSTANCE_OF = "P31"


def validate_artwork_candidate(entity_json: Dict[str, Any], artist_qid: Optional[str]) -> bool:
    claims = (entity_json or {}).get("claims", {})

    # If P31 exists, require that it intersects allowed types
    p31 = set(extract_entity_ids(claims, PID_INSTANCE_OF))
    if p31 and not (p31 & P31_ALLOWED):
        return False

    # If creator claims exist, require creator matches our artist_qid (if provided)
    if artist_qid:
        creators = set(extract_entity_ids(claims, PID_CREATOR))
        if creators and artist_qid not in creators:
            return False

    return True


def resolve_artwork_qid_once(
    session: requests.Session,
    headers: Dict[str, str],
    limiter: RateLimiter,
    queries: List[str],
    artist_qid: Optional[str],
    search_limit: int,
    max_hits_to_check: int,
) -> Dict[str, Any]:
    last_err = None
    for rank, q in enumerate(queries, start=1):
        try:
            hits = wbsearchentities(session, headers, q, limit=search_limit)
            limiter.wait()
            if not hits:
                continue

            hit_qids = [h.get("id") for h in hits[:max_hits_to_check] if h.get("id")]
            if not hit_qids:
                continue

            ents = wbgetentities(session, headers, hit_qids, props="claims|labels")
            limiter.wait()

            for h in hits[:max_hits_to_check]:
                qid = h.get("id")
                if not qid:
                    continue
                if validate_artwork_candidate(ents.get(qid, {}), artist_qid=artist_qid):
                    label = ((ents.get(qid, {}).get("labels") or {}).get("en") or {}).get("value")
                    return {
                        "ok": True,
                        "qid": qid,
                        "label": label or h.get("label"),
                        "description": h.get("description"),
                        "used_query": q,
                        "used_query_rank": rank,
                    }

            last_err = f"No validated candidate for query='{q}'"
        except Exception as e:
            last_err = repr(e)
            continue

    return {"ok": False, "error": last_err or "No hits"}


def resolve_artwork_qid_with_fallback(
    session: requests.Session,
    headers: Dict[str, str],
    limiter: RateLimiter,
    filename_title: str,
    wikiart_title: str,
    artist_label: Optional[str],
    artist_qid: Optional[str],
    search_limit: int,
    max_hits_to_check: int,
) -> Dict[str, Any]:
    """
    Two-pass resolver:
      pass 1: filename title
      pass 2: wikiart url slug title (only if different and non-empty)
    """
    # Pass 1: filename-derived
    q1 = build_artwork_queries(filename_title, artist_label)
    res1 = resolve_artwork_qid_once(
        session, headers, limiter, q1, artist_qid, search_limit, max_hits_to_check
    )
    if res1.get("ok"):
        res1["resolver_pass"] = "filename"
        return res1

    # Pass 2: wikiart-url-derived (only if it gives a different/non-empty title)
    w = clean_name(wikiart_title)
    f = clean_name(filename_title)
    if w and (w.lower() != f.lower()):
        q2 = build_artwork_queries(w, artist_label)
        res2 = resolve_artwork_qid_once(
            session, headers, limiter, q2, artist_qid, search_limit, max_hits_to_check
        )
        if res2.get("ok"):
            res2["resolver_pass"] = "wikiart_url"
            res2["filename_pass_error"] = res1.get("error")
            return res2

    res1["resolver_pass"] = "filename"
    if w and (w.lower() != f.lower()):
        res1["wikiart_title_guess"] = w
    return res1


# -----------------------------
# Profiles via Wikidata API
# -----------------------------

PROP = {
    "inception": "P571",
    "creator": "P170",
    "collection": "P195",
    "location": "P276",
    "genre": "P136",
    "material": "P186",
    "depicts": "P180",
    "image": "P18",
    "inventory": "P217",
    "country": "P17",
    "instance_of": "P31",
}


def wbgetentities_labels(
    session: requests.Session,
    headers: Dict[str, str],
    qids: List[str],
    timeout: int = 60,
) -> Dict[str, str]:
    ents = wbgetentities(session, headers, qids, props="labels", timeout=timeout)
    out = {}
    for q, e in ents.items():
        lbl = (e.get("labels") or {}).get("en", {}).get("value")
        if lbl:
            out[q] = lbl
    return out


def build_artwork_profiles(
    session: requests.Session,
    headers: Dict[str, str],
    limiter: RateLimiter,
    qids: List[str],
    batch_size: int = 25,
) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    all_entities: Dict[str, Any] = {}

    for i in tqdm(range(0, len(qids), batch_size), desc="Wikidata API artwork entity batches"):
        chunk = qids[i:i+batch_size]
        ents = wbgetentities(session, headers, chunk, props="claims|labels|sitelinks", timeout=60)
        limiter.wait()
        all_entities.update(ents)

    ref_ids: set[str] = set()
    for ent in all_entities.values():
        claims = ent.get("claims", {})
        for pid in PROP.values():
            for dv in _claim_values(claims, pid):
                eid = _dv_entity_id(dv)
                if eid:
                    ref_ids.add(eid)

    ref_ids_list = sorted(ref_ids)
    label_map: Dict[str, str] = {}
    for i in tqdm(range(0, len(ref_ids_list), batch_size), desc="Wikidata API artwork label batches"):
        chunk = ref_ids_list[i:i+batch_size]
        label_map.update(wbgetentities_labels(session, headers, chunk, timeout=60))
        limiter.wait()

    for q in qids:
        ent = all_entities.get(q, {})
        label = ((ent.get("labels") or {}).get("en") or {}).get("value")
        sitelinks = ent.get("sitelinks") or {}
        wiki_en_title = (sitelinks.get("enwiki") or {}).get("title")
        claims = ent.get("claims", {})

        def lab_list(pid: str) -> List[str]:
            vals = []
            for dv in _claim_values(claims, pid):
                eid = _dv_entity_id(dv)
                if eid and eid in label_map:
                    vals.append(label_map[eid])
            return dedupe_keep_order(vals)

        def time_one(pid: str) -> List[str]:
            for dv in _claim_values(claims, pid):
                t = _dv_time(dv)
                if t:
                    return [t]
            return []

        def str_one(pid: str) -> List[str]:
            for dv in _claim_values(claims, pid):
                s = _dv_string(dv)
                if s:
                    return [str(s)]
            return []

        prof = {
            "qid": q,
            "label": label,
            "wikipedia_en_title": [wiki_en_title] if wiki_en_title else [],
            "inception": time_one(PROP["inception"]),
            "creator_labels": lab_list(PROP["creator"]),
            "collection_labels": lab_list(PROP["collection"]),
            "location_labels": lab_list(PROP["location"]),
            "country_labels": lab_list(PROP["country"]),
            "genre_labels": lab_list(PROP["genre"]),
            "material_labels": lab_list(PROP["material"]),
            "depicts_labels": lab_list(PROP["depicts"]),
            "instance_of_labels": lab_list(PROP["instance_of"]),
            "inventory": str_one(PROP["inventory"]),
            "image": str_one(PROP["image"]),
        }
        out[q] = prof

    return out


# -----------------------------
# Mongo ingest
# -----------------------------

def make_node_id(node_type: str, label: str) -> str:
    return f"{node_type}:{norm_ws(label).lower().replace(' ', '_')}"


def ensure_indexes(db, node_coll: str, edge_coll: str) -> None:
    db[node_coll].create_index([("type", 1)])
    db[node_coll].create_index([("label", 1)])
    db[edge_coll].create_index([("src_id", 1)])
    db[edge_coll].create_index([("dst_id", 1)])
    db[edge_coll].create_index([("relation", 1)])
    db[edge_coll].create_index([("src_id", 1), ("relation", 1)])


def upsert_nodes_and_edges(
    db,
    node_coll: str,
    edge_coll: str,
    rows: List[Dict[str, Any]],
) -> Tuple[int, int]:
    node_ops: List[UpdateOne] = []
    edge_ops: List[UpdateOne] = []

    def upsert_node(_id: str, node_type: str, label: str, extra: Optional[dict] = None):
        doc = {"_id": _id, "type": node_type, "label": label, "updated_at": utc_now_iso()}
        if extra:
            doc.update(extra)
        node_ops.append(UpdateOne(
            {"_id": _id},
            {"$set": doc, "$setOnInsert": {"created_at": utc_now_iso()}},
            upsert=True,
        ))

    def upsert_edge(src: str, rel: str, dst: str, provenance: Optional[dict] = None):
        _id = f"{src}|{rel}|{dst}"
        doc: Dict[str, Any] = {"_id": _id, "src_id": src, "dst_id": dst, "relation": rel, "updated_at": utc_now_iso()}
        if provenance:
            doc["provenance"] = provenance
        edge_ops.append(UpdateOne(
            {"_id": _id},
            {"$set": doc, "$setOnInsert": {"created_at": utc_now_iso()}},
            upsert=True,
        ))

    ok_profiles = 0
    for r in tqdm(rows, desc="Ingest artwork profiles"):
        if not r.get("ok"):
            continue
        ok_profiles += 1
        artwork_key = r.get("artwork_key")
        qid = r.get("qid")
        src_id = qid if qid else f"artbench:{artwork_key}"
        prof = r.get("profile") or {}
        label = prof.get("label") or r.get("wikiart_title_guess") or r.get("title_guess") or (artwork_key or qid or "unknown_artwork")

        upsert_node(src_id, "artwork", label, extra={
            "source": "wikidata" if qid else "artbench",
            "qid": qid,
            "artwork_key": artwork_key,
            "filename": r.get("filename"),
            "class_name": r.get("class_name"),
            "split_folder": r.get("split_folder"),
            "artist_string": r.get("artist_string"),
            "artist_qid": r.get("artist_qid"),
            "artist_label": r.get("artist_label"),
            "wikiart_url": r.get("wikiart_url"),
            "title_guess": r.get("title_guess"),
            "wikiart_title_guess": r.get("wikiart_title_guess"),
            "resolver_pass": r.get("resolver_pass"),
            "used_query": r.get("used_query"),
            "used_query_rank": r.get("used_query_rank"),
            "filename_pass_error": r.get("filename_pass_error"),
            "fetched_at": r.get("fetched_at"),
            "profile": prof,
        })

        # creator edge (artwork -> artist)
        if r.get("artist_qid"):
            upsert_edge(src_id, "creator", r["artist_qid"], provenance={"provider": "wikidata", "property": "P170"})

        def add_label_edges(rel: str, labels: List[str], node_type: str, pid: str):
            for lbl in labels or []:
                nid = make_node_id(node_type, lbl)
                upsert_node(nid, node_type, lbl, extra={"source": "wikidata"})
                upsert_edge(src_id, rel, nid, provenance={"provider": "wikidata", "property": pid})

        add_label_edges("collection", prof.get("collection_labels"), "institution", "P195")
        add_label_edges("location", prof.get("location_labels"), "place", "P276")
        add_label_edges("genre", prof.get("genre_labels"), "genre", "P136")
        add_label_edges("material", prof.get("material_labels"), "material", "P186")
        add_label_edges("depicts", prof.get("depicts_labels"), "depicts", "P180")
        add_label_edges("instance_of", prof.get("instance_of_labels"), "instance_of", "P31")

    node_res = db[node_coll].bulk_write(node_ops, ordered=False) if node_ops else None
    edge_res = db[edge_coll].bulk_write(edge_ops, ordered=False) if edge_ops else None

    node_n = 0
    edge_n = 0
    if node_res:
        node_n = (node_res.upserted_count or 0) + (node_res.modified_count or 0)
    if edge_res:
        edge_n = (edge_res.upserted_count or 0) + (edge_res.modified_count or 0)

    print(f"[ingest] processed ok profiles: {ok_profiles}")
    return node_n, edge_n


# -----------------------------
# Stages
# -----------------------------

def discover_artworks(
    coll,
    class_names: List[str],
    max_docs_sample: int,
    max_artworks: Optional[int],
    random_seed: int,
) -> List[Dict[str, Any]]:
    pipeline = [
        {"$match": {"class_name": {"$in": class_names}}},
        {"$sample": {"size": int(max_docs_sample)}},
        {"$project": {"_id": 0, "artwork_key": 1, "filename": 1, "class_name": 1, "split_folder": 1, "artist_string": 1, "meta": 1}},
    ]
    docs = list(coll.aggregate(pipeline))
    reps: Dict[str, Dict[str, Any]] = {}
    for d in docs:
        k = d.get("artwork_key") or d.get("filename")
        if k and k not in reps:
            reps[k] = d
    keys = list(reps.keys())
    random.seed(random_seed)
    random.shuffle(keys)
    if max_artworks is not None:
        keys = keys[:max_artworks]
    return [reps[k] for k in keys]


def stage_discover(args) -> List[Dict[str, Any]]:
    client = MongoClient(args.mongo_uri)
    db = client[args.db]
    coll = db[args.input_coll]

    # map artist_string -> (artist_qid, artist_label)
    artist_map: Dict[str, Tuple[str, Optional[str]]] = {}
    for e in db[args.artist_entity_coll].find(
        {"type": "artist", "artist_string": {"$exists": True, "$ne": None}},
        {"_id": 1, "artist_string": 1, "label": 1},
    ):
        artist_map[e["artist_string"]] = (e["_id"], e.get("label"))

    raw = discover_artworks(
        coll,
        args.class_names,
        args.max_docs_sample,
        args.max_artworks,
        args.random_seed,
    )

    seeds: List[Dict[str, Any]] = []
    for d in raw:
        artwork_key = d.get("artwork_key") or d.get("filename")
        filename = d.get("filename") or ""
        artist_string = d.get("artist_string") or ""
        meta = d.get("meta") or {}

        artist_qid, artist_label = artist_map.get(artist_string, (None, None))
        # bootstrap_wikidata_artworks v1 used meta.url; keep flexible
        wikiart_url = meta.get("url") or meta.get("image_url") or meta.get("image") or meta.get("src")

        filename_title = title_guess_from_filename(filename)
        wikiart_title = title_guess_from_wikiart_url(wikiart_url)

        seeds.append({
            "artwork_key": artwork_key,
            "filename": filename,
            "class_name": d.get("class_name"),
            "split_folder": d.get("split_folder"),
            "artist_string": artist_string,
            "artist_qid": artist_qid,
            "artist_label": artist_label,
            "wikiart_url": wikiart_url,
            "title_guess": filename_title,
            "wikiart_title_guess": wikiart_title,
            "discovered_at": utc_now_iso(),
            "class_names": args.class_names,
        })

    ensure_dir(args.output_dir)
    write_jsonl(args.seed_path, seeds)
    print(f"[discover] wrote {len(seeds)} artwork seeds -> {args.seed_path}")
    return seeds


def stage_qids(args, seeds: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    ensure_dir(args.output_dir)

    # existing: artwork_key -> row
    existing = read_jsonl_by_key(args.qid_path, key="artwork_key")
    out_map = dict(existing)

    session = requests.Session()
    limiter = RateLimiter(min_interval_s=args.api_min_interval_s)

    def should_try(row: Optional[dict]) -> bool:
        if row is None:
            return True
        # SUCCESS rows are never redone
        if row.get("ok") is True:
            return False
        # retry failures by default (this is the point of v2)
        return True

    todo = [s for s in seeds if s.get("artwork_key") and should_try(out_map.get(str(s["artwork_key"])))]
    for s in tqdm(todo, desc="Resolve artwork QIDs (v2)"):
        res = resolve_artwork_qid_with_fallback(
            session=session,
            headers=args.headers,
            limiter=limiter,
            filename_title=s.get("title_guess") or "",
            wikiart_title=s.get("wikiart_title_guess") or "",
            artist_label=s.get("artist_label"),
            artist_qid=s.get("artist_qid"),
            search_limit=args.search_limit,
            max_hits_to_check=args.max_hits_to_check,
        )
        row = {
            "artwork_key": s.get("artwork_key"),
            "filename": s.get("filename"),
            "class_name": s.get("class_name"),
            "split_folder": s.get("split_folder"),
            "artist_string": s.get("artist_string"),
            "artist_qid": s.get("artist_qid"),
            "artist_label": s.get("artist_label"),
            "wikiart_url": s.get("wikiart_url"),
            "title_guess": s.get("title_guess"),
            "wikiart_title_guess": s.get("wikiart_title_guess"),
            "fetched_at": utc_now_iso(),
            **res,
        }
        out_map[str(s["artwork_key"])] = row

    rows = [out_map[k] for k in sorted(out_map.keys())]
    write_jsonl(args.qid_path, rows)
    print(f"[qids] wrote {len(rows)} rows -> {args.qid_path}")
    return rows


def stage_profiles(args, qid_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    ensure_dir(args.output_dir)

    existing = read_jsonl_by_key(args.profile_path, key="qid")
    out_map = dict(existing)

    qids = sorted({r["qid"] for r in qid_rows if r.get("ok") and r.get("qid")})
    todo = [q for q in qids if q not in out_map]

    if todo:
        session = requests.Session()
        limiter = RateLimiter(min_interval_s=args.api_min_interval_s)
        profiles = build_artwork_profiles(
            session=session,
            headers=args.headers,
            limiter=limiter,
            qids=todo,
            batch_size=args.api_batch_size,
        )
        for q, prof in profiles.items():
            out_map[q] = {"ok": True, "qid": q, "profile": prof, "fetched_at": utc_now_iso()}

    # Attach profiles to qid_rows (for ingest)
    prof_rows: List[Dict[str, Any]] = []
    for r in qid_rows:
        if not r.get("ok") or not r.get("qid"):
            continue
        rr = dict(r)
        rr["profile"] = (out_map.get(r["qid"]) or {}).get("profile") or {}
        prof_rows.append(rr)

    write_jsonl(args.profile_path, [out_map[k] for k in sorted(out_map.keys())])
    print(f"[profiles] wrote {len(out_map)} rows -> {args.profile_path}")
    return prof_rows


def stage_ingest(args, profile_rows: List[Dict[str, Any]]) -> None:
    client = MongoClient(args.mongo_uri)
    db = client[args.db]

    if args.drop_artwork_collections:
        print(f"[WARN] Dropping collections: {args.artwork_entity_coll}, {args.artwork_edge_coll}")
        db.drop_collection(args.artwork_entity_coll)
        db.drop_collection(args.artwork_edge_coll)

    ensure_indexes(db, args.artwork_entity_coll, args.artwork_edge_coll)

    node_n, edge_n = upsert_nodes_and_edges(db, args.artwork_entity_coll, args.artwork_edge_coll, profile_rows)
    print(f"[mongo] artwork_entities upserted/modified: {node_n}")
    print(f"[mongo] artwork_edges upserted/modified:    {edge_n}")
    print(f"[mongo] artwork_entities total: {db[args.artwork_entity_coll].count_documents({})}")
    print(f"[mongo] artwork_edges total:    {db[args.artwork_edge_coll].count_documents({})}")


# -----------------------------
# CLI / main
# -----------------------------

def parse_args(argv: Optional[List[str]] = None):
    p = argparse.ArgumentParser(
        description="Bootstrap Wikidata metadata for ArtBench artworks (NOI) — v2 with WikiArt URL fallback resolver."
    )

    p.add_argument("--mongo_uri", default=DEFAULT_MONGO_URI)
    p.add_argument("--db", default=DEFAULT_DB)

    p.add_argument("--input_coll", default=DEFAULT_INPUT_COLL)
    p.add_argument("--artist_entity_coll", default=DEFAULT_ARTIST_ENTITY_COLL)
    p.add_argument("--artwork_entity_coll", default=DEFAULT_ARTWORK_ENTITY_COLL)
    p.add_argument("--artwork_edge_coll", default=DEFAULT_ARTWORK_EDGE_COLL)

    p.add_argument("--class_names", nargs="+", default=DEFAULT_CLASS_NAMES)
    p.add_argument("--output_dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    p.add_argument("--seed_path", type=Path, default=DEFAULT_SEED_PATH)
    p.add_argument("--qid_path", type=Path, default=DEFAULT_QID_PATH)
    p.add_argument("--profile_path", type=Path, default=DEFAULT_PROFILE_PATH)

    p.add_argument("--max_docs_sample", type=int, default=6000, help="Mongo $sample size for artworks.")
    p.add_argument("--max_artworks", type=int, default=None, help="Optional cap on number of artworks.")
    p.add_argument("--random_seed", type=int, default=0)

    p.add_argument("--api_batch_size", type=int, default=25)
    p.add_argument("--api_min_interval_s", type=float, default=0.15)

    p.add_argument("--search_limit", type=int, default=10)
    p.add_argument("--max_hits_to_check", type=int, default=5)

    p.add_argument("--drop_artwork_collections", action="store_true", help="WARNING: drop artwork collections before ingest.")
    p.add_argument("--stage", choices=["all", "discover", "qids", "profiles", "ingest"], default="all")

    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    args.headers = dict(DEFAULT_HEADERS)
    ensure_dir(args.output_dir)

    if args.stage in ("all", "discover"):
        seeds = stage_discover(args)
    else:
        seeds = list(read_jsonl_by_key(args.seed_path, key="artwork_key").values())
        if not seeds:
            print(f"[ERROR] Seed file missing/empty: {args.seed_path}. Run with --stage discover or --stage all.")
            return 2

    if args.stage in ("all", "qids"):
        qid_rows = stage_qids(args, seeds)
    else:
        qid_rows = list(read_jsonl_by_key(args.qid_path, key="artwork_key").values())
        if not qid_rows:
            print(f"[ERROR] QID file missing/empty: {args.qid_path}. Run with --stage qids or --stage all.")
            return 2

    if args.stage in ("all", "profiles"):
        profile_rows = stage_profiles(args, qid_rows)
    else:
        prof_map = read_jsonl_by_key(args.profile_path, key="qid")
        profile_rows = []
        for r in qid_rows:
            if r.get("ok") and r.get("qid"):
                rr = dict(r)
                rr["profile"] = (prof_map.get(r["qid"]) or {}).get("profile") or {}
                profile_rows.append(rr)
        if not profile_rows:
            print(f"[ERROR] Profile file missing/empty: {args.profile_path}. Run with --stage profiles or --stage all.")
            return 2

    if args.stage in ("all", "ingest"):
        stage_ingest(args, profile_rows)

    print("[done]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
