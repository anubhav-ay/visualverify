"""
Phase 3 — Multi-Source Evidence Collection
Fires all evidence collectors in parallel. Partial failures are tolerated.
"""

import asyncio
import structlog
import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from config import get_settings
from database.session import get_db_session
from database.models import EvidenceSource

logger = structlog.get_logger()
settings = get_settings()


# ─── Individual Collectors ────────────────────────────────────────────────────

@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(min=1, max=8),
    retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
)
async def _collect_serpapi_reverse_image(image_url: str) -> list:
    """Google Lens reverse image search via SerpAPI."""
    if not settings.SERPAPI_KEY or not image_url:
        return []
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get("https://serpapi.com/search", params={
            "engine": "google_lens",
            "url": image_url,
            "api_key": settings.SERPAPI_KEY,
            "no_cache": "true",
        })
        resp.raise_for_status()
        data = resp.json()

    results = []
    for m in data.get("visual_matches", [])[:25]:
        if not m.get("link"):
            continue
        results.append({
            "source_type": "reverse_image",
            "provider": "serpapi_google_lens",
            "url": m.get("link"),
            "title": m.get("title", ""),
            "snippet": m.get("snippet", ""),
            "visual_similarity": float(m.get("similarity", 0)),
            "raw_response": {k: v for k, v in m.items() if k != "thumbnail"},
        })

    # Also grab knowledge graph info if present
    kg = data.get("knowledge_graph", {})
    if kg.get("title"):
        results.append({
            "source_type": "knowledge",
            "provider": "serpapi_kg",
            "url": kg.get("source", {}).get("link", image_url),
            "title": kg.get("title", ""),
            "snippet": kg.get("description", ""),
            "visual_similarity": 0.9,
            "raw_response": kg,
        })
    return results


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(min=1, max=8),
    retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
)
async def _collect_bing_news(query: str) -> list:
    """Bing News Search API."""
    if not settings.BING_NEWS_KEY or not query:
        return []
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(
            "https://api.bing.microsoft.com/v7.0/news/search",
            headers={"Ocp-Apim-Subscription-Key": settings.BING_NEWS_KEY},
            params={"q": query, "count": 20, "sortBy": "Date", "freshness": "Year"},
        )
        resp.raise_for_status()
        data = resp.json()

    results = []
    for article in data.get("value", []):
        results.append({
            "source_type": "news",
            "provider": "bing_news",
            "url": article.get("url", ""),
            "title": article.get("name", ""),
            "snippet": article.get("description", ""),
            "publish_date": article.get("datePublished", ""),
            "raw_response": {k: v for k, v in article.items() if k != "image"},
        })
    return results


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(min=1, max=8),
    retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
)
async def _collect_google_factcheck(query: str) -> list:
    """Google Fact Check Tools API."""
    if not settings.GOOGLE_FACTCHECK_KEY or not query:
        return []
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(
            "https://factchecktools.googleapis.com/v1alpha1/claims:search",
            params={
                "query": query[:200],
                "key": settings.GOOGLE_FACTCHECK_KEY,
                "pageSize": 10,
                "languageCode": "en",
            },
        )
        resp.raise_for_status()
        data = resp.json()

    results = []
    for claim in data.get("claims", []):
        for review in claim.get("claimReview", []):
            results.append({
                "source_type": "factcheck",
                "provider": "google_factcheck",
                "url": review.get("url", ""),
                "title": review.get("title", ""),
                "snippet": (
                    f"Claim: {claim.get('text', '')} | "
                    f"Rating: {review.get('textualRating', '')} | "
                    f"Reviewer: {review.get('publisher', {}).get('name', '')}"
                ),
                "publish_date": review.get("reviewDate", ""),
                "raw_response": review,
            })
    return results


@retry(
    stop=stop_after_attempt(2),
    wait=wait_exponential(min=1, max=5),
    retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
)
async def _collect_wayback_machine(image_url: str) -> list:
    """Wayback Machine CDX API — find earliest archive date of image URL."""
    if not image_url:
        return []
    async with httpx.AsyncClient(timeout=15) as client:
        # CDX API gives precise timestamp data
        resp = await client.get(
            "http://web.archive.org/cdx/search/cdx",
            params={
                "url": image_url,
                "output": "json",
                "limit": 1,
                "fl": "timestamp,original,statuscode",
                "filter": "statuscode:200",
                "from": "20100101",
            },
        )
        data = resp.json()

    if len(data) > 1:  # first row is header
        ts = data[1][0]  # YYYYMMDDHHMMSS
        iso_ts = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}T{ts[8:10]}:{ts[10:12]}:{ts[12:14]}"
        return [{
            "source_type": "archive",
            "provider": "wayback_machine",
            "url": f"https://web.archive.org/web/{ts}/{image_url}",
            "title": "Wayback Machine — Earliest Archive",
            "snippet": f"First archived: {iso_ts}",
            "publish_date": iso_ts,
            "raw_response": {"timestamp": ts, "original": data[1][1]},
        }]
    return []


@retry(
    stop=stop_after_attempt(2),
    wait=wait_exponential(min=1, max=5),
    retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
)
async def _collect_hive_ai_detection(image_url: str) -> list:
    """Hive Moderation API — AI-generated image detection."""
    if not settings.HIVE_API_KEY or not image_url:
        return []
    async with httpx.AsyncClient(timeout=25) as client:
        resp = await client.post(
            "https://api.thehive.ai/api/v2/task/sync",
            headers={"Authorization": f"Token {settings.HIVE_API_KEY}"},
            json={"url": image_url},
        )
        resp.raise_for_status()
        data = resp.json()

    ai_score = 0.0
    try:
        classes = data["status"][0]["response"]["output"][0]["classes"]
        ai_score = next(
            (c["score"] for c in classes if c["class"] == "ai_generated"), 0.0
        )
    except (KeyError, IndexError, StopIteration):
        pass

    return [{
        "source_type": "manipulation",
        "provider": "hive_ai",
        "url": image_url,
        "title": "Hive AI Detection",
        "snippet": f"AI-generated probability: {ai_score:.2%}",
        "visual_similarity": ai_score,  # repurposed field to carry score
        "raw_response": {"ai_generated_probability": ai_score},
    }]


# ─── Phase Orchestrator ───────────────────────────────────────────────────────

async def run_phase3(context: dict, user_claim: str = None) -> dict:
    job_id = context["job_id"]
    image_url = context.get("image_url", "")
    search_query = (user_claim or "")[:200] or (image_url[:100] if image_url else "")

    logger.info("phase3_start", job_id=job_id, n_collectors=5)

    collectors = [
        _collect_serpapi_reverse_image(image_url),
        _collect_bing_news(search_query),
        _collect_google_factcheck(search_query),
        _collect_wayback_machine(image_url),
        _collect_hive_ai_detection(image_url),
    ]

    results = await asyncio.gather(*collectors, return_exceptions=True)

    all_evidence = []
    manipulation_signals = {
        "ai_generated_probability": 0.0,
        "ela_anomaly_score": 0.0,
    }

    for source_results in results:
        if isinstance(source_results, Exception):
            logger.warning("collector_failed", error=str(source_results))
            continue
        for item in source_results:
            if item.get("provider") == "hive_ai":
                ai_prob = item.get("raw_response", {}).get("ai_generated_probability", 0)
                manipulation_signals["ai_generated_probability"] = max(
                    manipulation_signals["ai_generated_probability"], ai_prob
                )
            all_evidence.append(item)

    # Persist to DB
    async with get_db_session() as db:
        for item in all_evidence:
            if not item.get("url"):
                continue
            row = EvidenceSource(
                job_id=job_id,
                source_type=item.get("source_type"),
                provider=item.get("provider"),
                url=item["url"],
                title=item.get("title"),
                snippet=item.get("snippet"),
                publish_date=item.get("publish_date"),
                visual_similarity=item.get("visual_similarity"),
                raw_response=item.get("raw_response"),
            )
            db.add(row)
        await db.commit()

    logger.info("phase3_complete", job_id=job_id, n_evidence=len(all_evidence))

    return {
        **context,
        "raw_evidence": all_evidence,
        "manipulation_signals": manipulation_signals,
    }
