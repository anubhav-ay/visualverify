from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    # App
    APP_NAME: str = "VisualVerify"
    APP_ENV: str = "production"
    DEBUG: bool = False

    # PostgreSQL
    POSTGRES_URL: str = "postgresql+asyncpg://user:password@localhost:5432/verifydb"
    POSTGRES_POOL_SIZE: int = 20
    POSTGRES_MAX_OVERFLOW: int = 10

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    CACHE_TTL_SECONDS: int = 86400  # 24h

    # Qdrant
    QDRANT_HOST: str = "localhost"
    QDRANT_PORT: int = 6333
    QDRANT_COLLECTION: str = "image_embeddings"

    # RabbitMQ / Celery
    BROKER_URL: str = "amqp://guest:guest@localhost:5672//"
    RESULT_BACKEND: str = "redis://localhost:6379/1"

    # External APIs
    SERPAPI_KEY: str = ""
    BING_SEARCH_KEY: str = ""
    BING_NEWS_KEY: str = ""
    GOOGLE_FACTCHECK_KEY: str = ""
    HIVE_API_KEY: str = ""
    CLARIFAI_PAT: str = ""

    # Processing
    MAX_IMAGE_SIZE_MB: int = 20
    JOB_TIMEOUT_SECONDS: int = 300

    class Config:
        env_file = ".env"
        case_sensitive = True


@lru_cache()
def get_settings() -> Settings:
    return Settings()
