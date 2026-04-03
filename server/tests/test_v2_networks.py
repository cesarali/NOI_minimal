"""Tests for NOI API v2 — Networks router."""

from __future__ import annotations


def test_v2_networks_relation_facets(client):
    r = client.get("/api/v2/networks/facets/relations")
    assert r.status_code == 200, r.text
    data = r.json()
    assert "items" in data and isinstance(data["items"], list)
    if data["items"]:
        it = data["items"][0]
        assert "value" in it
        assert "count" in it


def test_v2_networks_presets(client):
    r = client.get("/api/v2/networks/presets")
    assert r.status_code == 200, r.text
    data = r.json()
    assert "presets" in data and isinstance(data["presets"], list)
    assert data["presets"], "Expected at least one preset"
    p0 = data["presets"][0]
    assert "name" in p0
    assert "rel_keep" in p0


def test_v2_networks_graph_basic(client):
    r = client.get("/api/v2/networks/graph", params={"seed_n": 25})
    assert r.status_code == 200, r.text
    g = r.json()
    assert "nodes" in g and isinstance(g["nodes"], list)
    assert "edges" in g and isinstance(g["edges"], list)
    assert g["nodes"], "Expected non-empty graph nodes"

    n0 = g["nodes"][0]
    assert "id" in n0
    assert "label" in n0
    assert "type" in n0


def test_v2_networks_artist_images_join_and_stream(client):
    r = client.get("/api/v2/networks/graph", params={"seed_n": 50})
    assert r.status_code == 200, r.text
    nodes = r.json().get("nodes", [])
    artist_nodes = [n for n in nodes if n.get("type") == "artist"]

    assert artist_nodes, "Expected at least one artist node in the returned graph"
    artist_id = artist_nodes[0]["id"]

    imgs = client.get(f"/api/v2/networks/artists/{artist_id}/images", params={"limit": 5})
    assert imgs.status_code in (200, 404), imgs.text

    if imgs.status_code == 404:
        for n in artist_nodes[1:10]:
            artist_id = n["id"]
            imgs = client.get(f"/api/v2/networks/artists/{artist_id}/images", params={"limit": 5})
            if imgs.status_code == 200 and imgs.json().get("items"):
                break

    if imgs.status_code == 200 and imgs.json().get("items"):
        item0 = imgs.json()["items"][0]
        assert item0.get("artwork_key")
        assert item0.get("image_url")
        assert item0["image_url"].startswith("/api/v2/images/"), item0["image_url"]

        img_r = client.get(item0["image_url"])
        assert img_r.status_code == 200, img_r.text
        assert img_r.headers.get("content-type", "").startswith("image/")


def test_v2_networks_search(client):
    r = client.get("/api/v2/networks/search", params={"q": "mon"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert "items" in data and isinstance(data["items"], list)
