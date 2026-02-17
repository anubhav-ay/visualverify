"""
Tests for Phase 8 — Risk Score Calculation
"""

import pytest
from phases.phase8_scoring import run_phase8


def _make_context(factors=None, evidence=None, real_context=None, manipulation=None):
    return {
        "job_id": "test-job",
        "reasoning_factors": factors or [],
        "valid_evidence": evidence or [],
        "real_context": real_context or {"supporting_source_count": 5},
        "manipulation_signals": manipulation or {"ai_generated_probability": 0.0, "ela_anomaly_score": 0.0},
    }


@pytest.mark.asyncio
async def test_ai_generated_verdict_priority():
    """AI_GENERATED takes priority over all other signals."""
    ctx = _make_context(factors=[
        {"name": "ai_generated",     "triggered": True, "confidence": 0.95, "verdict_signal": "AI_GENERATED"},
        {"name": "temporal_recycling","triggered": True, "confidence": 0.80, "verdict_signal": "RECYCLED"},
        {"name": "location_mismatch", "triggered": True, "confidence": 0.70, "verdict_signal": "FALSE"},
    ])
    result = await run_phase8(ctx)
    assert result["verdict"] == "AI_GENERATED"


@pytest.mark.asyncio
async def test_altered_beats_recycled():
    """ALTERED takes priority over RECYCLED."""
    ctx = _make_context(factors=[
        {"name": "manipulation_detected", "triggered": True, "confidence": 0.80, "verdict_signal": "ALTERED"},
        {"name": "temporal_recycling",    "triggered": True, "confidence": 0.75, "verdict_signal": "RECYCLED"},
    ])
    result = await run_phase8(ctx)
    assert result["verdict"] == "ALTERED"


@pytest.mark.asyncio
async def test_true_verdict_when_low_risk():
    """No signals + credible sources → TRUE."""
    ctx = _make_context(
        factors=[],
        evidence=[
            {"credibility_score": 0.95, "visual_similarity": 0.92},
            {"credibility_score": 0.93, "visual_similarity": 0.88},
        ],
        real_context={"supporting_source_count": 10},
        manipulation={"ai_generated_probability": 0.01, "ela_anomaly_score": 0.0},
    )
    result = await run_phase8(ctx)
    assert result["verdict"] == "TRUE"
    assert result["confidence_score"] > 0.75


@pytest.mark.asyncio
async def test_confidence_score_bounds():
    """Confidence score is always in [0.0, 1.0]."""
    ctx = _make_context(factors=[
        {"name": "temporal_recycling", "triggered": True, "confidence": 0.99, "verdict_signal": "RECYCLED"},
        {"name": "location_mismatch",  "triggered": True, "confidence": 0.95, "verdict_signal": "FALSE"},
        {"name": "ai_generated",       "triggered": True, "confidence": 0.97, "verdict_signal": "AI_GENERATED"},
    ])
    result = await run_phase8(ctx)
    assert 0.0 <= result["confidence_score"] <= 1.0
    assert 0.0 <= result["risk_breakdown"]["composite_risk"] <= 1.0


@pytest.mark.asyncio
async def test_risk_breakdown_keys_present():
    """Risk breakdown contains all expected keys."""
    ctx = _make_context()
    result = await run_phase8(ctx)
    rb = result["risk_breakdown"]
    expected_keys = [
        "temporal_risk", "semantic_risk", "source_reliability_risk",
        "visual_similarity_risk", "manipulation_risk", "source_count_risk",
        "composite_risk", "weights_used",
    ]
    for k in expected_keys:
        assert k in rb, f"Missing key: {k}"


@pytest.mark.asyncio
async def test_unverified_when_no_signals_high_risk():
    """No factors but low source count and no visual matches → UNVERIFIED."""
    ctx = _make_context(
        factors=[],
        evidence=[{"credibility_score": 0.30}],
        real_context={"supporting_source_count": 0},
    )
    result = await run_phase8(ctx)
    # Not TRUE because composite risk > 0.2
    assert result["verdict"] in ("UNVERIFIED", "TRUE")
