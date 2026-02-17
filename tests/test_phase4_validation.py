"""
Tests for Phase 4 — Evidence Validation Layer
Tests deduplication, thumbnail filtering, date normalization, credibility scoring.
"""

import pytest
from unittest.mock import AsyncMock, patch
from phases.phase4_validation import (
    _is_thumbnail,
    _normalize_url,
    _is_junk_domain,
    _extract_entities,
    _normalize_date,
)


def test_thumbnail_detection():
    assert _is_thumbnail("https://example.com/thumb/image.jpg") is True
    assert _is_thumbnail("https://example.com/thumbnail/pic.png") is True
    assert _is_thumbnail("https://pbs.twimg.com/media/pic.jpg") is True
    assert _is_thumbnail("https://example.com/full_image.jpg") is False
    assert _is_thumbnail("https://reuters.com/article/floods") is False
    assert _is_thumbnail("https://example.com/photo.svg") is True


def test_url_normalization():
    url1 = "https://www.Reuters.com/article/Floods/"
    url2 = "https://reuters.com/article/floods"
    assert _normalize_url(url1) == _normalize_url(url2)


def test_junk_domain_detection():
    assert _is_junk_domain("https://bit.ly/3abc123") is True
    assert _is_junk_domain("https://tinyurl.com/xyz") is True
    assert _is_junk_domain("https://reuters.com/article") is False


def test_entity_extraction_events():
    text = "Devastating flood hits Bangladesh killing thousands"
    entities = _extract_entities(text)
    assert "flood" in entities["events"]


def test_entity_extraction_locations():
    text = "The earthquake struck Turkey and Syria on Monday"
    entities = _extract_entities(text)
    locs = [l.lower() for l in entities["locations"]]
    assert "turkey" in locs or "Turkey" in entities["locations"]


def test_entity_extraction_empty():
    entities = _extract_entities("")
    assert entities["locations"] == []
    assert entities["events"] == []


def test_date_normalization_iso():
    result = _normalize_date("2017-07-15T10:30:00")
    assert result is not None
    assert result.year == 2017
    assert result.month == 7
    assert result.day == 15


def test_date_normalization_human():
    result = _normalize_date("July 15, 2017")
    assert result is not None
    assert result.year == 2017


def test_date_normalization_invalid():
    result = _normalize_date("not-a-date-at-all")
    assert result is None


def test_date_normalization_empty():
    assert _normalize_date("") is None
    assert _normalize_date(None) is None
