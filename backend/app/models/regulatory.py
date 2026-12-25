"""Regulatory corpus models: authorities, documents, versions, chunks, relationships, changes."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Timestamped, UUIDPk, utcnow

DOCUMENT_TYPES = (
    "circular",
    "master_direction",
    "master_circular",
    "notification",
    "regulation",
    "guideline",
    "press_release",
    "other",
)
DOCUMENT_STATUSES = ("active", "superseded", "withdrawn", "draft", "unknown")
VERSION_STATUSES = ("pending", "processing", "indexed", "failed")
RELATION_TYPES = ("AMENDS", "SUPERSEDES", "REFERENCES", "RELATED_TO")
CHANGE_CATEGORIES = (
    "new_requirement",
    "modified_requirement",
    "removed_requirement",
    "clarification",
    "superseded_regulation",
    "potential_conflict",
)


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN (" + ",".join(f"'{v}'" for v in values) + ")"


class RegulatoryAuthority(UUIDPk, Base):
    __tablename__ = "regulatory_authorities"

    code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    website: Mapped[str] = mapped_column(String(300), nullable=False)
    discovery_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RegulatoryDocument(UUIDPk, Timestamped, Base):
    __tablename__ = "regulatory_documents"

    authority_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("regulatory_authorities.id"), nullable=False, index=True)
    # NULL = public regulatory corpus visible to every tenant; otherwise private to one organization.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    document_number: Mapped[str | None] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(1000), nullable=False)
    document_type: Mapped[str] = mapped_column(String(32), nullable=False, default="other")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    topics: Mapped[list[str]] = mapped_column(ARRAY(String(80)), nullable=False, default=list)
    source_url: Mapped[str | None] = mapped_column(String(2000))
    publication_date: Mapped[date | None] = mapped_column(Date, index=True)
    effective_date: Mapped[date | None] = mapped_column(Date, index=True)
    effective_date_evidence: Mapped[str | None] = mapped_column(Text)
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("document_versions.id", use_alter=True, name="fk_doc_current_version", ondelete="SET NULL")
    )
    search_vector = mapped_column(
        TSVECTOR,
        Computed(
            "setweight(to_tsvector('english', coalesce(title,'')), 'A') || "
            "setweight(to_tsvector('simple', coalesce(document_number,'')), 'A')",
            persisted=True,
        ),
    )

    authority: Mapped[RegulatoryAuthority] = relationship(lazy="joined")
    versions: Mapped[list[DocumentVersion]] = relationship(
        back_populates="document", foreign_keys="DocumentVersion.document_id", order_by="DocumentVersion.version_number"
    )

    __table_args__ = (
        CheckConstraint(_in("document_type", DOCUMENT_TYPES), name="document_type"),
        CheckConstraint(_in("status", DOCUMENT_STATUSES), name="status"),
        Index("ix_regdoc_search", "search_vector", postgresql_using="gin"),
        Index(
            "uq_regdoc_public_number",
            "authority_id",
            "document_number",
            unique=True,
            postgresql_where=text("organization_id IS NULL AND document_number IS NOT NULL"),
        ),
        Index(
            "uq_regdoc_org_number",
            "organization_id",
            "authority_id",
            "document_number",
            unique=True,
            postgresql_where=text("organization_id IS NOT NULL AND document_number IS NOT NULL"),
        ),
    )


class DocumentVersion(UUIDPk, Base):
    __tablename__ = "document_versions"

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regulatory_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    original_filename: Mapped[str | None] = mapped_column(String(300))
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False, default="application/pdf")
    page_count: Mapped[int | None] = mapped_column(Integer)
    extraction_method: Mapped[str | None] = mapped_column(String(16))
    extracted_chars: Mapped[int | None] = mapped_column(Integer)
    extracted_metadata: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    security_flags: Mapped[list[str]] = mapped_column(ARRAY(String(64)), nullable=False, default=list)
    source_url: Mapped[str | None] = mapped_column(String(2000))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    error: Mapped[str | None] = mapped_column(Text)
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    graph_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    document: Mapped[RegulatoryDocument] = relationship(back_populates="versions", foreign_keys=[document_id])

    __table_args__ = (
        UniqueConstraint("document_id", "version_number", name="uq_docver_number"),
        UniqueConstraint("document_id", "content_hash", name="uq_docver_hash"),
        CheckConstraint(_in("status", VERSION_STATUSES), name="status"),
    )


class DocumentChunk(UUIDPk, Base):
    """A clause-aligned passage. The chunk id is also the Qdrant point id."""

    __tablename__ = "document_chunks"

    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regulatory_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    section_ref: Mapped[str | None] = mapped_column(String(200))
    clause_ref: Mapped[str | None] = mapped_column(String(100))
    heading: Mapped[str | None] = mapped_column(String(500))
    text: Mapped[str] = mapped_column(Text, nullable=False)
    is_table: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    page_start: Mapped[int | None] = mapped_column(Integer)
    page_end: Mapped[int | None] = mapped_column(Integer)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    injection_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    search_vector = mapped_column(TSVECTOR, Computed("to_tsvector('english', text)", persisted=True))

    __table_args__ = (
        UniqueConstraint("version_id", "chunk_index", name="uq_chunk_version_index"),
        Index("ix_chunk_search", "search_vector", postgresql_using="gin"),
    )


class DocumentRelationship(UUIDPk, Base):
    """Evidence-backed relationship between documents.

    Authoritative record; the Apache AGE graph is a projection of these rows.
    `target_document_id` may be NULL when the referenced document is not yet indexed.
    """

    __tablename__ = "document_relationships"

    source_document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regulatory_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False
    )
    target_document_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("regulatory_documents.id", ondelete="SET NULL"), index=True
    )
    target_reference: Mapped[str] = mapped_column(String(300), nullable=False)
    relation_type: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_text: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_page: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    __table_args__ = (
        CheckConstraint(_in("relation_type", RELATION_TYPES), name="relation_type"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        UniqueConstraint("source_version_id", "target_reference", "relation_type", name="uq_docrel"),
    )


class RegulatoryChange(UUIDPk, Base):
    __tablename__ = "regulatory_changes"

    authority_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("regulatory_authorities.id"), nullable=False, index=True)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regulatory_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    new_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("document_versions.id", ondelete="CASCADE"))
    previous_document_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("regulatory_documents.id", ondelete="SET NULL")
    )
    previous_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("document_versions.id", ondelete="SET NULL")
    )
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    previous_clause_ref: Mapped[str | None] = mapped_column(String(100))
    previous_clause_text: Mapped[str | None] = mapped_column(Text)
    updated_clause_ref: Mapped[str | None] = mapped_column(String(100))
    updated_clause_text: Mapped[str | None] = mapped_column(Text)
    affected_entities: Mapped[list[str]] = mapped_column(ARRAY(String(80)), nullable=False, default=list)
    related_obligations: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    explanation: Mapped[str | None] = mapped_column(Text)
    explanation_source: Mapped[str] = mapped_column(String(16), nullable=False, default="rule")
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    evidence: Mapped[list[dict]] = mapped_column(JSONB, nullable=False, default=list)
    publication_date: Mapped[date | None] = mapped_column(Date, index=True)
    effective_date: Mapped[date | None] = mapped_column(Date)
    review_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unreviewed")
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)

    authority: Mapped[RegulatoryAuthority] = relationship(lazy="joined")

    __table_args__ = (
        CheckConstraint(_in("category", CHANGE_CATEGORIES), name="category"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        CheckConstraint(_in("review_status", ("unreviewed", "confirmed", "dismissed")), name="review_status"),
    )


class IngestionJob(UUIDPk, Base):
    """Durable job queue row (Postgres SKIP LOCKED queue) and ingestion audit trail."""

    __tablename__ = "ingestion_jobs"

    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    authority_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("regulatory_authorities.id"))
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    source_url: Mapped[str | None] = mapped_column(String(2000))
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    result: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    last_error: Mapped[str | None] = mapped_column(Text)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_by: Mapped[str | None] = mapped_column(String(100))
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("regulatory_documents.id", ondelete="SET NULL"))
    version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("document_versions.id", ondelete="SET NULL"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            _in("status", ("queued", "running", "succeeded", "failed", "duplicate", "cancelled", "awaiting_upload")),
            name="status",
        ),
        CheckConstraint(
            _in("job_type", ("discover", "ingest_url", "ingest_upload", "reindex", "graph_rebuild", "rbi_alerts",
                             "rbi_alert")),
            name="job_type",
        ),
        Index("ix_jobs_dequeue", "status", "run_after"),
    )


# Document list "recently updated" sort.
Index("ix_regdoc_updated_at", RegulatoryDocument.updated_at)
