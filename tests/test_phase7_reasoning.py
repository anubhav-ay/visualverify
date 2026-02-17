"""
Tests for Phase 7 — Reasoning Engine
Each test is independent — no DB or external APIs required.
"""

import pytest
from phases.phase7_reasoning import run_phase7


def _make_context(
    earliest_date=None,
    claimed_date=None,
    real_locs=None,
    claim_locs=None,
    real_event="",
    claim_events=None,
    ai_score=0.0,
    ela_score=0.0,
    software="",
    evidence=None,
):
    return {
        "job_id": "test-job",
        "real_context": {
            "earliest_date": earliest_date,
            "dominant_location": (real_locs or [""])[0] if real_locs else "",
            "dominant_event": real_event,
            "location_confidence": 0.85,
            "supporting_source_count": 8,
            "entity_clusters": {
                "top_locations": real_locs or [],
                "top_events": [real_event] if real_event else [],
            },
        },
        "claim_context": {
            "claimed_date": claimed_date,
            "claimed_location": claim_locs or [],
            "claimed_event": claim_events or [],
        },
        "manipulation_signals": {
            "ai_generated_probability": ai_score,
            "ela_anomaly_score": ela_score,
        },
        "exif_data": {"software": software},
        "valid_evidence": evidence or [{"credibility_score": 0.90, "visual_similarity": 0.85}],
    }


@pytest.mark.asyncio
async def test_recycled_image_detected():
    """Image from 2017 shared as 2024 event → RECYCLED signal."""
    ctx = _make_context(
        earliest_date="2017-07-15T00:00:00",
        claimed_date="2024-02-08T00:00:00",
        real_locs=["Bangladesh", "Sylhet"],
        claim_locs=["Turkey", "Kahramanmaras"],
        real_event="flood",
        claim_events=["earthquake"],
    )
    result = await run_phase7(ctx)
    signals = [f["verdict_signal"] for f in result["reasoning_factors"] if f["triggered"]]
    assert "RECYCLED" in signals


@pytest.mark.asyncio
async def test_location_mismatch_detected():
    """Real location Bangladesh vs claimed Turkey → FALSE signal."""
    ctx = _make_context(
        real_locs=["Bangladesh"],
        claim_locs=["Turkey"],
        real_event="flood",
        claim_events=["flood"],  # same event, different location
    )
    result = await run_phase7(ctx)
    signals = [f["verdict_signal"] for f in result["reasoning_factors"] if f["triggered"]]
    assert "FALSE" in signals


@pytest.mark.asyncio
async def test_event_mismatch_detected():
    """Same location, wrong event → MISLEADING signal."""
    ctx = _make_context(
        real_locs=["Syria"],
        claim_locs=["Syria"],
        real_event="war",
        claim_events=["earthquake"],
    )
    result = await run_phase7(ctx)
    signals = [f["verdict_signal"] for f in result["reasoning_factors"] if f["triggered"]]
    assert "MISLEADING" in signals


@pytest.mark.asyncio
async def test_ai_generated_detected():
    """High AI score → AI_GENERATED signal."""
    ctx = _make_context(ai_score=0.93)
    result = await run_phase7(ctx)
    signals = [f["verdict_signal"] for f in result["reasoning_factors"] if f["triggered"]]
    assert "AI_GENERATED" in signals


@pytest.mark.asyncio
async def test_manipulation_detected():
    """High ELA score → ALTERED signal."""
    ctx = _make_context(ela_score=0.82)
    result = await run_phase7(ctx)
    signals = [f["verdict_signal"] for f in result["reasoning_factors"] if f["triggered"]]
    assert "ALTERED" in signals


@pytest.mark.asyncio
async def test_photoshop_exif_detected():
    """Photoshop in EXIF → ALTERED signal."""
    ctx = _make_context(software="Adobe Photoshop CC 2023")
    result = await run_phase7(ctx)
    signals = [f["verdict_signal"] for f in result["reasoning_factors"] if f["triggered"]]
    assert "ALTERED" in signals


@pytest.mark.asyncio
async def test_no_credible_sources_unverified():
    """No credible sources and no other signals → UNVERIFIED."""
    ctx = _make_context(evidence=[{"credibility_score": 0.20}])
    result = await run_phase7(ctx)
    signals = [f["verdict_signal"] for f in result["reasoning_factors"] if f["triggered"]]
    assert "UNVERIFIED" in signals


@pytest.mark.asyncio
async def test_consistent_image_no_factors():
    """Image and claim agree on location, event, date → no factors triggered."""
    ctx = _make_context(
        earliest_date="2024-01-10T00:00:00",
        claimed_date="2024-01-12T00:00:00",   # only 2 days gap
        real_locs=["Turkey"],
        claim_locs=["Turkey"],
        real_event="earthquake",
        claim_events=["earthquake"],
        ai_score=0.02,
        ela_score=0.05,
    )
    result = await run_phase7(ctx)
    triggered = [f for f in result["reasoning_factors"] if f["triggered"]]
    assert len(triggered) == 0


@pytest.mark.asyncio
async def test_temporal_confidence_scales_with_delta():
    """Older recycled images have higher confidence scores."""
    ctx_old = _make_context(
        earliest_date="2012-01-01T00:00:00",
        claimed_date="2024-01-01T00:00:00",
    )
    ctx_recent = _make_context(
        earliest_date="2024-01-01T00:00:00",
        claimed_date="2024-03-01T00:00:00",  # only 60 days
    )
    result_old    = await run_phase7(ctx_old)
    result_recent = await run_phase7(ctx_recent)

    old_conf = next(
        (f["confidence"] for f in result_old["reasoning_factors"]
         if f["name"] == "temporal_recycling" and f["triggered"]), 0
    )
    recent_conf = next(
        (f["confidence"] for f in result_recent["reasoning_factors"]
         if f["name"] == "temporal_recycling" and f["triggered"]), 0
    )
    assert old_conf > recent_conf
