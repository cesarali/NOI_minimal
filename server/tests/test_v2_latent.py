"""Tests for NOI API v2 — Latent Spaces router."""

from __future__ import annotations


def test_v2_latent_facets_classes(client):
    r = client.get("/api/v2/latent/facets/classes")
    assert r.status_code == 200, r.text
    data = r.json()
    assert "items" in data and isinstance(data["items"], list)
    if data["items"]:
        it = data["items"][0]
        assert "value" in it
        assert "count" in it


def test_v2_latent_points_lightweight(client):
    r = client.get("/api/v2/latent/points", params={"limit": 10})
    assert r.status_code == 200, r.text
    data = r.json()
    assert "points" in data and isinstance(data["points"], list)
    assert len(data["points"]) <= 10
    if data["points"]:
        p = data["points"][0]
        assert "artwork_key" in p and isinstance(p["artwork_key"], str)
        assert "x" in p and isinstance(p["x"], (int, float))
        assert "y" in p and isinstance(p["y"], (int, float))


def test_v2_latent_points_with_image_url_and_image_stream(client):
    r = client.get("/api/v2/latent/points", params={"limit": 5, "include_image_url": True})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["points"], "Expected at least one point in the DB"

    p0 = data["points"][0]
    assert p0.get("image_url"), "Expected image_url when include_image_url=true"
    assert p0["image_url"].startswith("/api/v2/images/"), p0["image_url"]

    img_r = client.get(p0["image_url"])
    assert img_r.status_code == 200, img_r.text
    assert img_r.headers.get("content-type", "").startswith("image/")


def test_v2_latent_artwork_detail(client):
    r = client.get("/api/v2/latent/points", params={"limit": 1})
    assert r.status_code == 200, r.text
    pts = r.json()["points"]
    assert pts, "Expected at least one point in the DB"
    k = pts[0]["artwork_key"]

    d = client.get(f"/api/v2/latent/artworks/{k}")
    assert d.status_code == 200, d.text
    doc = d.json()
    assert doc.get("artwork_key") == k
    assert "image_url" in doc
