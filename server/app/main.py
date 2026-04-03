from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from .configs.loader import load_config_bundle
# server/app/main.py  (add these 2 lines)
from .mcp_server import mcp_wikidata_artbench as mcp_museum  # NEW

from .core import images as core_images
from .routers import (
    benchmarks,
    gallery,
    chat,
    configs,
    chat_v2,
    mcp_museum_v2,
    latent_art_spaces,
    latent,
    networks,
    art_api,
    art_api_artbench,
    art_api_wikidata,
    art_api_joins,
)

app = FastAPI(title="NOI Mock API v2.1")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

static_dir = Path(__file__).parent / "static"
ARTBENCH_ROOT = Path(
    "/home/cesarali/VirtualInsight/NOI_beta/server/data/artbench-10-imagefolder-split-full"
).resolve()
app.mount(
    "/static/artbench", StaticFiles(directory=str(ARTBENCH_ROOT)), name="artbench"
)


app.mount("/artbench", StaticFiles(directory=str(ARTBENCH_ROOT)), name="artbench")


app.include_router(gallery.router, prefix="/api/gallery", tags=["gallery"])
app.include_router(benchmarks.router, prefix="/api/benchmarks", tags=["benchmarks"])
app.include_router(chat.router, prefix="/api/chat", tags=["chat"])
app.include_router(chat_v2.router, prefix="/api/chat", tags=["chat-v2"])
app.include_router(configs.router, prefix="/api/configs", tags=["configs"])

# NEW feature slice
app.include_router(
    latent_art_spaces.router,
    prefix="/api/latent-art-spaces",
    tags=["latent-art-spaces"],
)

app.include_router(core_images.router, prefix="/api/v2", tags=["v2"])
app.include_router(latent.router, prefix="/api/v2/latent", tags=["v2-latent"])
app.include_router(networks.router, prefix="/api/v2/networks", tags=["v2-networks"])

# Art API endpoints (search + artwork detail)
app.include_router(art_api.router, prefix="/api/art", tags=["art-api"])
app.include_router(
    art_api_artbench.router, prefix="/api/art", tags=["art-api-artbench"]
)
app.include_router(
    art_api_wikidata.router, prefix="/api/art", tags=["art-api-wikidata"]
)
app.include_router(art_api_joins.router, prefix="/api/art", tags=["art-api-joins"])


app.include_router(mcp_museum.router, prefix="/api/mcp", tags=["mcp"])
app.include_router(mcp_museum_v2.router, prefix="/api/mcp/v2", tags=["mcp-v2"])

# Fail fast on malformed/invalid local JSON configurations.
load_config_bundle()
