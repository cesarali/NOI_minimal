
# Monet Provenance Analysis – API Validation Workflow

This document summarizes the successful steps performed to validate that the public API
can answer the question:

> "Who were the most frequent buyers of Monet paintings — and in which time period?"

Only working steps are documented.

---

## 1. Verified API Access

Base URL:
https://api.barberini.navigating.art

Confirmed working endpoints:
- POST /pub/agents/query
- POST /pub/artworks/query
- GET  /pub/artworks/{id}/cataloguing

---

## 2. Retrieved Claude Monet (Agent ID)

Used:
POST /pub/agents/query

Filter:
{
  "filters": {
    "primary_name": "Claude Monet"
  }
}

Result:
Agent ID = 8

---

## 3. Retrieved All Monet Artworks

Used:
POST /pub/artworks/query

Filter:
{
  "filters": {
    "artist": { "id": "8" }
  }
}

Result:
- 40 artworks total
- Retrieved in a single page (page_size=100)

---

## 4. Retrieved Provenance Data

For each artwork ID:

GET /pub/artworks/{id}/cataloguing

Confirmed fields:
- provenance
- exhibition
- publication
- credit_line

Provenance entries contain:
- text (buyer/owner information + date)
- seq_num
- flags

Example provenance text:
Galerie Durand-Ruel, Paris (probably 1871)

---

## 5. Stored All Data Locally

Saved full dataset to:
monet_cataloguing_dump.json

This avoids repeated API calls and allows offline aggregation.

---

## 6. Extracted Buyer Frequencies

Processed provenance text locally:
- Removed HTML tags
- Extracted years via regex
- Extracted buyer labels heuristically
- Normalized buyer variants (e.g., Durand-Ruel variants)
- Filtered non-buyers (e.g., "Private collection", museums)

Computed:
- Buyer frequency (count of provenance mentions)
- Time span per buyer (min/max year)

---

## Result

The public API is sufficient to answer Q2 via:

1. POST /pub/artworks/query (artist filter)
2. GET /pub/artworks/{id}/cataloguing × N
3. Local text parsing + aggregation

Total API calls required:
- 1 artwork query
- 40 cataloguing calls
- = 41 total calls

---

## Architectural Insight

This workflow suggests a future MCP tool abstraction:

get_top_buyers_for_artist(artist_id, top_k=10)

instead of exposing raw provenance parsing logic to the model.

---

Status: Data access validated
