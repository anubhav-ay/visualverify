"""
Phase 7 — Reasoning Engine
Pure deterministic logic. Zero ML classification.
Compares REAL_WORLD_CONTEXT vs CLAIM_CONTEXT to produce verdict signals.
"""

from dataclasses import dataclass, asdict
from datetime import datetime
from typing import List
import structlog

logger = structlog.get_logger()


@dataclass
class ReasoningFactor:
    name: str
    triggered: bool
    confidence: float   # 0.0 – 1.0
    evidence: str
    verdict_signal: str  # RECYCLED | FALSE | MISLEADING | ALTERED | AI_GENERATED | UNVERIFIED


def _parse_dt(s) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "").split("+")[0])
    except Exception:
        return None


def _locations_overlap(real_locs: list, claim_locs: list) -> bool:
    """True if any real location appears in any claimed location (or vice versa)."""
    if not real_locs or not claim_locs:
        return True  # insufficient data — don't flag
    real_set  = {l.lower().strip() for l in real_locs if l}
    claim_set = {l.lower().strip() for l in claim_locs if l}
    # Check word-level overlap (e.g. "Bangladesh" in "Sylhet, Bangladesh")
    for r in real_set:
        for c in claim_set:
            if r in c or c in r:
                return True
    return False


def _events_overlap(real_event: str, claim_events: list) -> bool:
    """True if the real event concept appears in any claimed event."""
    if not real_event or not claim_events:
        return True
    real_lower = real_event.lower().strip()
    for ce in claim_events:
        ce_lower = ce.lower().strip()
        if real_lower in ce_lower or ce_lower in real_lower:
            return True
    return False


async def run_phase7(context: dict) -> dict:
    real  = context.get("real_context", {})
    claim = context.get("claim_context", {})
    manip = context.get("manipulation_signals", {})
    evidence = context.get("valid_evidence", [])
    job_id = context["job_id"]

    logger.info("phase7_start", job_id=job_id)
    factors: List[ReasoningFactor] = []

    # ── RULE 1: TEMPORAL RECYCLING ─────────────────────────────────────
    # Earliest known appearance predates claimed date by > 30 days
    earliest = _parse_dt(real.get("earliest_date"))
    claimed_dt = _parse_dt(claim.get("claimed_date"))

    if earliest and claimed_dt:
        delta = claimed_dt - earliest
        if delta.days > 30:
            # Confidence scales with how much older the image is (caps at 0.99)
            conf = min(0.99, 0.5 + (delta.days / 365.0) * 0.49)
            source_url = real.get("earliest_source_url", "unknown source")
            factors.append(ReasoningFactor(
                name="temporal_recycling",
                triggered=True,
                confidence=round(conf, 3),
                evidence=(
                    f"Image first appeared {earliest.strftime('%Y-%m-%d')} "
                    f"({delta.days} days before the claimed date of "
                    f"{claimed_dt.strftime('%Y-%m-%d')}). "
                    f"Earliest source: {source_url}"
                ),
                verdict_signal="RECYCLED",
            ))
        elif delta.days < -30:
            # Claimed date is BEFORE the image's earliest known appearance — suspicious
            factors.append(ReasoningFactor(
                name="future_claim",
                triggered=True,
                confidence=0.6,
                evidence=(
                    f"Claimed date {claimed_dt.strftime('%Y-%m-%d')} is "
                    f"{abs(delta.days)} days before first known appearance on "
                    f"{earliest.strftime('%Y-%m-%d')}."
                ),
                verdict_signal="MISLEADING",
            ))

    # ── RULE 2: LOCATION MISMATCH ──────────────────────────────────────
    real_locs = real.get("entity_clusters", {}).get("top_locations", [])
    if real.get("dominant_location"):
        real_locs = [real["dominant_location"]] + real_locs
    claim_locs = claim.get("claimed_location", [])

    if real_locs and claim_locs and not _locations_overlap(real_locs, claim_locs):
        loc_conf = real.get("location_confidence", 0.65)
        factors.append(ReasoningFactor(
            name="location_mismatch",
            triggered=True,
            confidence=round(loc_conf, 3),
            evidence=(
                f"Evidence ({real.get('supporting_source_count', 0)} sources) places "
                f"this image in: {real_locs[:3]}. "
                f"Claim asserts: {claim_locs}."
            ),
            verdict_signal="FALSE",
        ))

    # ── RULE 3: EVENT MISMATCH ─────────────────────────────────────────
    real_event  = real.get("dominant_event", "")
    claim_events = claim.get("claimed_event", [])

    if real_event and claim_events and not _events_overlap(real_event, claim_events):
        factors.append(ReasoningFactor(
            name="event_mismatch",
            triggered=True,
            confidence=0.72,
            evidence=(
                f"Evidence associates this image with '{real_event}'. "
                f"Claim describes: {', '.join(claim_events)}."
            ),
            verdict_signal="MISLEADING",
        ))

    # ── RULE 4: AI-GENERATED IMAGE ─────────────────────────────────────
    ai_score = manip.get("ai_generated_probability", 0)
    if ai_score > 0.85:
        factors.append(ReasoningFactor(
            name="ai_generated",
            triggered=True,
            confidence=round(float(ai_score), 3),
            evidence=(
                f"AI detection API reports {ai_score:.1%} probability of synthetic "
                f"generation. No authentic camera EXIF metadata found."
            ),
            verdict_signal="AI_GENERATED",
        ))
    elif ai_score > 0.60:
        factors.append(ReasoningFactor(
            name="possible_ai_generated",
            triggered=True,
            confidence=round(float(ai_score), 3),
            evidence=(
                f"AI detection reports moderate AI-generation probability: {ai_score:.1%}. "
                f"Requires additional verification."
            ),
            verdict_signal="MISLEADING",
        ))

    # ── RULE 5: IMAGE MANIPULATION (Error Level Analysis) ──────────────
    ela_score = manip.get("ela_anomaly_score", 0)
    if ela_score > 0.70:
        factors.append(ReasoningFactor(
            name="manipulation_detected",
            triggered=True,
            confidence=round(float(ela_score), 3),
            evidence=(
                f"Error Level Analysis score: {ela_score:.2f}. "
                f"Inconsistent JPEG compression detected, indicating digital editing."
            ),
            verdict_signal="ALTERED",
        ))

    # ── RULE 6: EXIF SOFTWARE TRACE ────────────────────────────────────
    software = context.get("exif_data", {}).get("software", "").lower()
    if any(kw in software for kw in ["photoshop", "gimp", "lightroom", "affinity"]):
        factors.append(ReasoningFactor(
            name="editing_software_detected",
            triggered=True,
            confidence=0.65,
            evidence=(
                f"EXIF software tag reveals post-processing: '{software}'. "
                f"Image may have been edited after original capture."
            ),
            verdict_signal="ALTERED",
        ))

    # ── RULE 7: NO CREDIBLE CORROBORATION ──────────────────────────────
    credible = [e for e in evidence if e.get("credibility_score", 0) > 0.7]
    if not credible and not factors:
        factors.append(ReasoningFactor(
            name="no_credible_sources",
            triggered=True,
            confidence=0.50,
            evidence=(
                f"Searched {len(evidence)} source(s) but none from credible outlets "
                f"could corroborate this image or claim."
            ),
            verdict_signal="UNVERIFIED",
        ))

    logger.info("phase7_complete", job_id=job_id,
                triggered=[f.name for f in factors if f.triggered])

    return {**context, "reasoning_factors": [asdict(f) for f in factors]}
