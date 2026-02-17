import structlog
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct
from config import get_settings

logger = structlog.get_logger()
settings = get_settings()

qdrant = QdrantClient(host=settings.QDRANT_HOST, port=settings.QDRANT_PORT)

COLLECTION = settings.QDRANT_COLLECTION
VECTOR_DIM = 512  # CLIP ViT-B/32 output dimension


def init_qdrant():
    """Create collection if not exists."""
    try:
        collections = [c.name for c in qdrant.get_collections().collections]
        if COLLECTION not in collections:
            qdrant.create_collection(
                collection_name=COLLECTION,
                vectors_config=VectorParams(size=VECTOR_DIM, distance=Distance.COSINE),
            )
            logger.info("qdrant_collection_created", collection=COLLECTION)
        else:
            logger.info("qdrant_collection_exists", collection=COLLECTION)
    except Exception as e:
        logger.error("qdrant_init_failed", error=str(e))


def search_similar(vector: list, limit: int = 5, threshold: float = 0.97) -> list:
    """Search for near-duplicate images by CLIP cosine similarity."""
    try:
        results = qdrant.search(
            collection_name=COLLECTION,
            query_vector=vector,
            limit=limit,
            score_threshold=threshold,
        )
        return results
    except Exception as e:
        logger.warning("qdrant_search_failed", error=str(e))
        return []


def upsert_vector(point_id: str, vector: list, payload: dict):
    """Store a new image embedding."""
    try:
        qdrant.upsert(
            collection_name=COLLECTION,
            points=[PointStruct(id=point_id, vector=vector, payload=payload)],
        )
    except Exception as e:
        logger.warning("qdrant_upsert_failed", error=str(e))
