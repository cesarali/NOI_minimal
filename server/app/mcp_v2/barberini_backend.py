from __future__ import annotations

import html
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List
from urllib import error as urlerror
from urllib import request as urlrequest

from .museum_base_v2 import MuseumBackendBeta


def _load_beta_tool_schemas() -> List[Dict[str, Any]]:
    schemas_path = (
        Path(__file__).resolve().parents[2]
        / "configurations"
        / "tools_schemas"
        / "base_museum_v2_tool_schemas.json"
    )
    payload = json.loads(schemas_path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError(f"Expected list in tool schema file: {schemas_path}")
    return payload


class BarberiniBackend(MuseumBackendBeta):
    """
    MuseumBackendBeta implementation for Barberini public API analytics.

    Current scope:
      - Implements `noi_provenance_ownership_analytics` for
        `task='top_buyers_for_artist'`.
      - Other tool families intentionally return "not implemented yet".
    """

    _CANONICAL_TOOL_SCHEMAS: List[Dict[str, Any]] = _load_beta_tool_schemas()

    _TAG_RE = re.compile(r"<[^>]+>")
    _YEAR_RE = re.compile(r"(1[5-9]\d{2}|20\d{2})")
    _NON_BUYER_PATTERNS = [
        re.compile(r"\bprivate collection\b", flags=re.IGNORECASE),
        re.compile(r"\bcollection\b", flags=re.IGNORECASE),
        re.compile(r"\bmuseum\b", flags=re.IGNORECASE),
        re.compile(r"\bfoundation\b", flags=re.IGNORECASE),
        re.compile(r"\bestate\b", flags=re.IGNORECASE),
    ]
    _BUYER_NORMALIZERS = [
        (re.compile(r"durand[-\s]?ruel", flags=re.IGNORECASE), "Durand-Ruel"),
        (re.compile(r"wildenstein", flags=re.IGNORECASE), "Wildenstein & Co."),
    ]

    def __init__(self, *, api_base: str | None = None, timeout_seconds: int = 45):
        self.api_base = (
            (
                api_base
                or os.getenv("NOI_PUBLIC_API_BASE")
                or "https://api.barberini.navigating.art"
            )
            .strip()
            .rstrip("/")
        )
        self.timeout_seconds = max(1, int(timeout_seconds))
        self._agent_name_cache: Dict[str, Dict[str, str]] = {}
        self._cataloguing_cache: Dict[str, Dict[str, Any]] = {}

    # -----------------------------
    # Public API helpers
    # -----------------------------

    def _http_json(
        self, *, method: str, path: str, payload: Dict[str, Any] | None = None
    ) -> Dict[str, Any]:
        url = f"{self.api_base}{path}"
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        req = urlrequest.Request(
            url=url,
            data=body,
            method=method.upper(),
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        try:
            with urlrequest.urlopen(req, timeout=self.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8")
                parsed = json.loads(raw) if raw else {}
        except urlerror.HTTPError as exc:
            err_text = exc.read().decode("utf-8", errors="replace")[:300]
            raise ValueError(
                f"{method.upper()} {path} failed: HTTP {exc.code} {err_text}"
            ) from exc
        except urlerror.URLError as exc:
            raise ValueError(f"{method.upper()} {path} failed: {exc.reason}") from exc
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"{method.upper()} {path} returned non-JSON response"
            ) from exc

        if not isinstance(parsed, dict):
            raise ValueError(
                f"{method.upper()} {path} returned unexpected response shape"
            )
        return parsed

    def _resolve_agent(
        self, *, agent_id: str | None, agent_name: str | None
    ) -> Dict[str, str]:
        if agent_id:
            return {"id": str(agent_id), "name": str(agent_name or "")}

        q = (agent_name or "").strip()
        if not q:
            raise ValueError("top_buyers_for_artist requires artist_id or artist_name")

        cached = self._agent_name_cache.get(q.lower())
        if cached:
            return cached

        payload: Dict[str, Any] = {
            "pagination": {"page": 1, "page_size": 25},
            "return_data": True,
            "return_pagination": True,
            "filters": {"primary_name": q},
        }
        data = self._http_json(method="POST", path="/pub/agents/query", payload=payload)
        rows = data.get("data") or []
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"Could not resolve artist_name '{q}'")

        first = rows[0] if isinstance(rows[0], dict) else {}
        resolved = {
            "id": str(first.get("id") or ""),
            "name": str(first.get("name") or q),
        }
        if not resolved["id"]:
            raise ValueError(f"Could not resolve id for artist_name '{q}'")

        self._agent_name_cache[q.lower()] = resolved
        return resolved

    def _query_artworks_for_artist(
        self,
        *,
        artist_id: str,
        page_size: int,
        max_pages: int,
        max_artworks: int,
    ) -> List[Dict[str, Any]]:
        page = 1
        out: List[Dict[str, Any]] = []
        effective_page_size = max(1, min(int(page_size), 200))
        effective_max_pages = max(1, int(max_pages))
        effective_max_artworks = max(1, int(max_artworks))

        while page <= effective_max_pages and len(out) < effective_max_artworks:
            payload: Dict[str, Any] = {
                "pagination": {"page": page, "page_size": effective_page_size},
                "return_data": True,
                "return_pagination": True,
                "filters": {"artist": {"id": str(artist_id)}},
            }
            result = self._http_json(
                method="POST", path="/pub/artworks/query", payload=payload
            )
            rows = result.get("data") or []
            if not isinstance(rows, list):
                break

            for row in rows:
                if isinstance(row, dict):
                    out.append(row)
                    if len(out) >= effective_max_artworks:
                        break

            pagination = (
                result.get("pagination")
                if isinstance(result.get("pagination"), dict)
                else {}
            )
            has_next = bool(pagination.get("has_next_page"))
            if not has_next:
                break
            page += 1

        return out

    def _get_cataloguing(self, artwork_id: str) -> Dict[str, Any]:
        aid = str(artwork_id)
        cached = self._cataloguing_cache.get(aid)
        if cached is not None:
            return cached
        cat = self._http_json(method="GET", path=f"/pub/artworks/{aid}/cataloguing")
        self._cataloguing_cache[aid] = cat
        return cat

    @classmethod
    def _clean_text(cls, text: str) -> str:
        unescaped = html.unescape(text or "")
        no_tags = cls._TAG_RE.sub("", unescaped)
        return " ".join(no_tags.split()).strip()

    @classmethod
    def _extract_years(cls, cleaned_text: str) -> List[int]:
        return [int(y) for y in cls._YEAR_RE.findall(cleaned_text)]

    @staticmethod
    def _extract_buyer_label(cleaned_text: str) -> str | None:
        t = (cleaned_text or "").strip()
        if not t:
            return None
        if t.lower().startswith("sale"):
            return None
        head = t.split("(", 1)[0].strip()
        head = head.split(" purchased", 1)[0].strip()
        head = head.split(" consigned", 1)[0].strip()
        head = head.split(" at above sale", 1)[0].strip()
        head = head.rstrip(", ").strip()
        return head if head else None

    @classmethod
    def _normalize_buyer(cls, label: str) -> str:
        out = label.strip()
        for rx, replacement in cls._BUYER_NORMALIZERS:
            if rx.search(out):
                return replacement
        return out

    @classmethod
    def _is_non_buyer(cls, label: str) -> bool:
        lowered = label.lower().strip()
        return any(rx.search(lowered) for rx in cls._NON_BUYER_PATTERNS)

    @staticmethod
    def _clip_text(text: str, size: int = 260) -> str:
        t = (text or "").strip()
        if len(t) <= size:
            return t
        return t[: max(0, size - 3)] + "..."

    @staticmethod
    def _merge_span(
        target: Dict[str, int | None], source: Dict[str, int | None]
    ) -> None:
        src_min = source.get("min_year")
        src_max = source.get("max_year")
        if src_min is not None:
            target["min_year"] = (
                src_min
                if target["min_year"] is None
                else min(target["min_year"], src_min)
            )
        if src_max is not None:
            target["max_year"] = (
                src_max
                if target["max_year"] is None
                else max(target["max_year"], src_max)
            )

    @staticmethod
    def _not_implemented(tool_name: str, task: str) -> Dict[str, Any]:
        return {
            "isError": True,
            "content": [
                {
                    "type": "text",
                    "text": f"{tool_name} is not implemented in BarberiniBackend yet (task={task!r}).",
                }
            ],
        }

    # -----------------------------
    # Tool implementations
    # -----------------------------
    def noi_provenance_ownership_analytics(
        self,
        *,
        task: str,
        artist_id: str | None = None,
        artist_name: str | None = None,
        page_size: int = 100,
        max_pages: int = 10,
        max_artworks: int = 500,
        include_evidence: bool = True,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        if task != "top_buyers_for_artist":
            return self._not_implemented("noi_provenance_ownership_analytics", task)

        try:
            artist = self._resolve_agent(agent_id=artist_id, agent_name=artist_name)
            artworks = self._query_artworks_for_artist(
                artist_id=artist["id"],
                page_size=page_size,
                max_pages=max_pages,
                max_artworks=max_artworks,
            )
            if not artworks:
                return self._mcp_text(
                    f"No artworks found for artist id={artist['id']}.",
                    data={
                        "task": task,
                        "artist": artist,
                        "top_buyers": [],
                        "totals": {
                            "artworks_considered": 0,
                            "artworks_with_provenance": 0,
                            "provenance_entries_scanned": 0,
                        },
                    },
                )

            raw_counts: Counter[str] = Counter()
            raw_spans: Dict[str, Dict[str, int | None]] = defaultdict(
                lambda: {"min_year": None, "max_year": None}
            )
            raw_evidence: Dict[str, List[Dict[str, str]]] = defaultdict(list)

            artworks_with_provenance = 0
            scanned_entries = 0

            for aw in artworks:
                aid = str(aw.get("id") or "").strip()
                if not aid:
                    continue
                cat = self._get_cataloguing(aid)
                provenance = cat.get("provenance") or []
                if not isinstance(provenance, list):
                    continue
                if provenance:
                    artworks_with_provenance += 1

                for ev in provenance:
                    if not isinstance(ev, dict):
                        continue
                    scanned_entries += 1
                    cleaned_text = self._clean_text(str(ev.get("text") or ""))
                    buyer = self._extract_buyer_label(cleaned_text)
                    if not buyer:
                        continue

                    years = self._extract_years(cleaned_text)
                    raw_counts[buyer] += 1
                    if years:
                        span = raw_spans[buyer]
                        min_year, max_year = min(years), max(years)
                        span["min_year"] = (
                            min_year
                            if span["min_year"] is None
                            else min(span["min_year"], min_year)
                        )
                        span["max_year"] = (
                            max_year
                            if span["max_year"] is None
                            else max(span["max_year"], max_year)
                        )

                    if len(raw_evidence[buyer]) < 8:
                        raw_evidence[buyer].append(
                            {
                                "endpoint": f"/pub/artworks/{aid}/cataloguing",
                                "record_id": aid,
                                "snippet": self._clip_text(cleaned_text),
                            }
                        )

            norm_counts: Counter[str] = Counter()
            norm_spans: Dict[str, Dict[str, int | None]] = defaultdict(
                lambda: {"min_year": None, "max_year": None}
            )
            norm_evidence: Dict[str, List[Dict[str, str]]] = defaultdict(list)

            for raw_buyer, count in raw_counts.items():
                normalized = self._normalize_buyer(raw_buyer)
                if self._is_non_buyer(normalized):
                    continue
                norm_counts[normalized] += count
                self._merge_span(norm_spans[normalized], raw_spans[raw_buyer])

                for item in raw_evidence.get(raw_buyer, []):
                    if len(norm_evidence[normalized]) >= 10:
                        break
                    norm_evidence[normalized].append(item)

            top_k = max(1, min(int(kwargs.get("top_k", 15)), 100))
            top_buyers: List[Dict[str, Any]] = []
            for buyer, mentions in norm_counts.most_common(top_k):
                span = norm_spans[buyer]
                top_buyers.append(
                    {
                        "buyer": buyer,
                        "mention_count": mentions,
                        "min_year": span.get("min_year"),
                        "max_year": span.get("max_year"),
                    }
                )

            if not top_buyers:
                return self._mcp_text(
                    (
                        f"No buyer-like provenance labels found for artist '{artist.get('name') or artist['id']}' "
                        "after normalization/filtering."
                    ),
                    data={
                        "task": task,
                        "artist": artist,
                        "top_buyers": [],
                        "totals": {
                            "artworks_considered": len(artworks),
                            "artworks_with_provenance": artworks_with_provenance,
                            "provenance_entries_scanned": scanned_entries,
                        },
                    },
                )

            summary_lines = [
                (
                    f"Top buyers for {artist.get('name') or artist['id']} "
                    f"(artworks={len(artworks)}, provenance_entries={scanned_entries})."
                )
            ]
            for idx, row in enumerate(top_buyers, start=1):
                summary_lines.append(
                    f"{idx}. {row['buyer']} | mentions={row['mention_count']} | years={row['min_year']}–{row['max_year']}"
                )

            output: Dict[str, Any] = {
                "content": [{"type": "text", "text": "\n".join(summary_lines)}],
                "data": {
                    "task": task,
                    "artist": artist,
                    "top_buyers": top_buyers,
                    "totals": {
                        "artworks_considered": len(artworks),
                        "artworks_with_provenance": artworks_with_provenance,
                        "provenance_entries_scanned": scanned_entries,
                        "raw_distinct_owner_labels": len(raw_counts),
                        "normalized_distinct_buyers": len(norm_counts),
                    },
                },
                "debug": {
                    "api_base": self.api_base,
                    "max_pages": int(max_pages),
                    "page_size": int(page_size),
                    "max_artworks": int(max_artworks),
                },
            }

            if include_evidence:
                evidence: List[Dict[str, str]] = []
                for row in top_buyers:
                    buyer = row["buyer"]
                    for item in norm_evidence.get(buyer, [])[:3]:
                        evidence.append(
                            {
                                "buyer": buyer,
                                "endpoint": item["endpoint"],
                                "record_id": item["record_id"],
                                "snippet": item["snippet"],
                            }
                        )
                output["evidence"] = evidence

            return output
        except Exception as exc:
            return self._mcp_error(f"noi_provenance_ownership_analytics failed: {exc}")

    def noi_agent_relations(self, *, task: str, **kwargs: Any) -> Dict[str, Any]:
        return self._not_implemented("noi_agent_relations", task)

    def noi_artwork_production_and_location(
        self, *, task: str, **kwargs: Any
    ) -> Dict[str, Any]:
        return self._not_implemented("noi_artwork_production_and_location", task)

    def noi_exhibition_analytics(self, *, task: str, **kwargs: Any) -> Dict[str, Any]:
        return self._not_implemented("noi_exhibition_analytics", task)

    def noi_auction_analytics(self, *, task: str, **kwargs: Any) -> Dict[str, Any]:
        return self._not_implemented("noi_auction_analytics", task)

    def noi_archival_and_publication_search(
        self, *, task: str, **kwargs: Any
    ) -> Dict[str, Any]:
        return self._not_implemented("noi_archival_and_publication_search", task)

    def noi_portrait_and_social_roles(
        self, *, task: str, **kwargs: Any
    ) -> Dict[str, Any]:
        return self._not_implemented("noi_portrait_and_social_roles", task)

    def noi_geo_mobility_and_places(
        self, *, task: str, **kwargs: Any
    ) -> Dict[str, Any]:
        return self._not_implemented("noi_geo_mobility_and_places", task)

    def noi_cross_source_discrepancy_detection(
        self, *, task: str, **kwargs: Any
    ) -> Dict[str, Any]:
        return self._not_implemented("noi_cross_source_discrepancy_detection", task)

    def noi_historical_event_alignment(
        self, *, task: str, **kwargs: Any
    ) -> Dict[str, Any]:
        return self._not_implemented("noi_historical_event_alignment", task)
