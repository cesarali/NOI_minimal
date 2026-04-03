from __future__ import annotations


def test_benchmarks_questions_default_language(client):
    response = client.get("/api/benchmarks/questions")
    assert response.status_code == 200, response.text

    payload = response.json()
    assert payload["language"] == "en"
    assert "catalog_name" in payload
    assert isinstance(payload["items"], list)
    assert payload["items"], "Expected benchmark items"
    assert "id" in payload["items"][0]
    assert "question" in payload["items"][0]


def test_benchmarks_questions_german_language(client):
    response = client.get("/api/benchmarks/questions", params={"lang": "de"})
    assert response.status_code == 200, response.text

    payload = response.json()
    assert payload["language"] == "de"
    assert isinstance(payload["items"], list)
    assert payload["items"], "Expected benchmark items"
