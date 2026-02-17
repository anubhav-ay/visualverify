"""
VisualVerify — FastAPI Application Entry Point
Context-Aware Visual Verification System for Misinformation Detection
"""

import uuid
import hashlib
import structlog
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, HttpUrl
from typing import Optional
from sqlalchemy import select

from config import get_settings
from database.session import get_db_session, init_db
from database.models import VerificationJob, VerificationResult, JobStatusEnum
from workers.tasks import run_verification_pipeline
from services.cache import CacheService
from services.qdrant_service import init_qdrant

logger = structlog.get_logger()
settings = get_settings()


# ─── Application Lifecycle ────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("startup_begin")
    await init_db()
    init_qdrant()
    logger.info("startup_complete", env=settings.APP_ENV)
    yield
    logger.info("shutdown")


app = FastAPI(
    title="VisualVerify API",
    description=(
        "Context-Aware Visual Verification System for Misinformation Detection. "
        "Submit an image URL and optional claim → receive a forensic verdict."
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

Instrumentator().instrument(app).expose(app, endpoint="/metrics")


# ─── Request / Response Schemas ───────────────────────────────────────────────

class VerifyRequest(BaseModel):
    image_url: HttpUrl
    user_claim: Optional[str] = None
    priority: Optional[str] = "normal"   # "normal" | "high"

    model_config = {"json_schema_extra": {"example": {
        "image_url": "https://upload.wikimedia.org/wikipedia/commons/thumb/3/3f/Bikesgray.jpg/320px-Bikesgray.jpg",
        "user_claim": "People fleeing the 2024 earthquake in Turkey",
        "priority": "normal",
    }}}


class JobCreatedResponse(BaseModel):
    job_id: str
    status: str
    message: str
    poll_url: str


class ProgressiveResult(BaseModel):
    job_id: str
    status: str
    phase_progress: dict
    partial_results: Optional[dict] = None
    final_result: Optional[dict] = None
    error: Optional[str] = None


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _serialize_result(result: VerificationResult) -> dict:
    return {
        "verdict": result.verdict.value,
        "confidence_score": result.confidence_score,
        "explanation": result.explanation,
        "evidence_sources": result.evidence_sources,
        "reasoning_factors": result.reasoning_factors,
        "reconstructed_real_context": result.reconstructed_real_context,
        "extracted_claim_context": result.extracted_claim_context,
        "risk_breakdown": result.risk_breakdown,
    }


# ─── Endpoints ────────────────────────────────────────────────────────────────

@app.get("/", tags=["System"])
async def root():
    return {
        "service": "VisualVerify",
        "version": "1.0.0",
        "status": "running",
        "docs": "/docs",
        "endpoints": {
            "submit_url":    "POST /verify",
            "submit_file":   "POST /verify/upload",
            "poll_result":   "GET  /result/{job_id}",
            "health":        "GET  /health",
            "metrics":       "GET  /metrics",
        },
    }


@app.get("/health", tags=["System"])
async def health():
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "env": settings.APP_ENV,
    }


@app.post("/verify", response_model=JobCreatedResponse, status_code=202, tags=["Verification"])
async def submit_verification(request: VerifyRequest):
    """
    Submit an image URL for verification.
    Returns immediately with a job_id. Processing is fully asynchronous.
    Poll GET /result/{job_id} for updates and final result.
    """
    async with get_db_session() as db:
        job = VerificationJob(
            status=JobStatusEnum.PENDING,
            image_url=str(request.image_url),
            user_claim=request.user_claim,
            phase_progress={"current_phase": 0, "pct": 0, "phases_completed": []},
        )
        db.add(job)
        await db.commit()
        await db.refresh(job)
        job_id = str(job.id)

    queue = "high" if request.priority == "high" else "default"
    run_verification_pipeline.apply_async(
        args=[job_id, str(request.image_url), request.user_claim],
        queue=queue,
        task_id=job_id,
    )

    logger.info("job_created", job_id=job_id, image_url=str(request.image_url), queue=queue)

    return JobCreatedResponse(
        job_id=job_id,
        status="PENDING",
        message=(
            "Verification job submitted. "
            "Poll GET /result/{job_id} every 3–5 seconds for progressive updates."
        ),
        poll_url=f"/result/{job_id}",
    )


@app.post("/verify/upload", response_model=JobCreatedResponse, status_code=202, tags=["Verification"])
async def submit_upload(
    file: UploadFile = File(..., description="Image file (JPEG, PNG, WEBP)"),
    user_claim: Optional[str] = Form(None, description="Caption or claim to verify"),
):
    """
    Submit a local image file for verification.
    File is saved temporarily and processed the same way as a URL submission.
    """
    ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported media type: {file.content_type}. Use JPEG, PNG, WEBP or GIF.",
        )

    content = await file.read()
    max_bytes = settings.MAX_IMAGE_SIZE_MB * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds {settings.MAX_IMAGE_SIZE_MB}MB limit.",
        )

    file_hash  = hashlib.md5(content).hexdigest()
    temp_path  = f"/tmp/{file_hash}_{file.filename}"
    with open(temp_path, "wb") as f:
        f.write(content)

    async with get_db_session() as db:
        job = VerificationJob(
            status=JobStatusEnum.PENDING,
            image_url=None,
            image_hash=file_hash,
            user_claim=user_claim,
            phase_progress={"current_phase": 0, "pct": 0, "phases_completed": []},
        )
        db.add(job)
        await db.commit()
        await db.refresh(job)
        job_id = str(job.id)

    run_verification_pipeline.apply_async(
        args=[job_id, None, user_claim, temp_path],
        queue="default",
        task_id=job_id,
    )

    logger.info("upload_job_created", job_id=job_id, filename=file.filename, size=len(content))

    return JobCreatedResponse(
        job_id=job_id,
        status="PENDING",
        message="File uploaded. Verification in progress. Poll GET /result/{job_id}.",
        poll_url=f"/result/{job_id}",
    )


@app.get("/result/{job_id}", response_model=ProgressiveResult, tags=["Verification"])
async def get_result(job_id: str):
    """
    Progressive result endpoint.
    - PENDING / PROCESSING: returns current phase and percentage
    - COMPLETED: returns full forensic result with verdict, explanation, and evidence
    - FAILED: returns error message
    Completed results are cached in Redis for 1 hour.
    """
    # Check Redis cache first (completed results)
    cache = CacheService()
    cached = await cache.get(f"result:{job_id}")
    if cached:
        return ProgressiveResult(**cached)

    async with get_db_session() as db:
        try:
            job_uuid = uuid.UUID(job_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid job_id format (must be UUID).")

        job = await db.get(VerificationJob, job_uuid)
        if not job:
            raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")

        response = ProgressiveResult(
            job_id=job_id,
            status=job.status.value,
            phase_progress=job.phase_progress or {},
            error=job.error_message,
        )

        if job.status == JobStatusEnum.COMPLETED and job.result_id:
            result = await db.get(VerificationResult, job.result_id)
            if result:
                response.final_result = _serialize_result(result)
                # Cache for 1 hour
                await cache.set(f"result:{job_id}", response.model_dump(), ttl=3600)

        elif job.status in (JobStatusEnum.PROCESSING, JobStatusEnum.PARTIAL):
            response.partial_results = job.phase_progress.get("partial_data", {})

    return response


@app.get("/jobs", tags=["System"])
async def list_recent_jobs(limit: int = 20):
    """List most recent verification jobs."""
    async with get_db_session() as db:
        from sqlalchemy import desc
        rows = (await db.execute(
            select(VerificationJob)
            .order_by(desc(VerificationJob.created_at))
            .limit(min(limit, 100))
        )).scalars().all()
        return [
            {
                "job_id": str(j.id),
                "status": j.status.value,
                "image_url": j.image_url,
                "created_at": j.created_at.isoformat() if j.created_at else None,
                "phase_progress": j.phase_progress,
            }
            for j in rows
        ]


# ─── Global Exception Handler ─────────────────────────────────────────────────

@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    logger.error("unhandled_exception", error=str(exc), path=str(request.url))
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error. Please try again."},
    )
