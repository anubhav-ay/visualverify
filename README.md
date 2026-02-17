# VisualVerify — Context-Aware Visual Verification System

A production-grade backend that detects image misinformation by acting as a **forensic investigator** — collecting evidence, reconstructing historical truth, and comparing it against user claims.

---

## 🏗 Architecture

```
Client → FastAPI (POST /verify) → RabbitMQ → Celery Workers (9 phases) → PostgreSQL
                ↕ Redis cache                                          ↕ Qdrant (vectors)
Client ← FastAPI (GET /result/{id}) ←──────────────────────────────────────────────────
```

---

## 📦 Tech Stack

| Layer | Technology |
|---|---|
| API Gateway | FastAPI + Uvicorn |
| Task Queue | Celery + RabbitMQ |
| Cache | Redis 7 |
| Relational DB | PostgreSQL 16 |
| Vector DB | Qdrant (CLIP embeddings) |
| Image AI | CLIP ViT-B/32, pHash, Tesseract OCR |
| Evidence APIs | SerpAPI, Bing News, Google FactCheck, Wayback Machine, Hive AI |

---

## 🚀 Quick Start

### 1. Clone & Configure

```bash
git clone <repo>
cd visualverify
cp .env.example .env
# Edit .env and add your API keys
```

### 2. Start All Services

```bash
docker-compose up -d
```

Wait ~30 seconds for all services to initialize.

### 3. Verify Health

```bash
curl http://localhost:8000/health
# → {"status": "ok", "service": "VisualVerify", "env": "development"}
```

### 4. Submit an Image for Verification

```bash
curl -X POST http://localhost:8000/verify \
  -H "Content-Type: application/json" \
  -d '{
    "image_url": "https://example.com/viral-image.jpg",
    "user_claim": "Flooding in Turkey during 2024 earthquake",
    "priority": "normal"
  }'
```

Response:
```json
{
  "job_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "status": "PENDING",
  "message": "Verification submitted. Poll GET /result/{job_id} for updates.",
  "poll_url": "/result/3fa85f64-..."
}
```

### 5. Poll for Results

```bash
# Poll every 3-5 seconds
curl http://localhost:8000/result/3fa85f64-5717-4562-b3fc-2c963f66afa6
```

Phase-by-phase progress response (while processing):
```json
{
  "job_id": "...",
  "status": "PROCESSING",
  "phase_progress": {"current_phase": 3, "pct": 25, "phases_completed": [1, 2]}
}
```

Final result (when complete):
```json
{
  "job_id": "...",
  "status": "COMPLETED",
  "phase_progress": {"current_phase": 9, "pct": 100},
  "final_result": {
    "verdict": "RECYCLED",
    "confidence_score": 0.94,
    "explanation": "This image first appeared on 2017-07-15 in the context of 'flood' in Bangladesh...",
    "evidence_sources": [...],
    "reasoning_factors": [...],
    "reconstructed_real_context": {...},
    "extracted_claim_context": {...},
    "risk_breakdown": {...}
  }
}
```

### 6. Upload a Local File

```bash
curl -X POST http://localhost:8000/verify/upload \
  -F "file=@/path/to/image.jpg" \
  -F "user_claim=People fleeing earthquake in Turkey 2024"
```

---

## 🔑 API Keys Required

| Service | Purpose | Free Tier |
|---|---|---|
| [SerpAPI](https://serpapi.com) | Google Lens reverse image search | 100 searches/month |
| [Bing Search](https://azure.microsoft.com/products/ai-services/bing-search) | News + visual search | 1000 calls/month |
| [Google Fact Check API](https://developers.google.com/fact-check/tools/api) | Existing fact-check verdicts | Free |
| [Hive Moderation](https://thehive.ai) | AI image detection | Free trial |

All keys go in your `.env` file. The system works with partial keys — missing providers are skipped gracefully.

---

## 🧪 Running Tests

```bash
# Install test deps
pip install pytest pytest-asyncio

# Run all tests (no DB or API keys needed)
pytest tests/ -v

# Run a specific phase
pytest tests/test_phase7_reasoning.py -v
```

---

## 📊 Monitoring

| Dashboard | URL | Credentials |
|---|---|---|
| API Docs (Swagger) | http://localhost:8000/docs | — |
| Celery Workers (Flower) | http://localhost:5555 | — |
| RabbitMQ Management | http://localhost:15672 | guest / guest |
| Prometheus Metrics | http://localhost:8000/metrics | — |

---

## 🗂 Project Structure

```
visualverify/
├── main.py                    # FastAPI app, all endpoints
├── config.py                  # Settings (pydantic-settings)
├── docker-compose.yml         # Full stack: API + worker + all infra
├── Dockerfile
├── requirements.txt
├── alembic.ini
│
├── database/
│   ├── models.py              # SQLAlchemy ORM models
│   └── session.py             # Async DB engine + session context
│
├── workers/
│   ├── celery_app.py          # Celery app configuration
│   └── tasks.py               # Main pipeline orchestration task
│
├── phases/                    # 9 processing phases
│   ├── phase2_identity.py     # pHash + CLIP + EXIF fingerprinting
│   ├── phase3_evidence.py     # Parallel multi-source evidence collection
│   ├── phase4_validation.py   # Dedup, normalize, credibility scoring
│   ├── phase5_reconstruction.py # Historical context reconstruction
│   ├── phase6_claim.py        # OCR + user claim parsing
│   ├── phase7_reasoning.py    # Deterministic forensic rules
│   ├── phase8_scoring.py      # Weighted risk scoring + verdict
│   └── phase9_explanation.py  # Human-readable explanation + persist
│
├── services/
│   ├── cache.py               # Redis cache service
│   ├── qdrant_service.py      # Qdrant vector DB service
│   └── domain_credibility.py  # Domain trust score registry
│
├── migrations/
│   └── env.py                 # Alembic async migration environment
│
└── tests/
    ├── test_phase4_validation.py
    ├── test_phase5_reconstruction.py
    ├── test_phase7_reasoning.py
    └── test_phase8_scoring.py
```

---

## 🔍 How It Works (9 Phases)

| Phase | Name | What it does |
|---|---|---|
| 1 | Infrastructure | FastAPI job creation → RabbitMQ dispatch |
| 2 | Image Identity | MD5 + pHash + CLIP embedding. Returns cached result if seen before |
| 3 | Evidence Collection | Parallel: SerpAPI, Bing News, Google FactCheck, Wayback, Hive AI |
| 4 | Evidence Validation | Dedup, normalize dates, score credibility, extract entities |
| 5 | Reality Reconstruction | Earliest date, dominant location/event from weighted evidence |
| 6 | Claim Understanding | Parse user caption + OCR text → structured claim |
| 7 | Reasoning Engine | Deterministic rules: temporal gap, location mismatch, event mismatch, AI/manipulation |
| 8 | Risk Scoring | Weighted composite score → final verdict |
| 9 | Explanation | Human-readable text with cited evidence. Persisted permanently. |

---

## 📋 Verdicts

| Verdict | Meaning |
|---|---|
| `TRUE` | Image and claim are consistent |
| `RECYCLED` | Old image reused as new event (temporal gap > 30 days) |
| `FALSE` | Verifiably wrong location |
| `MISLEADING` | Real image, wrong context/event |
| `ALTERED` | Digital manipulation detected |
| `AI_GENERATED` | Synthetic image detected |
| `UNVERIFIED` | Insufficient evidence to conclude |

---

## ⚡ Scaling

To handle more load, simply scale the worker service:

```bash
docker-compose up -d --scale worker=8
```

All workers share the same PostgreSQL, Redis, Qdrant, and RabbitMQ — horizontally scalable with zero config changes.

---

## 🔒 Design Principles

- **No model training** — only pretrained models and APIs
- **No blocking** — POST /verify returns in < 100ms regardless of image
- **Fault-tolerant** — any evidence source can fail; pipeline continues
- **Cache-first** — identical images return results instantly
- **Deterministic** — every verdict is traceable to explicit evidence
- **Permanent** — results stored forever; same image never processed twice
