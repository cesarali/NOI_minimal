"""Shared pytest fixtures for NOI API v2 tests.

Why you saw `ModuleNotFoundError: No module named 'app'`
--------------------------------------------------------
Your repo layout is typically:

  NOI_beta/
    server/
      app/
        main.py
      tests/
        ...

If you run `pytest` from the repo root (NOI_beta/), then `server/` is **not**
automatically on `PYTHONPATH`, so `import app.main` fails.

This conftest makes the tests location-independent by adding `server/` to
`sys.path` at runtime (derived from this file location).

The tests still use FastAPI's in-process TestClient (no network calls).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Generator

import pytest
from pymongo import MongoClient


# ---------------------------------------------------------------------
# Ensure `server/` is on sys.path so `import app.main` works regardless
# of where pytest is invoked from.
# ---------------------------------------------------------------------

_THIS_FILE = Path(__file__).resolve()
_SERVER_DIR = _THIS_FILE.parents[1]          # .../server
_REPO_ROOT = _THIS_FILE.parents[2]           # .../NOI_beta (likely)

if str(_SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(_SERVER_DIR))


def _mongo_uri() -> str:
    return os.getenv("MONGO_URI", "mongodb://localhost:27018")


@pytest.fixture(scope="session", autouse=True)
def require_mongo() -> None:
    """Skip the whole test session if Mongo is not reachable."""
    try:
        client = MongoClient(_mongo_uri(), serverSelectionTimeoutMS=1000)
        client.admin.command("ping")
    except Exception as e:
        pytest.skip(f"MongoDB not reachable at {_mongo_uri()}: {e}")


@pytest.fixture(scope="session")
def client() -> Generator:
    """FastAPI TestClient for the app (in-process)."""
    from fastapi.testclient import TestClient

    # Preferred import with server/ on sys.path
    try:
        from app.main import app  # type: ignore
    except Exception:
        # Fallbacks for alternate layouts
        try:
            from server.app.main import app  # type: ignore
        except Exception as e:
            raise RuntimeError(
                "Could not import the FastAPI app. "\
                "Expected `server/app/main.py` exporting `app`. "\
                "Try running pytest from `server/`, or ensure `server/` is on PYTHONPATH."
            ) from e

    with TestClient(app) as c:
        yield c
