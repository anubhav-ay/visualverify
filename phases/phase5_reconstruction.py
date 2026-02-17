"""
Phase 5 — Reality Reconstruction Engine
Determines the true historical context: when, where, and what this image actually shows.
"""

from collections import Counter
import structlog

logger = structlog.get_logger()


def _weighted_majority(items_with_weights: list) -> str:
    """Return the item with the highest cumulative weight."""
    if not items_with_weights:
        return ""
    scores: dict[str, float] = {}
    for item, weight in items_with_weights:
        key = item.lower().strip()
        scores[key] = scores.get(key, 0.0) + weight
    if not scores:
        return ""
    best = max(scores, key=scores.get)
    return best


def _vote_confidence(dominant: str, all_votes: list) -> float:
    """Fraction of weighted votes going to dominant choice."""
    if not all_votes or not dominant:
        return 0.0
    total_w = sum(w for _, w in all_votes)
    if total_w == 0:
        return 0.0
    dominant_w = sum(w for item, w in all_votes if item.lower().strip() == dominant)
    return min(0.95, dominant_w / total_w)


async def run_phase5(context: dict) -> dict:
    evidence = context.get("valid_evidence", [])
    job_id = context["job_id"]
    logger.info("phase5_start", job_id=job_id, evidence_count=len(evidence))

    # ── 1. Earliest Occurrence ─────────────────────────────────────────
    dated = [e for e in evidence if e.get("normalized_date")]
    dated.sort(key=lambda x: x["normalized_date"])

    earliest_date = dated[0]["normalized_date"] if dated else None
    earliest_source = dated[0] if dated else None

    # ── 2. Dominant Location ───────────────────────────────────────────
    location_votes = []
    for e in evidence:
        locs = e.get("entities", {}).get("locations", [])
        cred = e.get("credibility_score", 0.3)
        vis  = e.get("visual_similarity") or 0.5
        weight = cred * vis
        for loc in locs:
            location_votes.append((loc, weight))

    # EXIF GPS is authoritative — overrides all text-based signals
    exif = context.get("exif_data", {})
    gps_lat = exif.get("gps_lat", "").strip()
    gps_lon = exif.get("gps_lon", "").strip()
    gps_override = bool(gps_lat and gps_lon and gps_lat != "[]" and gps_lon != "[]")

    if gps_override:
        dominant_location = f"{gps_lat} {exif.get('gps_lat_ref','')}, {gps_lon} {exif.get('gps_lon_ref','')}".strip()
        location_confidence = 0.98
    else:
        dominant_location = _weighted_majority(location_votes)
        location_confidence = _vote_confidence(dominant_location, location_votes)

    # ── 3. Dominant Event Narrative ────────────────────────────────────
    event_votes = []
    for e in evidence:
        evts = e.get("entities", {}).get("events", [])
        cred = e.get("credibility_score", 0.3)
        for evt in evts:
            event_votes.append((evt, cred))
    dominant_event = _weighted_majority(event_votes)

    # ── 4. Entity Clusters ─────────────────────────────────────────────
    all_locs   = [loc for e in evidence for loc in e.get("entities", {}).get("locations", [])]
    all_events = [evt for e in evidence for evt in e.get("entities", {}).get("events", [])]
    all_persons = [p for e in evidence for p in e.get("entities", {}).get("persons", [])]

    entity_clusters = {
        "top_locations": [x for x, _ in Counter(all_locs).most_common(6)],
        "top_events":    [x for x, _ in Counter(all_events).most_common(5)],
        "top_persons":   [x for x, _ in Counter(all_persons).most_common(5)],
    }

    real_context = {
        "earliest_date": earliest_date,
        "earliest_source_url": earliest_source.get("url") if earliest_source else None,
        "earliest_source_title": earliest_source.get("title") if earliest_source else None,
        "earliest_source_credibility": earliest_source.get("credibility_score") if earliest_source else None,
        "dominant_location": dominant_location,
        "location_confidence": round(location_confidence, 3),
        "dominant_event": dominant_event,
        "entity_clusters": entity_clusters,
        "supporting_source_count": len(dated),
        "total_evidence_count": len(evidence),
        "gps_override": gps_override,
    }

    logger.info("phase5_complete", job_id=job_id,
                earliest=earliest_date, location=dominant_location, event=dominant_event)

    return {**context, "real_context": real_context}
