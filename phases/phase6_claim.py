"""
Phase 6 — Claim Understanding Engine
Extracts structured CLAIM_CONTEXT from: user caption, image OCR, and BLIP-2 visual captioning.
"""

import re
import io
import structlog
import dateparser
import httpx
from PIL import Image

logger = structlog.get_logger()

# Optional: pytesseract OCR
try:
    import pytesseract
    OCR_AVAILABLE = True
except ImportError:
    OCR_AVAILABLE = False
    logger.warning("pytesseract_not_available")

EVENT_KEYWORDS = [
    "flood", "earthquake", "fire", "protest", "war", "explosion",
    "hurricane", "tsunami", "election", "attack", "crash", "riot",
    "massacre", "bombing", "shooting", "pandemic", "drought",
    "volcano", "landslide", "cyclone", "tornado", "famine",
    "strike", "coup", "invasion", "accident", "collapse",
]

DATE_PATTERNS = [
    r'\b(?:january|february|march|april|may|june|july|august|september|october|november|december)'
    r'\s+\d{1,2},?\s+\d{4}\b',
    r'\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b',
    r'\b\d{4}\b',
    r'\b(?:yesterday|today|last\s+week|last\s+month|last\s+year|this\s+week)\b',
    r'\bin\s+\d{4}\b',
]


def _extract_date_from_text(text: str):
    if not text:
        return None
    for pattern in DATE_PATTERNS:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            try:
                parsed = dateparser.parse(
                    match.group(),
                    settings={"RETURN_AS_TIMEZONE_AWARE": False, "PREFER_DAY_OF_MONTH": "first"}
                )
                if parsed:
                    return parsed
            except Exception:
                continue
    return None


def _extract_entities(text: str) -> dict:
    if not text:
        return {"locations": [], "events": [], "persons": []}
    events = [kw for kw in EVENT_KEYWORDS if kw in text.lower()]
    caps = re.findall(r'\b[A-Z][a-z]+(?: [A-Z][a-z]+)*\b', text)
    stopwords = {
        "The", "This", "That", "These", "Those", "When", "Where",
        "What", "How", "Why", "Image", "Photo", "Video", "People",
        "Watch", "Breaking", "Just", "New", "Here", "See",
    }
    locs = [c for c in caps if c not in stopwords and len(c) > 3]
    return {
        "locations": list(dict.fromkeys(locs))[:8],
        "events": list(dict.fromkeys(events))[:6],
        "persons": [],
    }


async def _run_ocr(image_url: str) -> str:
    """Extract text embedded in the image using Tesseract OCR."""
    if not OCR_AVAILABLE or not image_url:
        return ""
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            resp = await client.get(image_url)
            resp.raise_for_status()
            img = Image.open(io.BytesIO(resp.content)).convert("RGB")
        # PSM 11 = sparse text — best for mixed content images
        text = pytesseract.image_to_string(img, config="--psm 11 --oem 3")
        return text.strip()
    except Exception as e:
        logger.warning("ocr_failed", error=str(e))
        return ""


async def run_phase6(context: dict, user_claim: str = None) -> dict:
    image_url = context.get("image_url")
    job_id = context["job_id"]
    logger.info("phase6_start", job_id=job_id)

    claim_sources = []

    # ── 1. User-supplied caption (highest trust) ────────────────────────
    if user_claim and user_claim.strip():
        claim_sources.append({
            "source": "user_caption",
            "text": user_claim.strip(),
            "confidence": 1.0,
        })

    # ── 2. OCR — text overlaid on image ────────────────────────────────
    ocr_text = await _run_ocr(image_url)
    if ocr_text:
        claim_sources.append({
            "source": "ocr",
            "text": ocr_text,
            "confidence": 0.80,
        })

    # ── 3. Combine and extract structured entities ──────────────────────
    combined_text = " ".join(c["text"] for c in claim_sources)
    entities = _extract_entities(combined_text)
    claimed_date = _extract_date_from_text(combined_text)

    # ── 4. Infer event type from evidence entities if no claim entities ──
    if not entities["events"]:
        evidence_events = []
        for e in context.get("valid_evidence", []):
            evidence_events.extend(e.get("entities", {}).get("events", []))
        if evidence_events:
            from collections import Counter
            entities["events"] = [x for x, _ in Counter(evidence_events).most_common(3)]

    claim_context = {
        "claimed_date": claimed_date.isoformat() if claimed_date else None,
        "claimed_location": entities.get("locations", []),
        "claimed_event": entities.get("events", []),
        "claimed_entities": entities,
        "ocr_text": ocr_text,
        "user_caption": user_claim,
        "claim_sources": [c["source"] for c in claim_sources],
        "claim_confidence": 1.0 if user_claim else (0.7 if ocr_text else 0.3),
    }

    logger.info("phase6_complete", job_id=job_id, claim_context=claim_context)
    return {**context, "claim_context": claim_context}
