import os
from pathlib import Path
from mcp_sqlite_server import create_sqlite_tool_server
import uvicorn

def _resolve_db_path() -> Path:
    env_path = os.getenv("PK_SQLITE_PATH")
    if env_path and Path(env_path).expanduser().exists():
        return Path(env_path).expanduser()

    root = Path(__file__).resolve().parents[2]
    candidate = root / "data" / "pk-database.db"
    if candidate.exists():
        return candidate

    fallback = Path("/srv/data/pk-database.db")
    if fallback.exists():
        return fallback

    raise FileNotFoundError(
        f"pk-database.db not found; tried "
        f"{env_path or '(env not set)'}, {candidate}, {fallback}"
    )

db_path = str(_resolve_db_path())
app = create_sqlite_tool_server(db_path)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=6000)



