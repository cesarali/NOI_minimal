from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple
from urllib.parse import unquote

from ..core.db import (
    get_artbench_points,
    get_artwork_edges,
    get_artwork_entities,
    get_entities,
)
from ..core.images import _resolve_image_path
from .museum_base import MuseumBackend, Source


def _paginate(limit: int, page: int) -> Tuple[int, int]:
    lim = max(1, min(int(limit), 100))
    pg = max(1, int(page))
    return (pg - 1) * lim, lim


def _rx(q: str) -> Dict[str, Any]:
    return {"$regex": re.escape(q), "$options": "i"}


def _score_text_match(haystack: str, needle: str) -> float:
    h = (haystack or "").lower()
    n = (needle or "").lower().strip()
    if not h or not n:
        return 0.0
    if h == n:
        return 1000.0
    if h.startswith(n):
        return 250.0
    if n in h:
        return 100.0 + 50.0 * (len(n) / max(1, len(h)))
    return 1.0


def _infer_title_from_filename(filename: Optional[str]) -> str:
    if not filename:
        return ""
    stem = Path(filename).stem
    parts = stem.split("_", 1)
    if len(parts) == 2:
        stem = parts[1]
    return stem.replace("-", " ").strip()


def _image_url(artwork_key: str) -> str:
    return f"/api/v2/images/{artwork_key}"


def _mcp_text(text: str) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


def _format_list(results: List[Dict[str, Any]], page_info: Dict[str, Any]) -> str:
    lines: List[str] = []
    for i, row in enumerate(results, start=1):
        lines.append(f"{i}. Title: {row.get('Title', '')}")
        if "Artwork ID" in row:
            lines.append(f"   Artwork ID: {row.get('Artwork ID', '')}")
        if "Artist ID" in row:
            lines.append(f"   Artist ID: {row.get('Artist ID', '')}")
        if "Thumbnail alt text" in row and row.get("Thumbnail alt text"):
            lines.append(f"   Thumbnail alt text: {row.get('Thumbnail alt text', '')}")
        if "Score" in row:
            lines.append(f"   Score: {row.get('Score', '')}")
        if row.get("Image URL"):
            lines.append(f"   Image URL: {row.get('Image URL')}")
    lines.append(
        f"Pagination Info: Total={page_info.get('Total')} | "
        f"Total Pages={page_info.get('Total Pages')} | "
        f"Current Page={page_info.get('Current Page')}"
    )
    return "\n".join(lines)


def _read_image_base64(
    rel_path: str,
    image_root: Optional[str],
    max_bytes: int = 6_000_000,
) -> Optional[tuple[str, str]]:
    img_path = _resolve_image_path(rel_path, image_root)
    if img_path is None or not img_path.exists():
        return None

    data = img_path.read_bytes()
    if len(data) > max_bytes:
        return None

    ext = img_path.suffix.lower()
    mime = (
        "image/jpeg"
        if ext in [".jpg", ".jpeg"]
        else ("image/png" if ext == ".png" else "application/octet-stream")
    )
    return (base64.b64encode(data).decode("ascii"), mime)


class NOIMuseum(MuseumBackend):
    """NOI implementation of canonical museum tools."""

    def search_by_title(
        self,
        *,
        title: str,
        limit: int = 10,
        page: int = 1,
        source: Source = "join",
    ) -> Dict[str, Any]:
        try:
            skip, lim = _paginate(limit, page)

            if source == "artbench":
                artbench = get_artbench_points()
                q = {"filename": _rx(title)}
                total = artbench.count_documents(q)
                cur = (
                    artbench.find(
                        q,
                        projection={
                            "_id": 0,
                            "artwork_key": 1,
                            "filename": 1,
                            "meta.alt_text": 1,
                        },
                    )
                    .skip(skip)
                    .limit(lim * 5)
                )

                rows: List[Dict[str, Any]] = []
                for doc in cur:
                    artwork_key = doc.get("artwork_key")
                    if not artwork_key:
                        continue
                    filename = doc.get("filename") or ""
                    title_guess = _infer_title_from_filename(filename) or filename or artwork_key
                    alt_text = (doc.get("meta") or {}).get("alt_text") or ""
                    score = _score_text_match(title_guess, title)
                    rows.append(
                        {
                            "Title": title_guess,
                            "Artwork ID": artwork_key,
                            "Thumbnail alt text": alt_text,
                            "Score": float(score),
                            "Image URL": _image_url(artwork_key),
                        }
                    )
                rows.sort(key=lambda row: row["Score"], reverse=True)
                rows = rows[:lim]

                total_pages = max(1, (total + lim - 1) // lim)
                return _mcp_text(
                    _format_list(
                        rows,
                        {
                            "Total": total,
                            "Total Pages": total_pages,
                            "Current Page": page,
                        },
                    )
                )

            artwork_entities = get_artwork_entities()
            q = {
                "$or": [{"profile.label": _rx(title)}, {"profile.description": _rx(title)}]
            }
            total = artwork_entities.count_documents(q)
            cur = (
                artwork_entities.find(
                    q,
                    projection={
                        "_id": 1,
                        "profile.label": 1,
                        "profile.description": 1,
                        "artwork_key": 1,
                    },
                )
                .skip(skip)
                .limit(lim * 5)
            )

            rows: List[Dict[str, Any]] = []
            for doc in cur:
                qid = str(doc.get("_id"))
                label = ((doc.get("profile") or {}).get("label")) or ""
                desc = ((doc.get("profile") or {}).get("description")) or ""
                score = max(_score_text_match(label, title), _score_text_match(desc, title))
                artwork_key = doc.get("artwork_key") or ""
                rows.append(
                    {
                        "Title": label,
                        "Artwork ID": qid,
                        "Thumbnail alt text": "",
                        "Score": float(score),
                        "Image URL": _image_url(artwork_key)
                        if (source == "join" and artwork_key)
                        else "",
                    }
                )
            rows.sort(key=lambda row: row["Score"], reverse=True)
            rows = rows[:lim]

            total_pages = max(1, (total + lim - 1) // lim)
            return _mcp_text(
                _format_list(
                    rows,
                    {
                        "Total": total,
                        "Total Pages": total_pages,
                        "Current Page": page,
                    },
                )
            )
        except Exception as exc:
            return self._mcp_error(f"Error in search-by-title: {exc}")

    def get_artwork_by_id(
        self,
        *,
        id: str,
        includeImage: bool = True,
        source: Source = "join",
    ) -> Dict[str, Any]:
        try:
            if source == "artbench":
                artbench = get_artbench_points()
                artwork_key = unquote(id)
                doc = artbench.find_one(
                    {"artwork_key": artwork_key},
                    projection={"_id": 0, "embedding.vec": 0},
                )
                if not doc:
                    return self._mcp_error("Artwork not found in artbench_points.")

                filename = doc.get("filename")
                title = _infer_title_from_filename(filename) or filename or artwork_key
                meta = doc.get("meta") or {}

                text_lines = [
                    f"Title: {title}",
                    f"Artwork ID: {artwork_key}",
                    f"Artist: {doc.get('artist_string') or ''}",
                    f"Class Name: {doc.get('class_name') or ''}",
                    f"Dataset: {doc.get('dataset') or ''}",
                    f"Split: {doc.get('split_folder') or ''}",
                    f"Thumbnail alt text: {meta.get('alt_text') or ''}",
                    f"Image URL: {_image_url(artwork_key)}",
                ]

                out: Dict[str, Any] = {
                    "content": [{"type": "text", "text": "\n".join(text_lines)}]
                }
                if includeImage and doc.get("rel_path"):
                    b64 = _read_image_base64(doc["rel_path"], doc.get("image_root"))
                    if b64:
                        data, mime = b64
                        out["content"].append(
                            {"type": "image", "data": data, "mimeType": mime}
                        )
                return out

            artwork_entities = get_artwork_entities()
            qid = unquote(id)
            wd = artwork_entities.find_one({"_id": qid}, projection={"_id": 0})
            if not wd:
                return self._mcp_error("Wikidata artwork not found in artwork_entities.")

            profile = wd.get("profile") or {}
            artwork_key = wd.get("artwork_key") or ""

            text_lines = [
                f"Artwork ID: {qid}",
                f"Title: {profile.get('label') or ''}",
                f"Description: {profile.get('description') or ''}",
                f"Inception: {profile.get('inception') or []}",
                f"Creator Labels: {profile.get('creator_labels') or []}",
                f"Material Labels: {profile.get('material_labels') or []}",
                f"Collection Labels: {profile.get('collection_labels') or []}",
                f"Location Labels: {profile.get('location_labels') or []}",
                f"Country Labels: {profile.get('country_labels') or []}",
            ]
            if source == "join" and artwork_key:
                text_lines.append(f"Image URL: {_image_url(artwork_key)}")

            return _mcp_text("\n".join(text_lines))
        except Exception as exc:
            return self._mcp_error(f"Error in get-artwork-by-id: {exc}")

    def full_text_search(
        self,
        *,
        query: str,
        limit: int = 10,
        page: int = 1,
        source: Source = "join",
    ) -> Dict[str, Any]:
        try:
            skip, lim = _paginate(limit, page)

            if source == "artbench":
                artbench = get_artbench_points()
                qrx = _rx(query)
                q = {
                    "$or": [
                        {"filename": qrx},
                        {"class_name": qrx},
                        {"artist_string": qrx},
                        {"meta.artist": qrx},
                    ]
                }
                total = artbench.count_documents(q)
                cur = (
                    artbench.find(
                        q,
                        projection={
                            "_id": 0,
                            "artwork_key": 1,
                            "filename": 1,
                            "meta.alt_text": 1,
                            "artist_string": 1,
                        },
                    )
                    .skip(skip)
                    .limit(lim * 5)
                )

                rows: List[Dict[str, Any]] = []
                for doc in cur:
                    artwork_key = doc.get("artwork_key")
                    if not artwork_key:
                        continue
                    filename = doc.get("filename") or ""
                    artist = doc.get("artist_string") or ""
                    title = _infer_title_from_filename(filename) or filename or artwork_key
                    alt_text = (doc.get("meta") or {}).get("alt_text") or ""
                    score = max(
                        _score_text_match(title, query),
                        _score_text_match(artist, query),
                        _score_text_match(filename, query),
                    )
                    rows.append(
                        {
                            "Title": title,
                            "Artwork ID": artwork_key,
                            "Thumbnail alt text": alt_text,
                            "Score": float(score),
                            "Image URL": _image_url(artwork_key),
                        }
                    )
                rows.sort(key=lambda row: row["Score"], reverse=True)
                rows = rows[:lim]

                total_pages = max(1, (total + lim - 1) // lim)
                return _mcp_text(
                    _format_list(
                        rows,
                        {
                            "Total": total,
                            "Total Pages": total_pages,
                            "Current Page": page,
                        },
                    )
                )

            artwork_entities = get_artwork_entities()
            q = {
                "$or": [{"profile.label": _rx(query)}, {"profile.description": _rx(query)}]
            }
            total = artwork_entities.count_documents(q)
            cur = (
                artwork_entities.find(
                    q,
                    projection={
                        "_id": 1,
                        "profile.label": 1,
                        "profile.description": 1,
                        "artwork_key": 1,
                    },
                )
                .skip(skip)
                .limit(lim * 5)
            )

            rows: List[Dict[str, Any]] = []
            for doc in cur:
                qid = str(doc.get("_id"))
                label = ((doc.get("profile") or {}).get("label")) or ""
                desc = ((doc.get("profile") or {}).get("description")) or ""
                score = max(_score_text_match(label, query), _score_text_match(desc, query))
                artwork_key = doc.get("artwork_key") or ""
                rows.append(
                    {
                        "Title": label,
                        "Artwork ID": qid,
                        "Thumbnail alt text": "",
                        "Score": float(score),
                        "Image URL": _image_url(artwork_key)
                        if (source == "join" and artwork_key)
                        else "",
                    }
                )
            rows.sort(key=lambda row: row["Score"], reverse=True)
            rows = rows[:lim]

            total_pages = max(1, (total + lim - 1) // lim)
            return _mcp_text(
                _format_list(
                    rows,
                    {
                        "Total": total,
                        "Total Pages": total_pages,
                        "Current Page": page,
                    },
                )
            )
        except Exception as exc:
            return self._mcp_error(f"Error in full-text-search: {exc}")

    def search_for_artist(
        self,
        *,
        name: str,
        limit: int = 10,
        page: int = 1,
        source: Source = "wikidata",
    ) -> Dict[str, Any]:
        try:
            skip, lim = _paginate(limit, page)

            if source == "artbench":
                artbench = get_artbench_points()
                cur = artbench.aggregate(
                    [
                        {"$match": {"artist_string": _rx(name)}},
                        {"$group": {"_id": "$artist_string", "count": {"$sum": 1}}},
                        {"$sort": {"count": -1}},
                        {"$skip": skip},
                        {"$limit": lim},
                    ]
                )
                rows = [
                    {
                        "Title": doc["_id"],
                        "Artist ID": doc["_id"],
                        "Score": float(doc["count"]),
                    }
                    for doc in cur
                ]
                total = len(rows)
                total_pages = max(1, (total + lim - 1) // lim)
                return _mcp_text(
                    _format_list(
                        rows,
                        {
                            "Total": total,
                            "Total Pages": total_pages,
                            "Current Page": page,
                        },
                    )
                )

            entities = get_entities()
            q = {"type": "artist", "label": _rx(name)}
            total = entities.count_documents(q)
            cur = entities.find(q, projection={"_id": 1, "label": 1}).skip(skip).limit(lim * 5)

            rows: List[Dict[str, Any]] = []
            for doc in cur:
                label = doc.get("label") or ""
                rows.append(
                    {
                        "Title": label,
                        "Artist ID": str(doc.get("_id")),
                        "Score": float(_score_text_match(label, name)),
                    }
                )
            rows.sort(key=lambda row: row["Score"], reverse=True)
            rows = rows[:lim]

            total_pages = max(1, (total + lim - 1) // lim)
            return _mcp_text(
                _format_list(
                    rows,
                    {
                        "Total": total,
                        "Total Pages": total_pages,
                        "Current Page": page,
                    },
                )
            )
        except Exception as exc:
            return self._mcp_error(f"Error in search-for-artist: {exc}")

    def get_artwork_by_artist(
        self,
        *,
        id: str,
        limit: int = 10,
        page: int = 1,
        source: Source = "join",
    ) -> Dict[str, Any]:
        try:
            skip, lim = _paginate(limit, page)

            if source == "artbench":
                artbench = get_artbench_points()
                q = {"artist_string": id}
                total = artbench.count_documents(q)
                cur = (
                    artbench.find(
                        q,
                        projection={
                            "_id": 0,
                            "artwork_key": 1,
                            "filename": 1,
                            "meta.alt_text": 1,
                        },
                    )
                    .skip(skip)
                    .limit(lim)
                )

                rows: List[Dict[str, Any]] = []
                for doc in cur:
                    artwork_key = doc.get("artwork_key")
                    if not artwork_key:
                        continue
                    filename = doc.get("filename") or ""
                    title = _infer_title_from_filename(filename) or filename or artwork_key
                    alt_text = (doc.get("meta") or {}).get("alt_text") or ""
                    rows.append(
                        {
                            "Title": title,
                            "Artwork ID": artwork_key,
                            "Thumbnail alt text": alt_text,
                            "Score": 1.0,
                            "Image URL": _image_url(artwork_key),
                        }
                    )

                total_pages = max(1, (total + lim - 1) // lim)
                return _mcp_text(
                    _format_list(
                        rows,
                        {
                            "Total": total,
                            "Total Pages": total_pages,
                            "Current Page": page,
                        },
                    )
                )

            artwork_edges = get_artwork_edges()
            artwork_entities = get_artwork_entities()

            artist_qid = unquote(id)
            edge_cur = artwork_edges.find(
                {"relation": "creator", "dst_id": artist_qid},
                projection={"_id": 0, "src_id": 1},
            )
            src_ids = [edge["src_id"] for edge in edge_cur if edge.get("src_id")]

            total = len(src_ids)
            page_src = src_ids[skip : skip + lim]
            docs = list(
                artwork_entities.find(
                    {"_id": {"$in": page_src}},
                    projection={"_id": 1, "profile.label": 1, "artwork_key": 1},
                )
            )
            by_id = {str(doc["_id"]): doc for doc in docs}

            rows: List[Dict[str, Any]] = []
            for qid in page_src:
                doc = by_id.get(qid, {})
                label = ((doc.get("profile") or {}).get("label")) or ""
                artwork_key = doc.get("artwork_key") or ""
                rows.append(
                    {
                        "Title": label,
                        "Artwork ID": qid,
                        "Thumbnail alt text": "",
                        "Score": 1.0,
                        "Image URL": _image_url(artwork_key)
                        if (source == "join" and artwork_key)
                        else "",
                    }
                )

            total_pages = max(1, (total + lim - 1) // lim)
            return _mcp_text(
                _format_list(
                    rows,
                    {
                        "Total": total,
                        "Total Pages": total_pages,
                        "Current Page": page,
                    },
                )
            )
        except Exception as exc:
            return self._mcp_error(f"Error in get-artwork-by-artist: {exc}")

    def search_by_medium(
        self,
        *,
        medium: str,
        limit: int = 10,
        page: int = 1,
        source: Literal["wikidata", "join"] = "join",
    ) -> Dict[str, Any]:
        try:
            skip, lim = _paginate(limit, page)
            artwork_entities = get_artwork_entities()

            q = {"profile.material_labels": _rx(medium)}
            total = artwork_entities.count_documents(q)
            cur = (
                artwork_entities.find(
                    q,
                    projection={
                        "_id": 1,
                        "profile.label": 1,
                        "profile.material_labels": 1,
                        "artwork_key": 1,
                    },
                )
                .skip(skip)
                .limit(lim * 5)
            )

            rows: List[Dict[str, Any]] = []
            for doc in cur:
                qid = str(doc.get("_id"))
                label = ((doc.get("profile") or {}).get("label")) or ""
                materials = (doc.get("profile") or {}).get("material_labels") or []
                score = _score_text_match(" ".join(materials), medium)
                artwork_key = doc.get("artwork_key") or ""
                rows.append(
                    {
                        "Title": label,
                        "Artwork ID": qid,
                        "Thumbnail alt text": "",
                        "Score": float(score),
                        "Image URL": _image_url(artwork_key)
                        if (source == "join" and artwork_key)
                        else "",
                    }
                )

            rows.sort(key=lambda row: row["Score"], reverse=True)
            rows = rows[:lim]

            total_pages = max(1, (total + lim - 1) // lim)
            return _mcp_text(
                _format_list(
                    rows,
                    {
                        "Total": total,
                        "Total Pages": total_pages,
                        "Current Page": page,
                    },
                )
            )
        except Exception as exc:
            return self._mcp_error(f"Error in search-by-medium: {exc}")
