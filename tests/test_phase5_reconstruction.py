"""
Tests for Phase 5 — Reality Reconstruction Engine
"""

import pytest
from phases.phase5_reconstruction import run_phase5, _weighted_majority, _vote_confidence


def test_weighted_majority_basic():
    votes = [("Bangladesh", 0.9), ("Bangladesh", 0.8), ("Turkey", 0.2)]
    assert _weighted_majority(votes) == "bangladesh"


def test_weighted_majority_empty():
    assert _weighted_majority([]) == ""


def test_vote_confidence_high():
    votes = [("Bangladesh", 0.9), ("Bangladesh", 0.8), ("Turkey", 0.1)]
    conf = _vote_confidence("bangladesh", votes)
    assert conf > 0.8


def test_vote_confidence_tied():
    votes = [("Bangladesh", 0.5), ("Turkey", 0.5)]
    conf = _vote_confidence("bangladesh", votes)
    assert abs(conf - 0.5) < 0.1


@pytest.mark.asyncio
async def test_earliest_date_correctly_identified():
    ctx = {
        "job_id": "test",
        "exif_data": {},
        "valid_evidence": [
            {
                "normalized_date": "2020-06-15T00:00:00",
                "url": "https://bbc.com/a",
                "title": "Article A",
                "credibility_score": 0.93,
                "visual_similarity": 0.9,
                "entities": {"locations": ["India"], "events": ["flood"]},
            },
            {
                "normalized_date": "2017-03-10T00:00:00",
                "url": "https://reuters.com/b",
                "title": "Article B",
                "credibility_score": 0.97,
                "visual_similarity": 0.95,
                "entities": {"locations": ["India", "Chennai"], "events": ["flood"]},
            },
            {
                "normalized_date": "2022-11-01T00:00:00",
                "url": "https://guardian.com/c",
                "title": "Article C",
                "credibility_score": 0.90,
                "visual_similarity": 0.85,
                "entities": {"locations": ["India"], "events": ["rain"]},
            },
        ],
    }
    result = await run_phase5(ctx)
    rc = result["real_context"]
    assert rc["earliest_date"] == "2017-03-10T00:00:00"
    assert rc["earliest_source_url"] == "https://reuters.com/b"
    assert rc["supporting_source_count"] == 3


@pytest.mark.asyncio
async def test_dominant_location_from_weighted_votes():
    ctx = {
        "job_id": "test",
        "exif_data": {},
        "valid_evidence": [
            {"normalized_date": None, "entities": {"locations": ["Bangladesh"], "events": ["flood"]},
             "credibility_score": 0.95, "visual_similarity": 0.9, "url": "u1", "title": "t1"},
            {"normalized_date": None, "entities": {"locations": ["Bangladesh"], "events": ["flood"]},
             "credibility_score": 0.90, "visual_similarity": 0.85, "url": "u2", "title": "t2"},
            {"normalized_date": None, "entities": {"locations": ["Turkey"], "events": []},
             "credibility_score": 0.30, "visual_similarity": 0.3, "url": "u3", "title": "t3"},
        ],
    }
    result = await run_phase5(ctx)
    assert "bangladesh" in result["real_context"]["dominant_location"].lower()


@pytest.mark.asyncio
async def test_no_evidence_returns_empty_context():
    ctx = {"job_id": "test", "exif_data": {}, "valid_evidence": []}
    result = await run_phase5(ctx)
    rc = result["real_context"]
    assert rc["earliest_date"] is None
    assert rc["supporting_source_count"] == 0
