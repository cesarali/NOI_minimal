# NOI MCP Tools – Technical Design Document

## Context

The **NOI Questions Catalog** (71 questions, EN/DE) targets scholarly queries over provenance, exhibitions, auctions, agents, places, and digitized resources. The public API provides atomic retrieval primitives (query endpoints + per-record detail), but many questions require **fan-out** (e.g., artist → artworks → cataloguing per artwork) and **local post-processing** (notably provenance parsing from free text). The MCP layer should therefore be a *task-shaped analytics layer*, not a thin wrapper over endpoints.

This document specifies the **10-tool** MCP contract, the implementation patterns, and a validation plan for a coworker to implement/verify endpoint call sequences.

---

## Goals / Non-goals

### Goals
- Provide **~10 stable tools** that cover the question catalog via `task` enums (tool-internal variants).
- Make tool calls **deterministic, bounded, and cacheable** (avoid unbounded N+1 loops).
- Return results with **evidence** (API record IDs, endpoint provenance, short text snippets).
- Keep the contract compatible with the existing tool-loop: tool output is JSON and includes a `content[].text`.

### Non-goals
- Perfect NLP extraction from provenance text on day 1 (we start with robust heuristics + iteration).
- UI rendering specs (handled elsewhere); we return data structures amenable to frontend visualization.

---

## Public API Building Blocks (required)

Key endpoints used across tools (from the public swagger):
- Agents:
  - `POST /pub/agents/query` (name→id resolution; filtering)
  - `GET /pub/agents/{id}`
  - `GET /pub/agents/{id}/relationships`
  - `POST /pub/agents/query/collectors`
- Artworks:
  - `POST /pub/artworks/query`
  - `GET /pub/artworks/{id}`
  - `GET /pub/artworks/{id}/cataloguing`  ✅ provenance/exhibition/publication live here
- Exhibitions:
  - `POST /pub/exhibitions/query`, `GET /pub/exhibitions/{id}`, `GET /pub/exhibitions/{id}/artworks`
- Auctions:
  - `POST /pub/auctions/query`, `GET /pub/auctions/{id}`, `GET /pub/auctions/{id}/artworks`
- Places:
  - `POST /pub/places/query`
- Publications:
  - `POST /pub/publications/query`, `GET /pub/publications/{id}`, `POST /pub/publications/{id}/pages/query`, `GET /pub/publications/{id}/artworks`
- Resources (archival):
  - `POST /pub/resources/query`, `POST /pub/resources/indexing_terms/query`, `GET /pub/resources/{id}`, `GET /pub/resources/{id}/media`

---

## Tool Inventory (10 tools)

All tools share:
- `task` (enum) selecting a specific analysis path
- optional `*_id` and `*_name` fields (names must be resolved to ids inside the tool)
- fan-out bounds: `page_size`, `max_pages`, `max_artworks`
- `include_evidence` flag

### 1) `noi-agent-relations`
Tasks:
- `direct_relationships` (Q1): “Which artists had a direct relationship with Paul Durand-Ruel?”
- `relationship_summary`
- `collectors_for_artist`

Implementation sketch:
1. Resolve `agent_name` → `agent_id` via `/pub/agents/query` (exact match first, then fuzzy).
2. Fetch `/pub/agents/{id}/relationships`.
3. Filter to artists (via `agent_type` or via additional `/pub/agents/{id}` lookups).
4. Return edges + unique node list; include evidence referencing relationship payload.

### 2) `noi-artwork-production-and-location`
Tasks:
- `paintings_between_years_with_locations` (Q4)
- `artworks_by_period_grouped_by_location`
- `artworks_by_place_and_time`

Implementation sketch:
1. Resolve `artist_name` → id.
2. Query artworks via `/pub/artworks/query` with date filters when possible.
3. For each artwork, fetch `/pub/artworks/{id}` (or parse location fields if already in query payload).
4. Aggregate/group-by current location and return a stable table.

### 3) `noi-provenance-ownership-analytics`
Tasks (core provenance):
- `top_buyers_for_artist` (Q2)
- `provenance_gaps_between_years` (Q6)
- `forced_sales_between_years` (Q8)
- `owned_by_agent` (Q9)
- `owned_by_both_agents` (Q10)
- `ownership_transfer_network_for_artwork` (Q11)
- `buyback_loops_for_artist` (Q24)

Implementation sketch:
1. Resolve inputs (artist/agent/artwork).
2. Retrieve candidate artworks via `/pub/artworks/query`.
3. **Fan-out**: for each artwork id, fetch `/pub/artworks/{id}/cataloguing`.
4. Extract provenance entries (`provenance[].text`) and normalize:
   - strip HTML tags, unescape entities, normalize whitespace
   - extract years via regex `(1[5-9]\d{2}|20\d{2})`
   - extract “head” owner label heuristically: `text.split("(")[0]`, remove “Sale …”, etc.
5. Task-specific aggregations:
   - Top buyers: counts by owner label; also compute min/max year span from provenance text.
   - Gaps 1933–1945: detect missing coverage of years for each artwork; return list with gap ranges.
   - Forced sales: keyword + pattern search (`confisc*`, `forc*`, `seized`, `aryan*`, etc.) + year overlap.
   - Owned-by: check whether provenance contains agent label (or agent id if structured in future).
   - Transfer network: build consecutive owner edges in provenance order (best-effort).
6. Evidence: for each returned item, include `(artwork_id, cataloguing_endpoint, provenance_snippet)`.

### 4) `noi-exhibition-analytics`
Tasks:
- `exhibition_links_two_artists` (Q3)
- `impressionist_exhibition_1874_stats` (Q5)
- `artworks_exhibited_more_than_n_times` (Q7)
- `artworks_in_thematic_exhibitions` (Q14)
- `compare_exhibition_histories` (Q15)

Implementation sketch:
1. Use `/pub/exhibitions/query` (date/theme filters where possible).
2. For each exhibition, fetch artworks via `/pub/exhibitions/{id}/artworks`.
3. Join with artist IDs from artworks; compute intersections and counts.

### 5) `noi-auction-analytics`
Tasks:
- `auctions_for_artist`
- `auctions_for_artwork`
- `auction_initiators_and_roles`
- `auction_price_series`

Implementation sketch:
1. Query auctions `/pub/auctions/query`.
2. For each auction id, fetch `/pub/auctions/{id}/artworks` (lots).
3. Aggregate by initiator/auction house; extract price fields when present.

### 6) `noi-archival-and-publication-search`
Tasks:
- `find_mentions_of_agent` (Q18/Q19/Q51)
- `find_mentions_of_artwork` (Q57)
- plus generic `search_resources` / `search_publications`

Implementation sketch:
1. Use `/pub/resources/query` and `/pub/publications/query` with keyword filtering.
2. For publications, optionally call `/pub/publications/{id}/pages/query` to retrieve matching pages.
3. Return ranked hits with short excerpts and media/page references as evidence.

### 7) `noi-portrait-and-social-roles`
Tasks:
- `agents_by_profession_or_role` (Q55–56)
- `portraits_by_artist`
- `who_portrayed_whom` (Q61–62)

Implementation sketch:
- Prefer structured roles if present in agent records; else back off to resource indexing terms.
- For portraits, query artworks by keywords/subjects; verify using artwork metadata + cataloguing notes.

### 8) `noi-geo-mobility-and-places`
Tasks:
- `places_for_artist` (Q28–32)
- `place_overlap_between_agents` (Q40–41)
- `place_network` (Q71)

Implementation sketch:
1. Use agent birth/death places from `/pub/agents/{id}` and place mentions in cataloguing/exhibitions.
2. Resolve place names via `/pub/places/query`.
3. Build place timelines and overlaps; for networks return node/edge list.

### 9) `noi-cross-source-discrepancy-detection`
Tasks:
- `title_variants_across_catalogues` (Q12)
- `depicted_vs_ownership_discrepancies` (Q13)

Implementation sketch:
- Title variants: compare `cataloguing.exhibition[]` titles vs `artworks/{id}` canonical title; surface diffs.
- Depicted vs ownership: identify depicted owner claims in exhibition texts, compare against provenance-derived owners.

### 10) `noi-historical-event-alignment`
Tasks:
- `align_exhibitions_to_events` (Q23)
- `align_artworks_to_events` (Q33)

Implementation sketch:
- Use a curated event list (local JSON or Wikidata). For each event time window, intersect with exhibition/artwork dates.

---

## Question-to-Tool Mapping (for validation)

- Q1 → `noi-agent-relations:direct_relationships`
- Q2 → `noi-provenance-ownership-analytics:top_buyers_for_artist`
- Q3 → `noi-exhibition-analytics:exhibition_links_two_artists`
- Q4 → `noi-artwork-production-and-location:paintings_between_years_with_locations`
- Q5 → `noi-exhibition-analytics:impressionist_exhibition_1874_stats`
- Q6 → `noi-provenance-ownership-analytics:provenance_gaps_between_years` (1933–1945)
- Q7 → `noi-exhibition-analytics:artworks_exhibited_more_than_n_times` (n=5)
- Q8 → `noi-provenance-ownership-analytics:forced_sales_between_years` (1933–1945)
- Q9 → `noi-provenance-ownership-analytics:owned_by_agent` (Paul Cassirer)
- Q10 → `noi-provenance-ownership-analytics:owned_by_both_agents` (Cassirer + Durand-Ruel)
- Q11 → `noi-provenance-ownership-analytics:ownership_transfer_network_for_artwork`
- Q12 → `noi-cross-source-discrepancy-detection:title_variants_across_catalogues`
- Q13 → `noi-cross-source-discrepancy-detection:depicted_vs_ownership_discrepancies`
- Q14 → `noi-exhibition-analytics:artworks_in_thematic_exhibitions` (theme='Landscape')
- Q15 → `noi-exhibition-analytics:compare_exhibition_histories`
- Remaining questions map to the same 10 tools via the nearest matching task; expand the enum lists only when a question cannot be expressed by an existing task.

---

## Output Format (recommended)

Each tool should return:
- `content`: text summary for the LLM to quote/ground
- `data`: structured payload (tables, nodes/edges, time series) for UI and testing
- `evidence`: list of objects like:
  - `{ "endpoint": "/pub/artworks/{id}/cataloguing", "record_id": "202", "snippet": "Galerie Durand-Ruel..." }`
- `debug`: optional counters (requests, cache hits, fan-out sizes)

---

## Caching and Fan-out Control (must)

- Cache name→id resolutions (`agents/query`, `places/query`).
- Cache `cataloguing` per artwork id (this is the dominant cost).
- Enforce `max_pages`, `max_artworks` caps; return a warning in `content` if truncated.

---

## Validation Plan (coworker checklist)

For each tool task:
1. Implement the endpoint call sequence with logging of:
   - request URL, payload, pagination object, total records
2. Save a minimal JSON artifact (snapshot) for regression tests.
3. Add at least one “golden query” with stable expected properties:
   - non-empty results, contains known entities (e.g., Monet id 8), etc.
4. Confirm the tool returns both `content` and `data` and includes evidence pointers.

---

## Incremental Rollout Strategy

1) Implement **name/id resolution + paging helpers**.
2) Implement **cataloguing snapshot cache** (disk-backed optional).
3) Implement tools in priority order:
   - provenance (Q2/Q6/Q8/Q9–11), then exhibitions (Q3/Q5/Q7/Q14–15), then agents/places/resources.
4) Add discrepancy detectors last (they require more cross-joins and careful heuristics).
