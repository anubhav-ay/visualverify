"""
Phase 8 — Risk Score Calculation
Weighted multi-factor scoring → credibility score + final verdict.
"""

import structlog

logger = structlog.get_logger()

# Weights must sum to 1.0
WEIGHTS = {
    "temporal":           0.30,
    "semantic":           0.25,
    "source_reliability": 0.20,
    "visual_similarity":  0.10,
    "manipulation":       0.10,
    "source_count":       0.05,
}

# Verdict priority (higher in list = takes precedence when multiple signals fire)
VERDICT_PRIORITY = [
    "AI_GENERATED",
    "ALTERED",
    "RECYCLED",
    "FALSE",
    "MISLEADING",
    "UNVERIFIED",
]


async def run_phase8(context: dict) -> dict:
    factors  = context.get("reasoning_factors", [])
    evidence = context.get("valid_evidence", [])
    real     = context.get("real_context", {})
    manip    = context.get("manipulation_signals", {})
    job_id   = context["job_id"]

    logger.info("phase8_start", job_id=job_id)

    # ── Individual Risk Scores (0 = no risk, 1 = maximum risk) ─────────

    # Temporal: pull confidence from recycling factor
    temporal_risk = next(
        (f["confidence"] for f in factors
         if f["name"] == "temporal_recycling" and f.get("triggered")),
        0.0,
    )

    # Semantic: max of location + event mismatch confidences
    semantic_risk = max(
        (f["confidence"] for f in factors
         if f["name"] in ("location_mismatch", "event_mismatch", "future_claim")
         and f.get("triggered")),
        default=0.0,
    )

    # Source reliability: inverse of average credibility
    cred_scores = [
        e.get("credibility_score", 0.35)
        for e in evidence if e.get("credibility_score") is not None
    ]
    avg_cred = sum(cred_scores) / len(cred_scores) if cred_scores else 0.35
    source_reliability_risk = 1.0 - avg_cred

    # Visual: how dissimilar are reverse-search results
    vis_scores = [
        e.get("visual_similarity", 0)
        for e in evidence if e.get("visual_similarity") is not None
    ]
    best_visual = max(vis_scores) if vis_scores else 0.0
    visual_risk = 1.0 - best_visual

    # Manipulation: max of AI detection + ELA
    manipulation_risk = max(
        float(manip.get("ai_generated_probability", 0)),
        float(manip.get("ela_anomaly_score", 0)),
    )

    # Source count: fewer corroborating sources = higher risk
    n_sources = real.get("supporting_source_count", 0)
    source_count_risk = max(0.0, 1.0 - (n_sources / 10.0))

    # ── Composite Risk Score ────────────────────────────────────────────
    composite_risk = (
        WEIGHTS["temporal"]           * temporal_risk +
        WEIGHTS["semantic"]           * semantic_risk +
        WEIGHTS["source_reliability"] * source_reliability_risk +
        WEIGHTS["visual_similarity"]  * visual_risk +
        WEIGHTS["manipulation"]       * manipulation_risk +
        WEIGHTS["source_count"]       * source_count_risk
    )
    composite_risk = round(min(1.0, max(0.0, composite_risk)), 4)
    confidence_score = round(1.0 - composite_risk, 4)

    # ── Verdict Assignment (priority cascade) ───────────────────────────
    triggered_signals = [
        f["verdict_signal"] for f in factors if f.get("triggered")
    ]

    verdict = "UNVERIFIED"
    for priority_verdict in VERDICT_PRIORITY:
        if priority_verdict in triggered_signals:
            verdict = priority_verdict
            break
    if not triggered_signals:
        if composite_risk < 0.20:
            verdict = "TRUE"
        else:
            verdict = "UNVERIFIED"

    risk_breakdown = {
        "temporal_risk":           round(temporal_risk, 4),
        "semantic_risk":           round(semantic_risk, 4),
        "source_reliability_risk": round(source_reliability_risk, 4),
        "visual_similarity_risk":  round(visual_risk, 4),
        "manipulation_risk":       round(manipulation_risk, 4),
        "source_count_risk":       round(source_count_risk, 4),
        "composite_risk":          composite_risk,
        "weights_used":            WEIGHTS,
    }

    logger.info("phase8_complete", job_id=job_id, verdict=verdict,
                confidence=confidence_score, composite_risk=composite_risk)

    return {
        **context,
        "verdict": verdict,
        "confidence_score": confidence_score,
        "risk_breakdown": risk_breakdown,
    }
