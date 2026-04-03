from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query

router = APIRouter()

BENCHMARKS_FILE = Path(__file__).resolve().parents[2] / "benchmarks" / "NOI_Questions_Catalog_FULL_EN_DE.json"


@lru_cache(maxsize=1)
def _load_catalog() -> dict:
    if not BENCHMARKS_FILE.exists():
        raise HTTPException(status_code=404, detail="Benchmarks catalog file not found.")

    try:
        with BENCHMARKS_FILE.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=500, detail="Benchmarks catalog is malformed JSON.") from exc

    if not isinstance(payload, dict):
        raise HTTPException(status_code=500, detail="Benchmarks catalog has an invalid format.")

    items = payload.get("items")
    if not isinstance(items, list):
        raise HTTPException(status_code=500, detail="Benchmarks catalog missing items list.")

    return payload


@router.get("/questions")
def list_benchmark_questions(lang: Literal["en", "de"] = Query(default="en")):
    catalog = _load_catalog()
    items = catalog.get("items", [])

    question_key = "question_en" if lang == "en" else "question_de"
    normalized_items = []
    for item in items:
        if not isinstance(item, dict):
            continue
        normalized_items.append(
            {
                "id": str(item.get("id", "")),
                "question": str(item.get(question_key, "")),
            }
        )

    return {
        "catalog_name": str(catalog.get("catalog_name", "")),
        "total_questions": int(catalog.get("total_questions", len(normalized_items))),
        "language": lang,
        "items": normalized_items,
    }
