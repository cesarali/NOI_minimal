"""Tests for Wikidata-only Art API endpoints."""

from __future__ import annotations

import os
import re

import pytest
from pymongo import MongoClient


BASE = "zz_test_artchat_controls_20260202"
ARTIST_QUERY = f"{BASE}_artist"
ARTWORK_QUERY = f"{BASE}_artwork"
MEDIUM_QUERY = f"{BASE}_medium"


@pytest.fixture(scope="module")
def wikidata_test_data():
    client = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27018"))
    db = client[os.getenv("MONGO_DB", "noi")]
    entities = db["entities"]
    artwork_entities = db["artwork_entities"]
    artwork_edges = db["artwork_edges"]

    artist_alpha_id = f"QTEST_{BASE}_ARTIST_ALPHA"
    artist_beta_id = f"QTEST_{BASE}_ARTIST_BETA"
    artwork_one_id = f"QTEST_{BASE}_ARTWORK_ONE"
    artwork_two_id = f"QTEST_{BASE}_ARTWORK_TWO"

    edge_one_id = f"{artwork_one_id}|creator|{artist_alpha_id}"
    edge_two_id = f"{artwork_two_id}|creator|{artist_alpha_id}"

    entities.delete_many({"_id": {"$in": [artist_alpha_id, artist_beta_id]}})
    artwork_entities.delete_many({"_id": {"$in": [artwork_one_id, artwork_two_id]}})
    artwork_edges.delete_many({"_id": {"$in": [edge_one_id, edge_two_id]}})

    entities.insert_many(
        [
            {"_id": artist_alpha_id, "type": "artist", "label": f"{ARTIST_QUERY} alpha"},
            {"_id": artist_beta_id, "type": "artist", "label": f"{ARTIST_QUERY} beta"},
        ]
    )

    artwork_entities.insert_many(
        [
            {
                "_id": artwork_one_id,
                "type": "artwork",
                "artwork_key": "testkey-one",
                "profile": {
                    "label": f"{ARTWORK_QUERY} one",
                    "description": f"{ARTWORK_QUERY} description one",
                    "material_labels": [MEDIUM_QUERY, "oil"],
                },
            },
            {
                "_id": artwork_two_id,
                "type": "artwork",
                "artwork_key": "testkey-two",
                "profile": {
                    "label": f"{ARTWORK_QUERY} two",
                    "description": f"{ARTWORK_QUERY} description two",
                    "material_labels": ["ink"],
                },
            },
        ]
    )

    artwork_edges.insert_many(
        [
            {
                "_id": edge_one_id,
                "src_id": artwork_one_id,
                "relation": "creator",
                "dst_id": artist_alpha_id,
            },
            {
                "_id": edge_two_id,
                "src_id": artwork_two_id,
                "relation": "creator",
                "dst_id": artist_alpha_id,
            },
        ]
    )

    try:
        yield {
            "artist_query": ARTIST_QUERY,
            "artwork_query": ARTWORK_QUERY,
            "medium_query": MEDIUM_QUERY,
            "artist_alpha_id": artist_alpha_id,
            "artwork_one_id": artwork_one_id,
        }
    finally:
        entities.delete_many({"_id": {"$in": [artist_alpha_id, artist_beta_id]}})
        artwork_entities.delete_many({"_id": {"$in": [artwork_one_id, artwork_two_id]}})
        artwork_edges.delete_many({"_id": {"$in": [edge_one_id, edge_two_id]}})


def test_get_artwork_by_id_alias(client, wikidata_test_data):
    qid = wikidata_test_data["artwork_one_id"]

    r = client.get("/api/art/wikidata/get-artwork-by-id", params={"id": qid})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data.get("Artwork QID") == qid

    r_alias = client.get(
        "/api/art/wikidata/get-artwork-by-id", params={"artwork_qid": qid}
    )
    assert r_alias.status_code == 200, r_alias.text
    data_alias = r_alias.json()
    assert data_alias.get("Artwork QID") == qid

    r_missing = client.get("/api/art/wikidata/get-artwork-by-id")
    assert r_missing.status_code == 422
    assert "artwork_qid" in r_missing.text or "id" in r_missing.text


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/api/art/wikidata/search-for-artist", {"name": "zz_no_match_12345"}),
        ("/api/art/wikidata/full-text-search", {"query": "zz_no_match_12345"}),
        ("/api/art/wikidata/search-by-medium", {"medium": "zz_no_match_12345"}),
    ],
)
def test_search_endpoints_empty_shape(client, path, params):
    r = client.get(path, params=params)
    assert r.status_code == 200, r.text
    data = r.json()
    assert "Results" in data and isinstance(data["Results"], list)
    assert "Pagination Info" in data
    assert isinstance(data["Pagination Info"].get("Total"), int)
    assert isinstance(data["Pagination Info"].get("Total Pages"), int)
    assert isinstance(data["Pagination Info"].get("Current Page"), int)


def test_search_for_artist_total_matches_count(client, wikidata_test_data):
    query = wikidata_test_data["artist_query"]
    client_db = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27018"))
    entities = client_db[os.getenv("MONGO_DB", "noi")]["entities"]
    count = entities.count_documents(
        {"type": "artist", "label": {"$regex": re.escape(query), "$options": "i"}}
    )

    r = client.get(
        "/api/art/wikidata/search-for-artist", params={"name": query, "limit": 5, "page": 1}
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["Pagination Info"]["Total"] == count


def test_full_text_search_total_matches_count(client, wikidata_test_data):
    query = wikidata_test_data["artwork_query"]
    client_db = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27018"))
    artwork_entities = client_db[os.getenv("MONGO_DB", "noi")]["artwork_entities"]
    rx = {"$regex": re.escape(query), "$options": "i"}
    count = artwork_entities.count_documents(
        {"$or": [{"profile.label": rx}, {"profile.description": rx}]}
    )

    r = client.get(
        "/api/art/wikidata/full-text-search", params={"query": query, "limit": 5, "page": 1}
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["Pagination Info"]["Total"] == count


def test_search_by_medium_total_matches_count(client, wikidata_test_data):
    query = wikidata_test_data["medium_query"]
    client_db = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27018"))
    artwork_entities = client_db[os.getenv("MONGO_DB", "noi")]["artwork_entities"]
    count = artwork_entities.count_documents(
        {"profile.material_labels": {"$regex": re.escape(query), "$options": "i"}}
    )

    r = client.get(
        "/api/art/wikidata/search-by-medium", params={"medium": query, "limit": 5, "page": 1}
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["Pagination Info"]["Total"] == count


def test_get_artwork_by_artist_empty(client):
    r = client.get(
        "/api/art/wikidata/get-artwork-by-artist",
        params={"artist_qid": "QTEST_NO_EDGES_12345", "limit": 5, "page": 1},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["Results"] == []
    assert data["Pagination Info"]["Total"] == 0
