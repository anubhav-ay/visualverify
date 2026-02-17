import uuid
import enum
from datetime import datetime
from sqlalchemy import (
    Column, String, Float, Integer, Text,
    DateTime, JSON, Boolean, ForeignKey, Index
)
from sqlalchemy.dialects.postgresql import UUID, ARRAY
from sqlalchemy.orm import relationship, DeclarativeBase
from sqlalchemy import Enum as SAEnum


class Base(DeclarativeBase):
    pass


class VerdictEnum(str, enum.Enum):
    TRUE = "TRUE"
    MISLEADING = "MISLEADING"
    FALSE = "FALSE"
    RECYCLED = "RECYCLED"
    ALTERED = "ALTERED"
    AI_GENERATED = "AI_GENERATED"
    UNVERIFIED = "UNVERIFIED"


class JobStatusEnum(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    PARTIAL = "PARTIAL"


class VerificationJob(Base):
    __tablename__ = "verification_jobs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    status = Column(SAEnum(JobStatusEnum), default=JobStatusEnum.PENDING, index=True)
    image_url = Column(Text, nullable=True)
    image_hash = Column(String(64), nullable=True, index=True)
    user_claim = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
    error_message = Column(Text, nullable=True)
    phase_progress = Column(JSON, default=dict)
    result_id = Column(UUID(as_uuid=True), ForeignKey("verification_results.id"), nullable=True)

    result = relationship(
        "VerificationResult",
        back_populates="job",
        uselist=False,
        foreign_keys=[result_id],
    )

    __table_args__ = (Index("ix_job_hash_status", "image_hash", "status"),)


class ImageIdentity(Base):
    __tablename__ = "image_identities"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    phash = Column(String(16), nullable=False, index=True)
    dhash = Column(String(16), nullable=False)
    md5 = Column(String(32), nullable=False, unique=True, index=True)
    clip_embedding_id = Column(String(128), nullable=True)
    exif_data = Column(JSON, nullable=True)
    file_size_bytes = Column(Integer, nullable=True)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    dominant_colors = Column(ARRAY(String), nullable=True)
    first_seen_at = Column(DateTime, default=datetime.utcnow)
    last_seen_at = Column(DateTime, default=datetime.utcnow)
    seen_count = Column(Integer, default=1)
    canonical_result_id = Column(UUID(as_uuid=True), nullable=True)


class EvidenceSource(Base):
    __tablename__ = "evidence_sources"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id = Column(UUID(as_uuid=True), ForeignKey("verification_jobs.id"), nullable=False, index=True)
    image_identity_id = Column(UUID(as_uuid=True), nullable=True)
    source_type = Column(String(50))   # reverse_image | news | factcheck | archive | manipulation
    provider = Column(String(50))      # serpapi | bing_news | google_factcheck | wayback | hive_ai
    url = Column(Text, nullable=False)
    title = Column(Text, nullable=True)
    snippet = Column(Text, nullable=True)
    publish_date = Column(Text, nullable=True)
    normalized_date = Column(DateTime, nullable=True)
    language = Column(String(10), nullable=True)
    credibility_score = Column(Float, nullable=True)
    visual_similarity = Column(Float, nullable=True)
    entities = Column(JSON, nullable=True)
    is_valid = Column(Boolean, default=True)
    invalid_reason = Column(String(100), nullable=True)
    fetched_at = Column(DateTime, default=datetime.utcnow)
    raw_response = Column(JSON, nullable=True)

    __table_args__ = (Index("ix_evidence_job_type", "job_id", "source_type"),)


class VerificationResult(Base):
    __tablename__ = "verification_results"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    image_identity_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    verdict = Column(SAEnum(VerdictEnum), nullable=False, index=True)
    confidence_score = Column(Float, nullable=False)
    explanation = Column(Text, nullable=False)
    reasoning_factors = Column(JSON, nullable=False)
    evidence_sources = Column(JSON, nullable=False)
    reconstructed_real_context = Column(JSON, nullable=False)
    extracted_claim_context = Column(JSON, nullable=False)
    risk_breakdown = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    job = relationship(
        "VerificationJob",
        back_populates="result",
        uselist=False,
        foreign_keys=[VerificationJob.result_id],
    )
