from fastapi import APIRouter, UploadFile, File, HTTPException
from fastapi.responses import FileResponse
from pathlib import Path
from functools import lru_cache
from typing import List
from urllib.parse import quote
import random
import uuid

router = APIRouter()
STATIC = Path(__file__).resolve().parents[1] / "static"
PDFS = STATIC
DATA_ROOT = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "artbench-10-imagefolder-split-full"
)
IMPRESSIONISM_DIR = DATA_ROOT / "train" / "impressionism"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
DATA_ROOT_RESOLVED = DATA_ROOT.resolve()


@lru_cache(maxsize=1)
def _impressionism_images() -> List[Path]:
    if not IMPRESSIONISM_DIR.exists():
        return []
    return [
        path
        for path in IMPRESSIONISM_DIR.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_EXTS
    ]


def _image_title(path: Path) -> str:
    return path.stem.replace("-", " ").replace("_", " ").strip()


@router.get("/pdfs")
def list_pdfs():
    return [
        {
            "source_id": "doi_sample_1",
            "title": "Sample MIP Paper (mock)",
            "file_url": "/static/sample.pdf",
        },
        {
            "source_id": "doi_sample_2",
            "title": "Another Paper (mock)",
            "file_url": "/static/sample.pdf",
        },
    ]


@router.get("/pdfs/{source_id}/content")
def pdf_content(source_id: str):
    if source_id.startswith("uploaded_"):
        stem = source_id.replace("uploaded_", "")  # 'upload_<hash>'
        fpath = STATIC / f"{stem}.pdf"
        if fpath.exists():
            return FileResponse(
                fpath, media_type="application/pdf", filename=fpath.name
            )
    return FileResponse(
        STATIC / "sample.pdf", media_type="application/pdf", filename="sample.pdf"
    )


@router.post("/upload")
async def upload_pdf(file: UploadFile = File(...)):
    target = PDFS / f"upload_{uuid.uuid4().hex[:8]}.pdf"
    data = await file.read()
    if not data:
        data = (STATIC / "sample.pdf").read_bytes()
    target.write_bytes(data)
    return {
        "source_id": f"uploaded_{target.stem}",
        "file_url": f"/static/{target.name}",
    }


@router.get("/pdfs/{source_id}/canonical-properties")
def canonical_props(source_id: str):
    props = [
        {
            "property_id": "prop_001",
            "name": "amount",
            "value": 470.0,
            "error": 1.45,
            "units": "µL",
            "raw_value": "470 ± 1.45 µL added to pre-complex",
            "context": "polymerization mixture",
            "category": "recipe",
            "qualifiers": {"role": "cross-linker"},
            "source_id": source_id,
            "confidence": 0.9,
        },
        {
            "property_id": "prop_002",
            "name": "monomer_ratio",
            "value": 1.0,
            "error": 0.0,
            "units": "mol/mol",
            "raw_value": "1:1",
            "context": "pre-complex",
            "category": "recipe",
            "qualifiers": {"role": "monomer"},
            "source_id": source_id,
            "confidence": 0.8,
        },
    ]
    return props


@router.get("/random-images")
def random_images(limit: int = 12):
    if limit <= 0:
        return []
    images = _impressionism_images()
    if not images:
        return []
    count = min(limit, len(images))
    picks = random.sample(images, count)
    response = []
    for img in picks:
        rel = img.relative_to(DATA_ROOT).as_posix()
        response.append(
            {
                "image_id": rel,
                "title": _image_title(img),
                "file_url": f"/api/gallery/images/{quote(rel)}",
            }
        )
    return response


@router.get("/images/{image_path:path}")
def image_file(image_path: str):
    candidate = (DATA_ROOT / image_path).resolve()
    if not str(candidate).startswith(str(DATA_ROOT_RESOLVED)):
        raise HTTPException(status_code=400, detail="Invalid image path.")
    if not candidate.exists() or not candidate.is_file():
        raise HTTPException(status_code=404, detail="Image not found.")
    if candidate.suffix.lower() not in IMAGE_EXTS:
        raise HTTPException(status_code=404, detail="Image not found.")
    return FileResponse(candidate)
