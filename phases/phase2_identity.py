"""
Phase 2 — Image Identity Engine
Fingerprints the image using pHash, dHash, MD5, CLIP embeddings, and EXIF.
Returns immediately if the image was seen before (cache hit).
"""

import hashlib
import io
import structlog
import torch
import imagehash
import exifread
import httpx
from PIL import Image
from sqlalchemy import select

from database.session import get_db_session
from database.models import ImageIdentity, VerificationJob, JobStatusEnum
from services.qdrant_service import search_similar, upsert_vector

logger = structlog.get_logger()

# Load CLIP model once at module level
try:
    import open_clip
    _clip_model, _, _clip_preprocess = open_clip.create_model_and_transforms(
        "ViT-B-32", pretrained="openai"
    )
    _clip_model.eval()
    CLIP_AVAILABLE = True
    logger.info("clip_model_loaded")
except Exception as e:
    CLIP_AVAILABLE = False
    logger.warning("clip_not_available", error=str(e))


async def _load_image(image_url: str = None, local_path: str = None) -> tuple:
    if local_path:
        with open(local_path, "rb") as f:
            img_bytes = f.read()
    elif image_url:
        async with httpx.AsyncClient(timeout=25, follow_redirects=True) as client:
            resp = await client.get(image_url)
            resp.raise_for_status()
            img_bytes = resp.content
    else:
        raise ValueError("Either image_url or local_path is required.")
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    return img, img_bytes


def _extract_exif(img_bytes: bytes) -> dict:
    try:
        tags = exifread.process_file(io.BytesIO(img_bytes), stop_tag="UNDEF", details=False)
        return {
            "datetime_original": str(tags.get("EXIF DateTimeOriginal", "")),
            "camera_make": str(tags.get("Image Make", "")),
            "camera_model": str(tags.get("Image Model", "")),
            "software": str(tags.get("Image Software", "")),
            "gps_lat": str(tags.get("GPS GPSLatitude", "")),
            "gps_lon": str(tags.get("GPS GPSLongitude", "")),
            "gps_lat_ref": str(tags.get("GPS GPSLatitudeRef", "")),
            "gps_lon_ref": str(tags.get("GPS GPSLongitudeRef", "")),
        }
    except Exception as e:
        logger.warning("exif_extraction_failed", error=str(e))
        return {}


def _compute_clip_embedding(img: Image.Image) -> list:
    if not CLIP_AVAILABLE:
        return []
    try:
        tensor = _clip_preprocess(img).unsqueeze(0)
        with torch.no_grad():
            features = _clip_model.encode_image(tensor)
            features = features / features.norm(dim=-1, keepdim=True)
        return features.squeeze().cpu().numpy().tolist()
    except Exception as e:
        logger.warning("clip_embedding_failed", error=str(e))
        return []


async def run_phase2(job_id: str, image_url: str = None, local_path: str = None) -> dict:
    logger.info("phase2_start", job_id=job_id)

    img, img_bytes = await _load_image(image_url, local_path)

    # Compute fingerprints
    md5   = hashlib.md5(img_bytes).hexdigest()
    phash = str(imagehash.phash(img))
    dhash = str(imagehash.dhash(img))
    exif  = _extract_exif(img_bytes)

    async with get_db_session() as db:
        # ── Exact MD5 match → return cached result ──────────────────────
        existing = (await db.execute(
            select(ImageIdentity).where(ImageIdentity.md5 == md5)
        )).scalars().first()

        if existing:
            existing.seen_count += 1
            await db.commit()
            if existing.canonical_result_id:
                job = await db.get(VerificationJob, job_id)
                if job:
                    job.status = JobStatusEnum.COMPLETED
                    job.result_id = existing.canonical_result_id
                    await db.commit()
                logger.info("phase2_cache_hit_exact", job_id=job_id)
                return {"cache_hit": True, "job_id": job_id}

        # ── CLIP embedding → Qdrant ANN search ─────────────────────────
        embedding = _compute_clip_embedding(img)
        similar_matches = []
        if embedding:
            similar_matches = search_similar(embedding, limit=5, threshold=0.97)
            if similar_matches:
                logger.info("phase2_visual_duplicate", job_id=job_id,
                            score=similar_matches[0].score)

        # ── Store new ImageIdentity ─────────────────────────────────────
        identity = ImageIdentity(
            md5=md5,
            phash=phash,
            dhash=dhash,
            exif_data=exif,
            width=img.width,
            height=img.height,
            file_size_bytes=len(img_bytes),
        )
        db.add(identity)
        await db.commit()
        await db.refresh(identity)

        # Upsert vector in Qdrant
        if embedding:
            upsert_vector(
                point_id=str(identity.id),
                vector=embedding,
                payload={"job_id": job_id, "phash": phash, "md5": md5},
            )

    logger.info("phase2_complete", job_id=job_id, phash=phash, md5=md5[:8])

    return {
        "job_id": job_id,
        "image_url": image_url,
        "identity_id": str(identity.id),
        "phash": phash,
        "dhash": dhash,
        "md5": md5,
        "embedding": embedding,
        "exif_data": exif,
        "cache_hit": False,
        "similar_matches": [{"score": m.score, "id": str(m.id)} for m in similar_matches],
    }
