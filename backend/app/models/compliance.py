"""Organization-scoped compliance workflow models. Every table carries organization_id."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.auth import User
from app.models.base import Base, Timestamped, UUIDPk, utcnow
from app.models.regulatory import _in

ENTITY_TYPES = (
    "payment_aggregator",
    "nbfc",
    "bank",
    "fintech_lender",
    "investment_platform",
    "insurance_intermediary",
)
TASK_STATUSES = ("open", "under_review", "in_progress", "awaiting_approval", "completed", "rejected")
TASK_PRIORITIES = ("low", "medium", "high", "critical")
OBLIGATION_REVIEW = ("unreviewed", "applicable", "not_applicable", "needs_information")
REPORT_TYPES = ("regulatory_change", "compliance_impact", "regulatory_comparison", "research", "investigation_summary")


def _org_fk() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)


class BusinessProfile(UUIDPk, Timestamped, Base):
    __tablename__ = "business_profiles"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    business_functions: Mapped[list[str]] = mapped_column(ARRAY(String(80)), nullable=False, default=list)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    __table_args__ = (CheckConstraint(_in("entity_type", ENTITY_TYPES), name="entity_type"),)


class ImpactAssessment(UUIDPk, Timestamped, Base):
    __tablename__ = "impact_assessments"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    profile_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("business_profiles.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="running")
    summary: Mapped[str | None] = mapped_column(Text)
    missing_information: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    agent_trace: Mapped[list[dict]] = mapped_column(JSONB, nullable=False, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    profile: Mapped[BusinessProfile] = relationship(lazy="joined")

    __table_args__ = (
        CheckConstraint(_in("status", ("running", "awaiting_review", "completed", "failed")), name="status"),
    )


class ComplianceObligation(UUIDPk, Timestamped, Base):
    __tablename__ = "compliance_obligations"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    assessment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("impact_assessments.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("regulatory_documents.id", ondelete="CASCADE"))
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("document_versions.id", ondelete="CASCADE"))
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("document_chunks.id", ondelete="SET NULL"))
    clause_ref: Mapped[str | None] = mapped_column(String(100))
    page: Mapped[int | None] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    source_quote: Mapped[str] = mapped_column(Text, nullable=False)
    business_function: Mapped[str] = mapped_column(String(80), nullable=False)
    effective_date: Mapped[date | None] = mapped_column(Date)
    suggested_action: Mapped[str | None] = mapped_column(Text)
    applicability_rationale: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unverified")
    review_status: Mapped[str] = mapped_column(String(24), nullable=False, default="unreviewed")
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    __table_args__ = (CheckConstraint(_in("review_status", OBLIGATION_REVIEW), name="review_status"),)


class ActionPlan(UUIDPk, Timestamped, Base):
    """AI-proposed set of tasks. Nothing is created until an authorized reviewer approves it."""

    __tablename__ = "action_plans"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    assessment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("impact_assessments.id", ondelete="CASCADE"))
    agent_thread_id: Mapped[str | None] = mapped_column(String(100))
    items: Mapped[list[dict]] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending_review")
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    __table_args__ = (CheckConstraint(_in("status", ("pending_review", "approved", "rejected")), name="status"),)


class ComplianceTask(UUIDPk, Timestamped, Base):
    __tablename__ = "compliance_tasks"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open", index=True)
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    due_date: Mapped[date | None] = mapped_column(Date, index=True)
    obligation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("compliance_obligations.id", ondelete="SET NULL"))
    change_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("regulatory_changes.id", ondelete="SET NULL"))
    action_plan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("action_plans.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    assignee: Mapped[User | None] = relationship(foreign_keys=[assignee_id], lazy="joined")

    __table_args__ = (
        CheckConstraint(_in("status", TASK_STATUSES), name="status"),
        CheckConstraint(_in("priority", TASK_PRIORITIES), name="priority"),
        CheckConstraint(_in("source", ("manual", "ai_plan", "change", "obligation")), name="source"),
    )


class TaskComment(UUIDPk, Base):
    __tablename__ = "task_comments"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("compliance_tasks.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    author: Mapped[User | None] = relationship(lazy="joined")


class TaskActivity(UUIDPk, Base):
    __tablename__ = "task_activity"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("compliance_tasks.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    actor: Mapped[User | None] = relationship(lazy="joined")


class ComplianceEvidence(UUIDPk, Base):
    __tablename__ = "compliance_evidence"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("compliance_tasks.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Investigation(UUIDPk, Timestamped, Base):
    """A research conversation (assistant thread) or agent investigation."""

    __tablename__ = "investigations"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="research")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")

    findings: Mapped[list[InvestigationFinding]] = relationship(
        back_populates="investigation", order_by="InvestigationFinding.created_at", cascade="all, delete-orphan"
    )


class InvestigationFinding(UUIDPk, Base):
    __tablename__ = "investigation_findings"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    structured: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    investigation: Mapped[Investigation] = relationship(back_populates="findings")

    __table_args__ = (CheckConstraint(_in("role", ("user", "assistant")), name="role"),)


class GeneratedReport(UUIDPk, Base):
    __tablename__ = "generated_reports"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    report_type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    parameters: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    content: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="completed")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)

    __table_args__ = (CheckConstraint(_in("report_type", REPORT_TYPES), name="report_type"),)


class Notification(UUIDPk, Base):
    __tablename__ = "notifications"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    link: Mapped[str | None] = mapped_column(String(500))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AuditLog(Base):
    """Append-only audit trail. UPDATE/DELETE are blocked by a database trigger (see migration)."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    target_type: Mapped[str | None] = mapped_column(String(60))
    target_id: Mapped[str | None] = mapped_column(String(80))
    ip_address: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None] = mapped_column(String(400))
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class AgentRun(UUIDPk, Base):
    """Observability record for every agent / LLM workflow execution."""

    __tablename__ = "agent_runs"

    organization_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column()
    agent: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    llm_provider: Mapped[str | None] = mapped_column(String(40))
    llm_model: Mapped[str | None] = mapped_column(String(120))
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    llm_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retrieval_ms: Mapped[int | None] = mapped_column(Integer)
    trace: Mapped[list[dict]] = mapped_column(JSONB, nullable=False, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


Index("ix_tasks_org_status", ComplianceTask.organization_id, ComplianceTask.status)
Index("ix_notifications_user_unread", Notification.user_id, Notification.read_at)
# Chat sidebar: a user's conversations, newest first.
Index("ix_investigations_user_kind_updated", Investigation.user_id, Investigation.kind, Investigation.updated_at)
# Conversation history, in order.
Index("ix_findings_investigation_created", InvestigationFinding.investigation_id, InvestigationFinding.created_at)
# Security page and audit views: one organization's events of one kind over a time window.
Index("ix_audit_org_action_created", AuditLog.organization_id, AuditLog.action, AuditLog.created_at)
