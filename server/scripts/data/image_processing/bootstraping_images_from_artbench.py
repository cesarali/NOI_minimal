#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
bootstraping_images_from_artbench.py

Purpose
-------
Bootstraps the "image side" of NOI from an ArtBench-style imagefolder layout:

  {image_root}/{split}/{target_class}/<filename>.jpg

For each artwork:
1) Parse redundant artist/title hints from filename and (optionally) CSV metadata.
2) Compute DINOv2 ViT-S/14 embeddings (skip if already in Mongo for same model+rev).
3) Compute a 2D layout (default t-SNE; option UMAP) over a chosen population.
4) Upsert to MongoDB and export a JSONL snapshot for reproducibility/debugging.

Key defaults (per user request)
------------------------------
- target_class: "impressionism"
- MONGO_URI:   "mongodb://localhost:27018"
- DB_NAME:     "noi"
- COLL_NAME:   "artbench_points"
- JSONL path:  /home/cesarali/VirtualInsight/NOI_beta/server/data/noi_artbench_points_{target_class}.jsonl

Notes on join robustness
------------------------
We store redundant forms of artist/title to support later Wikidata joins.
In particular we store:
- filename-derived tokens (artist/title from before/after first underscore)
- normalized slugs (lowercase, hyphenated)
- a Wikidata query string (hyphens -> spaces), mirroring the social scraper resolve logic

Run modes
---------
--run_mode full      : compute + write Mongo + write JSONL
--run_mode no_db     : compute + write JSONL only (no Mongo)
--run_mode no_write  : compute but write nothing
--run_mode scan_only : scan + parse + preview only (no compute)

Example
-------
python bootstraping_images_from_artbench.py \
  --image_root /home/cesarali/VirtualInsight/NOI_beta/server/data/artbench-10-imagefolder-split-full \
  --target_class impressionism \
  --max_images 200 \
  --run_mode full
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image
from tqdm.auto import tqdm

from pymongo import MongoClient, UpdateOne, ASCENDING

import torch
import torch.nn.functional as F
import torchvision.transforms as T
from sklearn.manifold import TSNE


# -----------------------------
# Defaults (as requested)
# -----------------------------
DEFAULT_TARGET_CLASS = "impressionism"

MONGO_URI_DEFAULT = "mongodb://localhost:27018"
DB_NAME_DEFAULT = "noi"
COLL_NAME_DEFAULT = "artbench_points"

JSONL_TEMPLATE_DEFAULT = "/home/cesarali/VirtualInsight/NOI_beta/server/data/noi_artbench_points_{target_class}.jsonl"

# Recommended default to match your static serving setup used earlier.
IMAGE_ROOT_DEFAULT = "/home/cesarali/VirtualInsight/NOI_beta/server/data/artbench-10-imagefolder-split-full"
CSV_DEFAULT = "/home/cesarali/VirtualInsight/NOI_beta/server/data/artbench-10-imagefolder-split-full/ArtBench-10.csv"


# -----------------------------
# Normalization helpers
# -----------------------------
_slug_re = re.compile(r"[^a-z0-9]+")


def normalize_slug(s: str) -> str:
    """Lowercase, keep [a-z0-9], collapse others to '-'."""
    s = (s or "").strip().lower()
    s = s.replace("_", "-")
    s = _slug_re.sub("-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s


def normalize_query_for_wikidata(s: str) -> str:
    """
    Mirror the Wikidata MWAPI EntitySearch normalization used in the social scraper:
    label.replace("-", " ") + whitespace collapse.
    """
    s = (s or "").strip()
    s = s.replace("-", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def stable_sha1(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


def split_artist_and_title_from_filename(stem: str) -> Tuple[str, str]:
    """
    adam-baltatu_arge-valley -> ("adam-baltatu", "arge-valley")
    If no underscore: (stem, "")
    """
    if "_" in stem:
        a, t = stem.split("_", 1)
        return a, t
    return stem, ""


# -----------------------------
# Data structures
# -----------------------------
@dataclass(frozen=True)
class ImageItem:
    abs_path: Path
    rel_path: str
    split_folder: str
    class_name: str
    filename: str
    stem: str
    artist_from_filename: str
    title_from_filename: str


@dataclass(frozen=True)
class EmbeddingSpec:
    model: str = "dinov2_vits14"
    rev: str = "torchhub_facebookresearch_dinov2"
    dim: int = 384
    norm: str = "l2"


@dataclass(frozen=True)
class LayoutSpec:
    method: str = "tsne"  # tsne|umap
    name: str = "tsne_2d"
    version: str = "v1"
    random_state: int = 0
    tsne_perplexity: float = 30.0
    tsne_init: str = "pca"
    tsne_learning_rate: str = "auto"
    tsne_max_iter: int = 1500


# -----------------------------
# Discovery
# -----------------------------
def discover_images(
    image_root: Path,
    target_class: str,
    splits: Sequence[str],
    exts: Sequence[str] = (".jpg", ".jpeg", ".png", ".webp"),
    max_images: Optional[int] = None,
) -> List[ImageItem]:
    image_root = image_root.resolve()
    out: List[ImageItem] = []
    for split in splits:
        class_dir = image_root / split / target_class
        if not class_dir.exists():
            continue

        for p in class_dir.rglob("*"):
            if not p.is_file():
                continue
            if p.suffix.lower() not in exts:
                continue

            rel_path = p.resolve().relative_to(image_root).as_posix()
            filename = p.name
            stem = p.stem

            a_fn, t_fn = split_artist_and_title_from_filename(stem)

            out.append(
                ImageItem(
                    abs_path=p.resolve(),
                    rel_path=rel_path,
                    split_folder=split,
                    class_name=target_class,
                    filename=filename,
                    stem=stem,
                    artist_from_filename=a_fn,
                    title_from_filename=t_fn,
                )
            )
            if max_images is not None and len(out) >= max_images:
                return out
    return out


# -----------------------------
# Metadata (CSV) join
# -----------------------------
def load_metadata_lookup(csv_path: Optional[Path]) -> Dict[str, Dict[str, Any]]:
    """
    Returns filename_lower -> metadata_row_dict.
    Prefer a column named 'name' (as used previously in notebook ingestion).

    If the CSV is missing or doesn't contain obvious filename keys, returns {}.
    """
    if csv_path is None or not csv_path.exists():
        return {}

    try:
        import pandas as pd
    except Exception:
        # keep this script lightweight; metadata is optional
        return {}

    meta = pd.read_csv(csv_path)
    cols = [c.lower() for c in meta.columns]

    # Prefer "name"
    if "name" in cols:
        name_col = meta.columns[cols.index("name")]
        meta["_filename_key"] = meta[name_col].astype(str).str.strip().str.lower()
    else:
        # Fallback: find a column containing mostly image filenames
        cand = None
        for c in meta.columns:
            s = meta[c].dropna().astype(str)
            if len(s) == 0:
                continue
            hit = s.str.lower().str.endswith((".jpg", ".jpeg", ".png", ".webp")).mean()
            if hit > 0.3:
                cand = c
                break
        if cand is None:
            return {}
        meta["_filename_key"] = (
            meta[cand].astype(str).apply(lambda x: Path(x).name.lower().strip())
        )

    meta = meta.drop_duplicates("_filename_key", keep="first")
    lookup = meta.set_index("_filename_key").to_dict(orient="index")
    for v in lookup.values():
        v.pop("_filename_key", None)
    return lookup


# -----------------------------
# Encoder (DINOv2)
# -----------------------------
def load_dinov2(device: str) -> torch.nn.Module:
    """
    Loads DINOv2 ViT-S/14 via torch.hub for consistency with prior pipeline.
    Requires internet on first run unless cached by torch.hub.
    """
    model = torch.hub.load("facebookresearch/dinov2", "dinov2_vits14")
    model.eval().to(device)
    return model


def make_transform(image_size: int = 224) -> T.Compose:
    # Minimal transform (your earlier notebook resized to 224 and used model(x) + L2 normalize)
    return T.Compose(
        [
            T.Resize((image_size, image_size)),
            T.ToTensor(),
        ]
    )


@torch.no_grad()
def embed_batch(
    model: torch.nn.Module, batch: torch.Tensor, device: str
) -> torch.Tensor:
    z = model(batch.to(device, non_blocking=True))
    z = F.normalize(z, dim=-1)
    return z


# -----------------------------
# Mongo helpers
# -----------------------------
def get_coll(mongo_uri: str, db_name: str, coll_name: str):
    client = MongoClient(mongo_uri)
    return client[db_name][coll_name]


def ensure_indexes(coll) -> None:
    coll.create_index([("artwork_key", ASCENDING)], unique=True)
    coll.create_index(
        [("dataset", ASCENDING), ("class_name", ASCENDING), ("split_folder", ASCENDING)]
    )
    coll.create_index([("embedding.model", ASCENDING), ("embedding.rev", ASCENDING)])
    coll.create_index([("meta.artist", ASCENDING)])


def fetch_existing_embedding_keys(
    coll, artwork_keys: Sequence[str], emb: EmbeddingSpec
) -> set:
    if not artwork_keys:
        return set()
    cur = coll.find(
        {
            "artwork_key": {"$in": list(artwork_keys)},
            "embedding.model": emb.model,
            "embedding.rev": emb.rev,
            "embedding.vec": {"$exists": True},
        },
        {"artwork_key": 1},
    )
    return {d["artwork_key"] for d in cur}


def bulk_upsert_docs(
    coll, docs: Sequence[Dict[str, Any]], chunk_size: int = 500
) -> None:
    ops: List[UpdateOne] = []
    for d in docs:
        ops.append(
            UpdateOne({"artwork_key": d["artwork_key"]}, {"$set": d}, upsert=True)
        )
        if len(ops) >= chunk_size:
            coll.bulk_write(ops, ordered=False)
            ops = []
    if ops:
        coll.bulk_write(ops, ordered=False)


# -----------------------------
# Document construction (redundant join fields)
# -----------------------------
def make_artwork_key(filename: str) -> str:
    # Keep compatibility with earlier ingestion
    return f"artbench10:{filename}"


def build_doc_base(
    it: ImageItem, image_root: Path, meta_lookup: Dict[str, Dict[str, Any]]
) -> Dict[str, Any]:
    meta = meta_lookup.get(it.filename.strip().lower(), {}) if meta_lookup else {}

    # metadata fields are not guaranteed; keep redundancy
    artist_meta = str(
        meta.get("artist") or meta.get("author") or meta.get("Artist") or ""
    ).strip()
    title_meta = str(meta.get("title") or meta.get("Title") or "").strip()

    artist_fn_slug = normalize_slug(it.artist_from_filename)
    title_fn_slug = normalize_slug(it.title_from_filename)

    artist_meta_slug = normalize_slug(artist_meta) if artist_meta else ""
    title_meta_slug = normalize_slug(title_meta) if title_meta else ""

    # canonical (prefer metadata if present)
    artist_canon_slug = artist_meta_slug or artist_fn_slug
    title_canon_slug = title_meta_slug or title_fn_slug

    doc: Dict[str, Any] = {
        "artwork_key": make_artwork_key(it.filename),
        "dataset": "artbench10",
        "split_folder": it.split_folder,
        "class_name": it.class_name,
        "filename": it.filename,
        "rel_path": it.rel_path,
        "abs_path": str(it.abs_path),
        "image_root": str(image_root.resolve()),
        # Keep the join field name used elsewhere in NOI (social pipeline expects entities.artist_string)
        "artist_string": artist_canon_slug,
        # Redundant structured variants for alignment/debugging
        "artist": {
            "from_filename": it.artist_from_filename,
            "from_metadata": artist_meta,
            "filename_slug": artist_fn_slug,
            "metadata_slug": artist_meta_slug,
            "canon_slug": artist_canon_slug,
            "wikidata_query": normalize_query_for_wikidata(artist_canon_slug),
            "hash": stable_sha1(artist_canon_slug) if artist_canon_slug else None,
        },
        "artwork": {
            "from_filename": it.title_from_filename,
            "from_metadata": title_meta,
            "filename_slug": title_fn_slug,
            "metadata_slug": title_meta_slug,
            "canon_slug": title_canon_slug,
            "wikidata_query": normalize_query_for_wikidata(title_canon_slug),
            "hash": stable_sha1(title_canon_slug) if title_canon_slug else None,
        },
        # passthrough meta (useful redundancy)
        "meta": meta if isinstance(meta, dict) else {},
    }
    return doc


def attach_embedding(doc: Dict[str, Any], vec: np.ndarray, emb: EmbeddingSpec) -> None:
    doc["embedding"] = {
        "model": emb.model,
        "rev": emb.rev,
        "dim": int(emb.dim),
        "norm": emb.norm,
        "vec": vec.tolist(),
    }


def attach_layout(
    doc: Dict[str, Any], xy: np.ndarray, spec: LayoutSpec, params: Dict[str, Any]
) -> None:
    doc.setdefault("layouts", {})
    doc["layouts"][spec.name] = {
        "x": float(xy[0]),
        "y": float(xy[1]),
        "version": spec.version,
        "params": params,
    }


# -----------------------------
# Layout computation
# -----------------------------
def compute_layout(
    X: np.ndarray, spec: LayoutSpec
) -> Tuple[np.ndarray, Dict[str, Any]]:
    if spec.method == "tsne":
        params = dict(
            perplexity=spec.tsne_perplexity,
            init=spec.tsne_init,
            learning_rate=spec.tsne_learning_rate,
            max_iter=spec.tsne_max_iter,
            random_state=spec.random_state,
            n_components=2,
        )
        Y = TSNE(**params).fit_transform(X).astype(np.float32)
        return Y, params

    if spec.method == "umap":
        try:
            import umap  # type: ignore
        except Exception as e:
            raise RuntimeError(
                "UMAP requested but 'umap-learn' is not installed."
            ) from e
        reducer = umap.UMAP(n_components=2, random_state=spec.random_state)
        Y = reducer.fit_transform(X).astype(np.float32)
        params = {"random_state": spec.random_state, "n_components": 2}
        return Y, params

    raise ValueError(f"Unknown layout method: {spec.method}")


def load_projection_population(
    coll,
    target_class: str,
    emb: EmbeddingSpec,
    population: str,
    run_keys: Sequence[str],
) -> Tuple[List[str], np.ndarray]:
    q: Dict[str, Any] = {
        "class_name": target_class,
        "embedding.model": emb.model,
        "embedding.rev": emb.rev,
        "embedding.vec": {"$exists": True},
    }
    if population == "run":
        q["artwork_key"] = {"$in": list(run_keys)}
    elif population == "db_class":
        pass
    else:
        raise ValueError("population must be one of: run, db_class")

    cur = coll.find(q, {"artwork_key": 1, "embedding.vec": 1})
    keys: List[str] = []
    vecs: List[np.ndarray] = []
    for d in cur:
        keys.append(d["artwork_key"])
        vecs.append(np.asarray(d["embedding"]["vec"], dtype=np.float32))
    if not keys:
        return [], np.zeros((0, emb.dim), dtype=np.float32)
    return keys, np.stack(vecs, axis=0)


# -----------------------------
# JSONL export
# -----------------------------
def export_jsonl(docs: Sequence[Dict[str, Any]], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")


# -----------------------------
# CLI / Main
# -----------------------------
def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(formatter_class=argparse.ArgumentDefaultsHelpFormatter)

    p.add_argument(
        "--image_root",
        type=str,
        default=IMAGE_ROOT_DEFAULT,
        help="Root folder containing {split}/{class}/...",
    )
    p.add_argument("--target_class", type=str, default=DEFAULT_TARGET_CLASS)
    p.add_argument(
        "--splits",
        type=str,
        default="train,test,val",
        help="Comma-separated split folder names under image_root.",
    )
    p.add_argument(
        "--max_images",
        type=int,
        default=None,
        help="For testing; limits scanned images.",
    )
    p.add_argument("--batch_size", type=int, default=64)
    p.add_argument(
        "--device", type=str, default="cuda" if torch.cuda.is_available() else "cpu"
    )

    p.add_argument(
        "--csv_path",
        type=str,
        default=CSV_DEFAULT,
        help="Optional ArtBench metadata CSV (used to add redundant artist/title).",
    )

    p.add_argument("--mongo_uri", type=str, default=MONGO_URI_DEFAULT)
    p.add_argument("--db_name", type=str, default=DB_NAME_DEFAULT)
    p.add_argument("--coll_name", type=str, default=COLL_NAME_DEFAULT)

    p.add_argument(
        "--recompute_embedding",
        action="store_true",
        help="If set, recompute embeddings even if present in DB (same model+rev).",
    )

    p.add_argument(
        "--layout_method",
        type=str,
        default="tsne",
        choices=["tsne", "umap"],
        help="2D layout method.",
    )
    p.add_argument(
        "--layout_population",
        type=str,
        default="db_class",
        choices=["run", "db_class"],
        help="Compute layout over: only current run items OR all items in DB for this class.",
    )
    p.add_argument("--tsne_perplexity", type=float, default=30.0)
    p.add_argument("--tsne_max_iter", type=int, default=1500)

    p.add_argument(
        "--out_jsonl",
        type=str,
        default=None,
        help="Override JSONL snapshot output path (default uses template with target_class).",
    )

    p.add_argument(
        "--run_mode",
        type=str,
        default="full",
        choices=["full", "no_db", "no_write", "scan_only"],
        help=(
            "Execution mode: "
            "full=compute+write Mongo+write JSONL; "
            "no_db=compute+write JSONL only; "
            "no_write=compute but write nothing; "
            "scan_only=only scan + parse metadata (no embedding/layout)."
        ),
    )

    p.add_argument(
        "--preview_n",
        type=int,
        default=10,
        help="In scan_only, print this many discovered items.",
    )

    return p.parse_args()


def main() -> int:
    args = parse_args()

    image_root = Path(args.image_root)
    target_class = args.target_class
    splits = [s.strip() for s in args.splits.split(",") if s.strip()]

    out_jsonl = Path(
        args.out_jsonl
        if args.out_jsonl is not None
        else JSONL_TEMPLATE_DEFAULT.format(target_class=target_class)
    )

    # 1) Discover
    items = discover_images(
        image_root, target_class, splits, max_images=args.max_images
    )
    if not items:
        raise SystemExit(
            f"No images found under {image_root} for class={target_class} splits={splits}"
        )

    # 2) Metadata lookup (optional)
    meta_lookup = load_metadata_lookup(Path(args.csv_path) if args.csv_path else None)

    if args.run_mode == "scan_only":
        print(
            f"[scan_only] discovered={len(items)} class={target_class} root={image_root}"
        )
        for it in items[: args.preview_n]:
            print(
                f"  {it.rel_path} | artist_fn={it.artist_from_filename} | title_fn={it.title_from_filename}"
            )
        return 0

    emb_spec = EmbeddingSpec()

    # 3) Build docs for run items
    docs: List[Dict[str, Any]] = [
        build_doc_base(it, image_root, meta_lookup) for it in items
    ]
    run_keys = [d["artwork_key"] for d in docs]

    # 4) Mongo setup if needed
    coll = None
    if args.run_mode in ("full",):
        coll = get_coll(args.mongo_uri, args.db_name, args.coll_name)
        ensure_indexes(coll)

    # If we want to skip embeddings based on DB, we need a Mongo connection.
    have = set()
    if args.run_mode == "full" and not args.recompute_embedding:
        have = fetch_existing_embedding_keys(coll, run_keys, emb_spec)  # type: ignore[arg-type]

    todo_keys = (
        [k for k in run_keys if k not in have] if args.run_mode == "full" else run_keys
    )
    todo_set = set(todo_keys)

    print(
        f"[bootstrap/images] discovered={len(items)} embed_skip={len(have)} embed_todo={len(todo_set)} run_mode={args.run_mode}"
    )

    # 5) Embeddings (tqdm)
    if todo_set:
        model = load_dinov2(args.device)
        tfm = make_transform(224)

        doc_by_key = {d["artwork_key"]: d for d in docs}
        batch_imgs: List[torch.Tensor] = []
        batch_keys: List[str] = []

        def flush():
            if not batch_imgs:
                return
            bt = torch.stack(batch_imgs, dim=0)
            z = (
                embed_batch(model, bt, args.device)
                .detach()
                .cpu()
                .numpy()
                .astype(np.float32)
            )
            for k, vec in zip(batch_keys, z):
                attach_embedding(doc_by_key[k], vec, emb_spec)
            batch_imgs.clear()
            batch_keys.clear()

        for it in tqdm(items, desc="Embedding (DINOv2)", unit="img"):
            k = make_artwork_key(it.filename)
            if k not in todo_set:
                continue
            img = Image.open(it.abs_path).convert("RGB")
            batch_imgs.append(tfm(img))
            batch_keys.append(k)
            if len(batch_imgs) >= args.batch_size:
                flush()
        flush()

    # 6) Write to Mongo (tqdm over chunks)
    if args.run_mode == "full":
        assert coll is not None
        chunk = 500
        for i in tqdm(range(0, len(docs), chunk), desc="Mongo upsert", unit="chunk"):
            bulk_upsert_docs(coll, docs[i : i + chunk], chunk_size=chunk)

    # 7) Layout (requires Mongo if using db_class population; for no_db/no_write we use run)
    layout_spec = LayoutSpec(
        method=args.layout_method,
        name=("tsne_2d" if args.layout_method == "tsne" else "umap_2d"),
        version="v1",
        random_state=0,
        tsne_perplexity=args.tsne_perplexity,
        tsne_max_iter=args.tsne_max_iter,
    )

    if args.run_mode == "full":
        pop_keys, X = load_projection_population(
            coll, target_class, emb_spec, args.layout_population, run_keys
        )  # type: ignore[arg-type]
    else:
        pop_keys = [
            d["artwork_key"]
            for d in docs
            if "embedding" in d and "vec" in d["embedding"]
        ]
        if pop_keys:
            X = np.stack(
                [
                    np.asarray(d["embedding"]["vec"], dtype=np.float32)
                    for d in docs
                    if d["artwork_key"] in set(pop_keys)
                ],
                axis=0,
            )
        else:
            X = np.zeros((0, emb_spec.dim), dtype=np.float32)

    if len(pop_keys) >= 10:
        print(
            f"[bootstrap/images] layout={layout_spec.method} population={args.layout_population if args.run_mode == 'full' else 'run'} N={len(pop_keys)}"
        )
        Y, params = compute_layout(X, layout_spec)
        xy_by_key = {k: Y[i] for i, k in enumerate(pop_keys)}

        for d in docs:
            k = d["artwork_key"]
            if k in xy_by_key:
                attach_layout(d, xy_by_key[k], layout_spec, params)

        if args.run_mode == "full":
            ops = []
            for d in docs:
                if "layouts" in d:
                    ops.append(
                        UpdateOne(
                            {"artwork_key": d["artwork_key"]},
                            {"$set": {"layouts": d["layouts"]}},
                        )
                    )
            if ops:
                coll.bulk_write(ops, ordered=False)  # type: ignore[union-attr]
    else:
        print(
            "[bootstrap/images] Not enough embeddings to compute a stable layout; skipping layout step."
        )

    # 8) JSONL export (unless no_write)
    if args.run_mode in ("full", "no_db"):
        export_jsonl(docs, out_jsonl)
        print(f"[bootstrap/images] wrote jsonl={out_jsonl}")
    else:
        print("[bootstrap/images] no_write mode: skipped JSONL export and DB writes")

    print("[bootstrap/images] done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
