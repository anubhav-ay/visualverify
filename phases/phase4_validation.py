"""
Phase 4 — Evidence Validation Layer
Cleans, deduplicates, normalizes dates, scores credibility, extracts entities.
"""

import re
import structlog
import dateparser
import httpx
from urllib.parse import urlparse
from sqlalchemy import select

from database.session import get_db_session
from database.models import EvidenceSource
from services.domain_credibility import get_domain_credibility

logger = structlog.get_logger()

THUMBNAIL_PATTERNS = [
    "/thumb/", "/thumbnail/", "_thumb.", "t.co/",
    "pbs.twimg.com", "/avatars/", "/icons/",
    "static.xx.fbcdn", "profile_images",
]
JUNK_EXTENSIONS = (".gif", ".ico", ".svg", ".bmp", ".webp")
JUNK_DOMAINS = {"bit.ly", "tinyurl.com", "goo.gl", "ow.ly"}

EVENT_KEYWORDS = [
    "flood", "earthquake", "fire", "protest", "war", "explosion",
    "hurricane", "tsunami", "election", "attack", "crash", "riot",
    "massacre", "bombing", "shooting", "pandemic", "drought",
    "volcano", "landslide", "cyclone", "tornado", "famine",
    "strike", "coup", "invasion", "genocide", "accident",
]


def _is_thumbnail(url: str) -> bool:
    url_lower = url.lower()
    return any(p in url_lower for p in THUMBNAIL_PATTERNS) or \
           any(url_lower.endswith(e) for e in JUNK_EXTENSIONS)


def _normalize_url(url: str) -> str:
    try:
        p = urlparse(url)
        return f"{p.scheme}://{p.netloc}{p.path}".rstrip("/").lower()
    except Exception:
        return url.lower()


def _is_junk_domain(url: str) -> bool:
    try:
        domain = urlparse(url).netloc.lower().replace("www.", "")
        return domain in JUNK_DOMAINS
    except Exception:
        return False


def _extract_entities(text: str) -> dict:
    """
    Keyword-based entity extraction.
    For production, replace with spaCy en_core_web_lg NER.
    """
    if not text:
        return {"locations": [], "events": [], "persons": []}

    events = [kw for kw in EVENT_KEYWORDS if kw in text.lower()]

    # Capitalized noun clusters → candidate locations / person names
    caps = re.findall(r'\b[A-Z][a-z]+(?: [A-Z][a-z]+)*\b', text)
    # Filter out common English words and short terms
    stopwords = {"The", "This", "That", "These", "Those", "When", "Where",
                 "What", "How", "Why", "Image", "Photo", "Video", "People"}
    locs = [c for c in caps if c not in stopwords and len(c) > 3]

    return {
        "locations": list(dict.fromkeys(locs))[:8],   # preserve order, deduplicate
        "events": list(dict.fromkeys(events))[:6],
        "persons": [],
    }


def _normalize_date(raw_date: str):
    if not raw_date or not str(raw_date).strip():
        return None
    try:
        parsed = dateparser.parse(
            str(raw_date),
            settings={
                "RETURN_AS_TIMEZONE_AWARE": False,
                "PREFER_DAY_OF_MONTH": "first",
                "PREFER_LOCALE_DATE_ORDER": "MDY",
            }
        )
        return parsed
    except Exception:
        return None


async def run_phase4(context: dict) -> dict:
    raw_evidence = context.get("raw_evidence", [])
    job_id = context["job_id"]
    logger.info("phase4_start", job_id=job_id, raw_count=len(raw_evidence))

    seen_urls = set()
    valid_evidence = []

    for item in raw_evidence:
        url = item.get("url", "").strip()
        if not url:
            continue

        norm_url = _normalize_url(url)
        if norm_url in seen_urls:
            continue
        seen_urls.add(norm_url)

        # Filter junk
        if _is_thumbnail(url) or _is_junk_domain(url):
            continue

        # Normalize date
        normalized_date = _normalize_date(item.get("publish_date"))

        # Source credibility
        credibility = get_domain_credibility(url)

        # Entity extraction from title + snippet
        text = f"{item.get('title', '')} {item.get('snippet', '')}"
        entities = _extract_entities(text)

        validated = {
            **item,
            "normalized_date": normalized_date.isoformat() if normalized_date else None,
            "credibility_score": credibility,
            "entities": entities,
            "is_valid": True,
        }
        valid_evidence.append(validated)

    # Update DB records with enriched data
    async with get_db_session() as db:
        db_rows = (await db.execute(
            select(EvidenceSource).where(EvidenceSource.job_id == job_id)
        )).scalars().all()

        url_map = {r.url: r for r in db_rows}
        for item in valid_evidence:
            row = url_map.get(item["url"])
            if row:
                if item.get("normalized_date"):
                    try:
                        row.normalized_date = _normalize_date(item["normalized_date"])
                    except Exception:
                        pass
                row.credibility_score = item["credibility_score"]
                row.entities = item["entities"]
                row.is_valid = True
        await db.commit()

    logger.info("phase4_complete", job_id=job_id,
                valid=len(valid_evidence), dropped=len(raw_evidence) - len(valid_evidence))

    return {**context, "valid_evidence": valid_evidence}
