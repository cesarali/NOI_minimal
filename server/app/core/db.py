"""server/app/core/db.py

MongoDB access helpers for NOI API v2.

Goals
-----
- Keep connection settings in environment variables.
- Provide small FastAPI dependencies that return collections.
- Avoid scattering MongoClient(...) across many router files.

Environment variables
---------------------
- MONGO_URI (default: mongodb://localhost:27018)
- MONGO_DB  (default: noi)

Collections used in this project
--------------------------------
- artbench_points : base ArtBench image-level docs + latent coordinates
- entities        : Wikidata graph nodes (artists + typed nodes)
- edges           : Wikidata graph edges
- artwork_entities: Wikidata artwork nodes (optional enrichment)
- artwork_edges   : Wikidata artwork edges (optional enrichment)
"""

from __future__ import annotations

import os
from functools import lru_cache

from pymongo import MongoClient
from pymongo.collection import Collection
from pymongo.database import Database


@lru_cache(maxsize=1)
def _client() -> MongoClient:
    """Return a cached MongoClient.

    Rationale:
      MongoClient is thread-safe and designed to be reused. This keeps API
      latency stable and avoids unnecessary reconnect churn.
    """
    mongo_uri = os.getenv("MONGO_URI", "mongodb://localhost:27018")
    return MongoClient(mongo_uri)


def get_db() -> Database:
    db_name = os.getenv("MONGO_DB", "noi")
    return _client()[db_name]


def coll(name: str) -> Collection:
    return get_db()[name]


# Convenience dependencies (import these in routers)

def get_artbench_points() -> Collection:
    return coll(os.getenv("MONGO_COLL", "artbench_points"))


def get_entities() -> Collection:
    return coll("entities")


def get_edges() -> Collection:
    return coll("edges")


def get_artwork_entities() -> Collection:
    return coll("artwork_entities")


def get_artwork_edges() -> Collection:
    return coll("artwork_edges")
