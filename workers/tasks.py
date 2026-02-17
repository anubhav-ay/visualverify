import asyncio
import structlog
from workers.celery_app import celery_app
from database.session import get_db_session
from database.models import VerificationJob, JobStatusEnum

logger = structlog.get_logger()


def _run_async(coro):
    """Run an async coroutine from a sync Celery task context."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


async def _update_progress(job_id: str, phase: int, pct: int, partial_data: dict = None):
    async with get_db_session() as db:
        job = await db.get(VerificationJob, job_id)
        if job:
            job.status = JobStatusEnum.PROCESSING
            job.phase_progress = {
                "current_phase": phase,
                "pct": pct,
                "phases_completed": list(range(1, phase)),
                "partial_data": partial_data or {},
            }
            await db.commit()


async def _fail_job(job_id: str, error: str):
    async with get_db_session() as db:
        job = await db.get(VerificationJob, job_id)
        if job:
            job.status = JobStatusEnum.FAILED
            job.error_message = str(error)[:500]
            await db.commit()


@celery_app.task(bind=True, max_retries=2, default_retry_delay=15, name="workers.tasks.run_verification_pipeline")
def run_verification_pipeline(
    self,
    job_id: str,
    image_url: str,
    user_claim: str = None,
    local_path: str = None,
):
    """
    Main orchestration task.
    Runs phases 2–9 sequentially, updating job progress after each phase.
    """
    logger.info("pipeline_start", job_id=job_id, image_url=image_url)

    # Import phases here to avoid circular imports at module load time
    from phases.phase2_identity import run_phase2
    from phases.phase3_evidence import run_phase3
    from phases.phase4_validation import run_phase4
    from phases.phase5_reconstruction import run_phase5
    from phases.phase6_claim import run_phase6
    from phases.phase7_reasoning import run_phase7
    from phases.phase8_scoring import run_phase8
    from phases.phase9_explanation import run_phase9

    try:
        # ── Phase 2: Image Identity ────────────────────────────────────
        _run_async(_update_progress(job_id, 2, 10))
        context = _run_async(run_phase2(job_id, image_url, local_path))
        if context.get("cache_hit"):
            logger.info("cache_hit_early_exit", job_id=job_id)
            return {"status": "cached"}

        # ── Phase 3: Evidence Collection ──────────────────────────────
        _run_async(_update_progress(job_id, 3, 25))
        context = _run_async(run_phase3(context, user_claim))

        # ── Phase 4: Evidence Validation ──────────────────────────────
        _run_async(_update_progress(job_id, 4, 40))
        context = _run_async(run_phase4(context))

        # ── Phase 5: Reality Reconstruction ───────────────────────────
        _run_async(_update_progress(job_id, 5, 55))
        context = _run_async(run_phase5(context))

        # ── Phase 6: Claim Understanding ──────────────────────────────
        _run_async(_update_progress(job_id, 6, 65))
        context = _run_async(run_phase6(context, user_claim))

        # ── Phase 7: Reasoning Engine ─────────────────────────────────
        _run_async(_update_progress(job_id, 7, 75))
        context = _run_async(run_phase7(context))

        # ── Phase 8: Risk Scoring ─────────────────────────────────────
        _run_async(_update_progress(job_id, 8, 88))
        context = _run_async(run_phase8(context))

        # ── Phase 9: Explanation + Persistence ────────────────────────
        _run_async(_update_progress(job_id, 9, 95))
        _run_async(run_phase9(context))

        logger.info("pipeline_complete", job_id=job_id, verdict=context.get("verdict"))
        return {"status": "completed", "verdict": context.get("verdict")}

    except Exception as exc:
        logger.error("pipeline_error", job_id=job_id, error=str(exc), exc_info=True)
        _run_async(_fail_job(job_id, str(exc)))
        raise self.retry(exc=exc)
