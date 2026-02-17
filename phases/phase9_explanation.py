"""
Phase 9 — Evidence Explanation Generator
Produces a human-readable verdict with cited evidence.
Persists the final VerificationResult to PostgreSQL permanently.
"""

from datetime import datetime
import structlog
from database.session import get_db_session
from database.models import (
    VerificationResult, VerificationJob, JobStatusEnum,
    VerdictEnum, ImageIdentity,
)

logger = structlog.get_logger()


def _build_explanation(context: dict) -> str:
    """Build a natural-language explanation from triggered reasoning factors."""
    factors  = context.get("reasoning_factors", [])
    real     = context.get("real_context", {})
    claim    = context.get("claim_context", {})
    verdict  = context.get("verdict", "UNVERIFIED")
    manip    = context.get("manipulation_signals", {})

    triggered = [f for f in factors if f.get("triggered")]
    parts = []

    for factor in triggered:
        name = factor["name"]

        if name == "temporal_recycling":
            e_date  = (real.get("earliest_date") or "")[:10] or "an earlier date"
            e_loc   = real.get("dominant_location") or "an unrelated location"
            e_event = real.get("dominant_event") or "an earlier event"
            c_date  = (claim.get("claimed_date") or "")[:10] or "recently"
            c_events = ", ".join(claim.get("claimed_event", [])) or "a recent event"
            src_url  = real.get("earliest_source_url", "")
            parts.append(
                f"This image first appeared on {e_date} in the context of "
                f"'{e_event}' in {e_loc}. "
                f"It is being circulated as documentation of '{c_events}' around {c_date}, "
                f"making it a recycled image falsely representing a past event as a current one."
                + (f" Earliest source: {src_url}" if src_url else "")
            )

        elif name == "location_mismatch":
            real_loc   = real.get("dominant_location") or "a different location"
            claim_locs = ", ".join(claim.get("claimed_location", [])) or "the claimed location"
            n_sources  = real.get("supporting_source_count", 0)
            parts.append(
                f"{n_sources} credible source(s) confirm this image is from {real_loc}, "
                f"not from {claim_locs} as claimed."
            )

        elif name == "event_mismatch":
            real_event   = real.get("dominant_event", "a different event")
            claim_events = ", ".join(claim.get("claimed_event", [])) or "the claimed event"
            parts.append(
                f"Verified sources associate this image with '{real_event}', "
                f"but it is being presented as '{claim_events}'."
            )

        elif name == "future_claim":
            parts.append(
                f"The claimed date predates the image's first known appearance online, "
                f"which is inconsistent with the claim's narrative."
            )

        elif name == "ai_generated":
            ai_pct = manip.get("ai_generated_probability", 0)
            parts.append(
                f"This image is highly likely to be AI-generated "
                f"(detection confidence: {ai_pct:.0%}). "
                f"No authentic camera EXIF metadata was found. "
                f"Multiple AI-detection services independently flagged this image."
            )

        elif name == "possible_ai_generated":
            ai_pct = manip.get("ai_generated_probability", 0)
            parts.append(
                f"This image may be AI-generated (probability: {ai_pct:.0%}). "
                f"Further verification is recommended."
            )

        elif name == "manipulation_detected":
            ela = manip.get("ela_anomaly_score", 0)
            parts.append(
                f"Digital manipulation was detected. "
                f"Error Level Analysis found inconsistent JPEG compression patterns "
                f"(anomaly score: {ela:.2f}), indicating post-capture editing."
            )

        elif name == "editing_software_detected":
            sw = context.get("exif_data", {}).get("software", "image editing software")
            parts.append(
                f"EXIF metadata reveals this image was processed with {sw}, "
                f"suggesting it may have been altered from its original form."
            )

        elif name == "no_credible_sources":
            n = len(context.get("valid_evidence", []))
            parts.append(
                f"Despite searching {n} source(s), no credible independent outlets "
                f"could be found to verify or refute this image and its claim. "
                f"The content remains unverified."
            )

    # Fallback when no factors triggered
    if not parts:
        n = real.get("supporting_source_count", 0)
        if verdict == "TRUE":
            parts.append(
                f"Based on {n} corroborating source(s), this image appears consistent "
                f"with the provided claim. No temporal, geographic, or manipulation "
                f"anomalies were detected."
            )
        else:
            parts.append(
                f"Analysis of {n} source(s) was inconclusive. "
                f"The image could not be definitively verified or refuted with available evidence."
            )

    return " ".join(parts)


async def run_phase9(context: dict):
    job_id  = context["job_id"]
    verdict = context["verdict"]
    logger.info("phase9_start", job_id=job_id, verdict=verdict)

    explanation = _build_explanation(context)

    # Curate top evidence sources (credible, valid, with URLs)
    curated = sorted(
        [e for e in context.get("valid_evidence", [])
         if e.get("credibility_score", 0) > 0.35 and e.get("url")],
        key=lambda x: x.get("credibility_score", 0),
        reverse=True,
    )[:15]

    evidence_sources = [
        {
            "url": e["url"],
            "title": e.get("title", ""),
            "date": e.get("normalized_date"),
            "credibility": e.get("credibility_score"),
            "source_type": e.get("source_type"),
            "provider": e.get("provider"),
        }
        for e in curated
    ]

    async with get_db_session() as db:
        # Persist VerificationResult
        result = VerificationResult(
            image_identity_id=context.get("identity_id"),
            verdict=VerdictEnum(verdict),
            confidence_score=context["confidence_score"],
            explanation=explanation,
            reasoning_factors=context.get("reasoning_factors", []),
            evidence_sources=evidence_sources,
            reconstructed_real_context=context.get("real_context", {}),
            extracted_claim_context=context.get("claim_context", {}),
            risk_breakdown=context.get("risk_breakdown", {}),
        )
        db.add(result)
        await db.flush()  # get result.id before commit

        # Mark job COMPLETED
        job = await db.get(VerificationJob, job_id)
        if job:
            job.status     = JobStatusEnum.COMPLETED
            job.result_id  = result.id
            job.completed_at = datetime.utcnow()
            job.phase_progress = {
                "current_phase": 9,
                "pct": 100,
                "phases_completed": list(range(1, 10)),
            }

        # Cache canonical result on ImageIdentity for instant future lookups
        if context.get("identity_id"):
            identity = await db.get(ImageIdentity, context["identity_id"])
            if identity:
                identity.canonical_result_id = result.id

        await db.commit()

    logger.info("phase9_complete", job_id=job_id, verdict=verdict,
                confidence=context["confidence_score"],
                explanation_length=len(explanation))
