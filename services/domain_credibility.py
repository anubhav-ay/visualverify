from urllib.parse import urlparse

# Credibility scores by domain (0.0 = completely unreliable, 1.0 = fully trusted)
DOMAIN_SCORES: dict[str, float] = {
    # ── Tier 1: Wire Services ──────────────────────────────
    "reuters.com": 0.97,
    "apnews.com": 0.97,
    "afp.com": 0.95,
    "prnewswire.com": 0.80,

    # ── Tier 2: Major International News ──────────────────
    "bbc.com": 0.93,
    "bbc.co.uk": 0.93,
    "nytimes.com": 0.91,
    "theguardian.com": 0.90,
    "washingtonpost.com": 0.89,
    "cnn.com": 0.85,
    "nbcnews.com": 0.84,
    "abcnews.go.com": 0.84,
    "cbsnews.com": 0.84,
    "foxnews.com": 0.72,
    "aljazeera.com": 0.85,
    "dw.com": 0.88,
    "france24.com": 0.87,
    "thehindu.com": 0.85,
    "ndtv.com": 0.80,

    # ── Tier 3: Fact-Checking Organizations ───────────────
    "snopes.com": 0.92,
    "politifact.com": 0.91,
    "factcheck.org": 0.90,
    "fullfact.org": 0.91,
    "boomlive.in": 0.88,
    "altnews.in": 0.87,
    "leadstories.com": 0.85,
    "checkyourfact.com": 0.82,
    "vishvasnews.com": 0.80,

    # ── Tier 4: Archive / Reference ───────────────────────
    "web.archive.org": 0.85,
    "archive.org": 0.85,
    "wikipedia.org": 0.70,

    # ── Tier 5: Social Media (lower trust) ────────────────
    "twitter.com": 0.35,
    "x.com": 0.35,
    "facebook.com": 0.30,
    "instagram.com": 0.28,
    "reddit.com": 0.40,
    "youtube.com": 0.45,
    "tiktok.com": 0.25,
    "telegram.org": 0.25,
    "t.me": 0.25,
    "whatsapp.com": 0.20,

    # ── Tier 6: Known Misinformation Sources ──────────────
    "worldnewsdailyreport.com": 0.02,
    "empirenews.net": 0.02,
    "nationalreport.net": 0.02,
    "theonion.com": 0.10,   # satire
}


def get_domain_credibility(url: str) -> float:
    """Return credibility score for a given URL's domain."""
    try:
        parsed = urlparse(url)
        domain = parsed.netloc.lower().replace("www.", "").strip()
        if domain in DOMAIN_SCORES:
            return DOMAIN_SCORES[domain]
        # Unknown domain — moderate penalty
        return 0.35
    except Exception:
        return 0.20


def is_known_factcheck_site(url: str) -> bool:
    """Return True if domain is a recognized fact-checking organization."""
    factcheck_domains = {
        "snopes.com", "politifact.com", "factcheck.org",
        "fullfact.org", "boomlive.in", "altnews.in",
        "leadstories.com", "checkyourfact.com",
    }
    try:
        domain = urlparse(url).netloc.lower().replace("www.", "")
        return domain in factcheck_domains
    except Exception:
        return False
