"""Tests for Art API router (search + artwork detail)."""

from __future__ import annotations


def _sample_artbench_doc():
    from app.core.db import get_artbench_points

    artbench = get_artbench_points()
    return artbench.find_one(
        {
            "filename": {"$exists": True, "$ne": ""},
            "artwork_key": {"$exists": True, "$ne": ""},
        },
        projection={
            "_id": 0,
            "artwork_key": 1,
            "filename": 1,
            "artist_qid": 1,
            "meta.artist": 1,
            "artist_string": 1,
        },
    )


def _sample_artist_qid_doc():
    from app.core.db import get_artbench_points

    artbench = get_artbench_points()
    return artbench.find_one(
        {"artist_qid": {"$exists": True, "$ne": ""}},
        projection={
            "_id": 0,
            "artwork_key": 1,
            "filename": 1,
            "artist_qid": 1,
        },
    )


def _sample_artist_entity():
    from app.core.db import get_entities

    entities = get_entities()
    return entities.find_one(
        {"type": "artist", "label": {"$exists": True, "$ne": ""}},
        projection={"_id": 1, "label": 1},
    )


def test_art_api_search_by_title(client):
    doc = _sample_artbench_doc()
    assert doc, "Expected at least one ArtBench document in Mongo"

    title = doc.get("filename") or doc.get("artwork_key")
    r = client.get("/api/art/search-by-title", params={"title": title, "limit": 5})
    assert r.status_code == 200, r.text
    data = r.json()
    assert "Results" in data and isinstance(data["Results"], list)
    assert "Pagination Info" in data
    assert data["Results"], "Expected at least one search result"

    item = data["Results"][0]
    assert "Title" in item
    assert "Artwork ID" in item
    assert "Score" in item
    assert "image_url" in item
    assert item["image_url"].startswith("http://testserver/api/v2/images/")


def test_art_api_get_artwork_by_id(client):
    doc = _sample_artbench_doc()
    assert doc, "Expected at least one ArtBench document in Mongo"

    r = client.get(
        "/api/art/get-artwork-by-id",
        params={"id": doc["artwork_key"], "includeImage": False},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data.get("Artwork ID") == doc["artwork_key"]
    assert "Title" in data
    assert "image_url" in data
    assert data["image_url"].startswith("http://testserver/api/v2/images/")
    assert "raw" in data
    assert "artbench" in data["raw"]


def test_art_api_full_text_search(client):
    doc = _sample_artbench_doc()
    assert doc, "Expected at least one ArtBench document in Mongo"

    query_source = doc.get("meta", {}).get("artist") or doc.get("filename") or doc.get("artwork_key")
    query = (query_source or "").split("_", 1)[0]
    r = client.get("/api/art/full-text-search", params={"query": query, "limit": 5})
    assert r.status_code == 200, r.text
    data = r.json()
    assert "Results" in data and isinstance(data["Results"], list)
    assert "Pagination Info" in data


def test_art_api_search_for_artist(client):
    entity = _sample_artist_entity()
    query = (entity.get("label") if entity else "monet") or "monet"
    r = client.get("/api/art/search-for-artist", params={"name": query, "limit": 5})
    assert r.status_code == 200, r.text
    data = r.json()
    assert "Results" in data and isinstance(data["Results"], list)
    assert "Pagination Info" in data
    if data["Results"]:
        item = data["Results"][0]
        assert "Title" in item
        assert "Artist ID" in item
        assert "Score" in item


def test_art_api_get_artwork_by_artist(client):
    doc = _sample_artist_qid_doc()
    assert doc, "Expected at least one ArtBench doc with artist_qid"

    r = client.get("/api/art/get-artwork-by-artist", params={"id": doc["artist_qid"], "limit": 5})
    assert r.status_code == 200, r.text
    data = r.json()
    assert "Results" in data and isinstance(data["Results"], list)
    assert "Pagination Info" in data
    if data["Results"]:
        item = data["Results"][0]
        assert "Artwork ID" in item
        assert "Title" in item
        assert "image_url" in item
        assert item["image_url"].startswith("http://testserver/api/v2/images/")
